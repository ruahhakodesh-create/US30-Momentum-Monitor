"""Intraday observations and high-impact event discovery. No LLM."""
import hashlib, re, threading, time
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit
import pandas as pd
import requests
import yfinance as yf
import feedparser
from bs4 import BeautifulSoup
from .common import now,stamp,num,roster,NY,clean
SECTORS="XLB XLC XLE XLF XLI XLK XLP XLRE XLU XLV XLY".split()
MARKETS=["YM=F","^DJI","ES=F","NQ=F","^VIX","^TNX","DX-Y.NYB","CL=F","GC=F","TLT","HYG"]+SECTORS
FEEDS={"fed":"https://www.federalreserve.gov/feeds/press_all.xml","bls":"https://www.bls.gov/feed/bls_latest.rss"}
DIRECT_FEEDS={
    "publisher_cnbc_top":("https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100003114","CNBC"),
    "publisher_cnbc_economy":("https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=20910258","CNBC"),
    "publisher_bbc_business":("https://feeds.bbci.co.uk/news/business/rss.xml","BBC News"),
}
QUERIES={"macro":"Federal Reserve OR CPI OR payrolls OR Treasury yields OR PCE","systemic":"(tariffs OR sanctions OR geopolitical risk) (markets OR stocks)","systemic_energy":"(oil supply OR OPEC OR shipping disruption) (markets OR economy)","systemic_finance":"(financial crisis OR credit stress OR central bank surprise) (markets OR stocks)","sectors":"US stocks sector earnings semiconductor bank energy industrial healthcare market outlook"}
WIDE={"housing":"US housing mortgage rates construction home improvement outlook","technology":"AI infrastructure semiconductor cloud capex export controls","consumer":"US retail consumer spending credit demand outlook","financial":"US banks credit losses capital rules payment volumes","health":"US Medicare drug pricing FDA health insurance policy","industrial":"US manufacturing aerospace orders tariffs supply chains","energy":"OPEC oil supply energy outlook"}
def event_time(entry):
    raw=entry.get("published") or entry.get("updated")
    if not raw:return None
    try:
        dt=parsedate_to_datetime(raw)
        return dt.astimezone(timezone.utc) if dt.tzinfo else None
    except Exception:
        try:
            dt=pd.Timestamp(raw)
            return dt.to_pydatetime().astimezone(timezone.utc) if dt.tzinfo else None
        except Exception:return None
# Valid feeds with no recent items are not failed sources.
HEALTHY_SOURCE_STATES={"OK","NO_RECENT_ITEMS","NO_RESULTS"}
BLS_MIRROR="https://blsmon1.bls.gov/feed/bls_latest.rss"
def news_url(q,wide=False):
    return "https://news.google.com/rss/search?"+requests.compat.urlencode({"q":q+" when:"+("7d" if wide else "1d"),"hl":"en-US","gl":"US","ceid":"US:en"})
# The RSS search endpoint is shared by broad and company discovery. Serialize
# requests to that host; other publishers and official APIs remain concurrent.
# Limit waits and retry at most once per query, honoring explicit Retry-After.
class GoogleFeedGate:
    interval=1.5
    max_wait=20.0
    max_backoff=40.0
    def __init__(self):
        self.lock=threading.Lock();self.next_at=0.0;self.cooldown=0.0;self.backoff_used=0.0
    def retry_delay(self,response):
        raw=response.headers.get("Retry-After")
        if raw:
            try:return max(0.0,float(raw))
            except (TypeError,ValueError):
                try:return max(0.0,(parsedate_to_datetime(raw)-datetime.now(timezone.utc)).total_seconds())
                except (TypeError,ValueError,OverflowError):pass
        return 6.0
    def get(self,url,**kwargs):
        with self.lock:
            for attempt in range(2):
                now_mono=time.monotonic()
                wait=max(0.0,self.next_at-now_mono)
                penalty=max(0.0,self.cooldown-now_mono)
                if penalty>self.max_wait or self.backoff_used+penalty>self.max_backoff:
                    return None,attempt
                if wait:time.sleep(wait)
                self.backoff_used+=penalty
                response=requests.get(url,**kwargs)
                self.next_at=time.monotonic()+self.interval
                if response.status_code!=429:return response,attempt
                delay=self.retry_delay(response)
                self.cooldown=time.monotonic()+max(self.interval,delay)
                self.next_at=max(self.next_at,self.cooldown)
                if attempt or delay>self.max_wait or self.backoff_used+delay>self.max_backoff:return response,attempt
            return response,attempt

_GOOGLE_FEEDS=GoogleFeedGate()

def read_feed(name,url,at,wide=False,official=False):
    try:
        options={"timeout":18,"headers":{"User-Agent":"Mozilla/5.0 (compatible; US30 research monitor)","Accept":"application/rss+xml, application/atom+xml, application/xml, text/xml, */*"}}
        google=(urlsplit(url).hostname or "").lower()=="news.google.com"
        if google:
            res,retries=_GOOGLE_FEEDS.get(url,**options)
            if res is None:return [],{"status":"RATE_LIMIT_DEFERRED","count":0,"url":url,"retry_count":retries}
        else:res=requests.get(url,**options);retries=0
        res.raise_for_status()
        f=feedparser.parse(res.content)
        meta={"http_status":res.status_code,"received":len(f.entries),"url":url,"retry_count":retries}
        if not f.version or f.bozo:
            return [],{**meta,"status":"INVALID_FEED","count":0}
        rows=[]; dated=0; old=0; latest=None; invalid=0
        for entry in f.entries:
            title=str(entry.get("title","")).strip();link=str(entry.get("link",""))
            dt=event_time(entry)
            if not title or urlsplit(link).scheme not in ("http","https") or not dt or dt>at+timedelta(minutes=2):
                invalid+=1;continue
            dated+=1
            if latest is None or dt>latest:latest=dt
            if dt<at-timedelta(days=14 if wide else 2):
                old+=1;continue
            key=hashlib.sha256(link.encode()).hexdigest()
            snippet=BeautifulSoup(str(entry.get("summary","")),"html.parser").get_text(" ",strip=True)
            source=entry.get("source") or {}
            theme="systemic" if name.startswith("systemic") else ("bls" if name.startswith("bls") else name)
            rows.append({"id":key,"first_seen":at.isoformat(),"published_at":dt.isoformat(),"payload":{"title":title,"url":link,"publisher":source.get("title") or name,"theme":theme,"snippet":snippet,"source_type":"OFFICIAL" if official else "DISCOVERY_VERIFY_ORIGINAL","feed":name}})
        if rows:state="OK"
        elif dated and old==dated and not invalid:state="NO_RECENT_ITEMS"
        elif not f.entries:state="EMPTY_FEED" if official else "NO_RESULTS"
        else:state="INVALID_ENTRIES"
        return rows,{**meta,"status":state,"count":len(rows),"old_count":old,"invalid_count":invalid,"latest_published_at":latest.isoformat() if latest else None}
    except requests.HTTPError as e:
        return [],{"status":"HTTP_ERROR","http_status":e.response.status_code if e.response is not None else None,"count":0,"url":url,"retry_count":locals().get("retries",0)}
    except Exception as e:
        return [],{"status":type(e).__name__,"count":0,"url":url}
def collect_events(db,wide=False):
    at=now(); rows=[]; status={}
    for name,url in FEEDS.items():
        found,meta=read_feed(name,url,at,wide,official=True)
        if name=="bls" and meta["status"] not in HEALTHY_SOURCE_STATES:
            primary=meta
            found,meta=read_feed("bls_mirror",BLS_MIRROR,at,wide,official=True)
            mirror_recent=False
            try:
                mirror_date=pd.Timestamp(meta.get("latest_published_at"))
                mirror_recent=not pd.isna(mirror_date) and pd.Timestamp(at)-mirror_date<=pd.Timedelta(days=14)
            except (ValueError,TypeError):pass
            if meta["status"] in HEALTHY_SOURCE_STATES and mirror_recent:
                meta={**meta,"primary":primary,"fallback":"OFFICIAL_MIRROR"}
            else:
                mirror=meta
                found,discovery=read_feed("bls_discovery",news_url('"Bureau of Labor Statistics" OR site:bls.gov',wide),at,wide)
                meta={"status":"DISCOVERY_FALLBACK" if discovery["status"] in HEALTHY_SOURCE_STATES else "UNAVAILABLE","count":len(found),"primary":primary,"mirror":mirror,"discovery":discovery}
        rows.extend(found);status[name]=meta
    for name,(url,publisher) in DIRECT_FEEDS.items():
        found,meta=read_feed(name,url,at,wide,official=False)
        for row in found:
            row["payload"].update(publisher=publisher,theme="macro",source_type="DISCOVERY_VERIFY_ORIGINAL")
        rows.extend(found);status[name]=meta
    for name,q in {**QUERIES,**(WIDE if wide else {})}.items():
        found,meta=read_feed(name,news_url(q,wide),at,wide)
        rows.extend(found);status[name]=meta
    unique={r["id"]:r for r in rows}
    for start in range(0,len(unique),100):db.upsert("market_events",list(unique.values())[start:start+100],ignore=True)
    return len(unique),status

# Customary CME quarterly roll Monday; guard is intentionally wider than the
# official date because a continuous vendor ticker may switch earlier/later.
# This is a conservative risk window, not a prediction of the vendor switch.
def roll_windows(year):
    for month in (3,6,9,12):
        first=date(year,month,1)
        third_friday=first+timedelta(days=(4-first.weekday())%7+14)
        roll=third_friday-timedelta(days=4)
        yield month,roll,roll-timedelta(days=4),third_friday+timedelta(days=2)
def roll_overlap(start,end):
    a=pd.Timestamp(start).tz_convert(NY).date()
    b=pd.Timestamp(end).tz_convert(NY).date()
    return any(a<=right and b>=left for y in range(a.year,b.year+1) for _,_,left,right in roll_windows(y))
def lead_contracts(at):
    local=pd.Timestamp(at).tz_convert(NY)
    d=local.date()+timedelta(days=1 if local.hour>=18 else 0)
    for y in (d.year,d.year+1):
        for month,roll,_,_ in roll_windows(y):
            if d<roll:
                suffix="HMUZ"[(month//3)-1]+str(y)[-2:]
                return {"YM=F":"YM"+suffix+".CBT","ES=F":"ES"+suffix+".CME","NQ=F":"NQ"+suffix+".CME"}
    raise ValueError("No quarterly contract")
def dated_symbol(symbol):
    return bool(re.fullmatch(r"YM[HMUZ][0-9]{2}\.CBT|(?:ES|NQ)[HMUZ][0-9]{2}\.CME",symbol or ""))
def protect_roll_quotes(quotes,contracts,at):
    guard=roll_overlap(at-timedelta(hours=2),at)
    for symbol,contract in contracts.items():
        fixed=quotes.get(contract,{})
        raw=quotes.get(symbol)
        if raw is None:continue
        raw["dated_reference"]=contract
        raw["dated_reference_status"]=fixed.get("status","UNAVAILABLE")
        raw["roll_window"]=guard
        raw["continuity"]="UNVERIFIED_CONTINUOUS" if guard else "CONTINUOUS_OUTSIDE_GUARD"
        if guard:
            raw["raw_returns_unverified"]={k:v for k,v in raw.items() if k.startswith("return_")}
            for k in raw["raw_returns_unverified"]:raw[k]=None
        if fixed:fixed["contract_symbol"]=contract
    return guard
def summarize_bars(h,at):
    if h is None or h.empty:return {"status":"NO_BARS"}
    h=h.dropna(subset=["Close"]); h=h[h.index+pd.Timedelta(minutes=5)<=pd.Timestamp(at)]
    if h.empty:return {"status":"NO_COMPLETED_BARS"}
    c=h.Close; last=c.index[-1]+pd.Timedelta(minutes=5)
    age=(pd.Timestamp(at)-last).total_seconds()/60
    result={"status":"OK" if age<=25 else "STALE","bar_end":last.isoformat(),"age_min":round(age,1),"close":num(c.iloc[-1])}
    for minutes in (15,60,120):
        target=last-pd.Timedelta(minutes=minutes); past=c[c.index+pd.Timedelta(minutes=5)<=target]
        if len(past) and (target-(past.index[-1]+pd.Timedelta(minutes=5))).total_seconds()<=600:
            result[f"return_{minutes}m_pct"]=num((c.iloc[-1]/past.iloc[-1]-1)*100)
        else:result[f"return_{minutes}m_pct"]=None
    return result
def evaluate(db,frames,at):
    pending=db.get("forecasts",{"select":"id,asof,target_at,baseline_symbol,baseline_price,evidence,horizon","evaluated_at":"is.null","target_at":"lte."+at.isoformat(),"limit":"100"})
    count=0
    for f in pending:
        symbol=f.get("baseline_symbol"); base=num(f.get("baseline_price"))
        h=frames.get(symbol);target=pd.Timestamp(f["target_at"])
        outcome=None
        if symbol in ("YM=F","ES=F","NQ=F") and roll_overlap(f["asof"],target):
            outcome={"status":"NO_COMPARABLE_OBSERVATION","reason":"CONTINUOUS_CONTRACT_ROLL_WINDOW","symbol":symbol}
        if outcome is None and (base is None or base<=0):
            outcome={"status":"NO_COMPARABLE_OBSERVATION","reason":"NO_VALID_BASELINE","symbol":symbol}
        if outcome is None and h is not None and not h.empty and base and base>0:
            c=h.Close.dropna();end=c.index+pd.Timedelta(minutes=5)
            eligible=c[(end>=target)&(end<=target+pd.Timedelta(minutes=15))&(end<=pd.Timestamp(at))]
            if len(eligible):
                value=num(eligible.iloc[0]);observed=eligible.index[0]+pd.Timedelta(minutes=5)
                if value is not None:outcome={"status":"OBSERVED","symbol":symbol,"price":value,"bar_end":observed.isoformat(),"return_pct":100*(value/base-1)}
        if outcome is None and (pd.Timestamp(at)-target)>pd.Timedelta(days=2):outcome={"status":"NO_COMPARABLE_OBSERVATION"}
        if outcome:
            db.call("PATCH","forecasts",params={"id":"eq."+f["id"],"evaluated_at":"is.null"},json={"evaluated_at":at.isoformat(),"outcome":outcome});count+=1
    return count
def run_market(db):
    at=now();daily=db.get("daily_context",{"select":"day,payload","order":"day.desc","limit":"1"})
    if daily:tickers=daily[0]["payload"]["roster"];roster_meta=daily[0]["payload"]["roster_meta"]
    else:tickers,roster_meta=roster()
    contracts=lead_contracts(at)
    pending=db.get("forecasts",{"select":"baseline_symbol","evaluated_at":"is.null","limit":"100"})
    # Retain exact contracts required by pending forecasts after lead-month changes.
    extra=[f.get("baseline_symbol") for f in pending if dated_symbol(f.get("baseline_symbol"))]
    symbols=list(dict.fromkeys(tickers+MARKETS+list(contracts.values())+extra)); quotes={};frames={}
    for start in range(0,len(symbols),15):
        group=symbols[start:start+15]
        try:
            data=yf.download(group,period="5d",interval="5m",auto_adjust=False,group_by="ticker",threads=4,progress=False,timeout=15,prepost=False)
            for sym in group:
                try:
                    h=data[sym].dropna(subset=["Close"]);frames[sym]=h;quotes[sym]=summarize_bars(h,at)
                except Exception as e:quotes[sym]={"status":type(e).__name__}
        except Exception as e:
            for sym in group:quotes[sym]={"status":type(e).__name__}
    roll_guard=protect_roll_quotes(quotes,contracts,at)
    n,events=collect_events(db)
    bucket=at.replace(minute=at.minute//15*15,second=0,microsecond=0).isoformat()
    payload={"source":"Yahoo Finance (not guaranteed realtime)","quotes":quotes,"roster_meta":roster_meta,"event_sources":events,"event_count":n,"cash_and_futures_distinct":True,"dated_contracts":contracts,"roll_guard_active":roll_guard,"captured_at":at.isoformat()}
    db.upsert("market_snapshots",[{"bucket":bucket,"captured_at":at.isoformat(),"payload":payload}])
    evaluated=evaluate(db,frames,at)
    return {"symbols":len(symbols),"fresh":sum(x.get("status")=="OK" for x in quotes.values()),"ym":quotes.get("YM=F"),"dated_ym":quotes.get(contracts["YM=F"]),"dated_contracts":contracts,"roll_guard_active":roll_guard,"events":n,"event_sources":events,"evaluated":evaluated}
