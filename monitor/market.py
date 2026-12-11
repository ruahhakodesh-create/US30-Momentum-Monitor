"""Intraday observations and high-impact event discovery. No LLM."""
import hashlib, re
from datetime import timedelta, timezone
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
QUERIES={"macro":"Federal Reserve OR CPI OR payrolls OR Treasury yields OR PCE","systemic":"stock market tariffs sanctions oil shock war central bank financial crisis","sectors":"US stocks sector earnings semiconductor bank energy industrial healthcare market outlook"}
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
def collect_events(db,wide=False):
    feeds=dict(FEEDS); queries={**QUERIES,**(WIDE if wide else {})}; status={}
    for k,q in queries.items():
        feeds[k]="https://news.google.com/rss/search?"+requests.compat.urlencode({"q":q+" when:"+("7d" if wide else "1d"),"hl":"en-US","gl":"US","ceid":"US:en"})
    rows=[];at=now()
    for name,url in feeds.items():
        try:
            res=requests.get(url,timeout=18,headers={"User-Agent":"Mozilla/5.0 US30 monitor"});res.raise_for_status()
            f=feedparser.parse(res.content); count=0
            for entry in f.entries[:35]:
                title=str(entry.get("title","")).strip();link=str(entry.get("link",""))
                if not title or urlsplit(link).scheme not in ("http","https"):continue
                dt=event_time(entry)
                if dt and (dt>at+timedelta(minutes=2) or dt<at-timedelta(days=14 if wide else 2)):continue
                # Stable URL/title key; first_seen is immutable. No claim that every hit is material.
                key=hashlib.sha256(link.encode()).hexdigest()
                snippet=BeautifulSoup(str(entry.get("summary","")),"html.parser").get_text(" ",strip=True)[:350]
                source=entry.get("source") or {}
                rows.append({"id":key,"first_seen":at.isoformat(),"published_at":dt.isoformat() if dt else None,"payload":{"title":title[:300],"url":link,"publisher":source.get("title") or name,"theme":name,"snippet":snippet,"source_type":"OFFICIAL" if name in FEEDS else "DISCOVERY_VERIFY_ORIGINAL"}});count+=1
            status[name]={"status":"OK" if count else "EMPTY_OR_STALE","count":count}
        except Exception as e:status[name]={"status":type(e).__name__}
    unique={r["id"]:r for r in rows}
    for start in range(0,len(unique),100):db.upsert("market_events",list(unique.values())[start:start+100],ignore=True)
    return len(unique),status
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
    pending=db.get("forecasts",{"select":"id,target_at,baseline_symbol,baseline_price,evidence,horizon","evaluated_at":"is.null","target_at":"lte."+at.isoformat(),"limit":"100"})
    count=0
    for f in pending:
        symbol=f.get("baseline_symbol"); base=num(f.get("baseline_price"))
        h=frames.get(symbol);target=pd.Timestamp(f["target_at"])
        outcome=None
        if h is not None and not h.empty and base and base>0:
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
    symbols=list(dict.fromkeys(tickers+MARKETS)); quotes={};frames={}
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
    n,events=collect_events(db)
    bucket=at.replace(minute=at.minute//15*15,second=0,microsecond=0).isoformat()
    payload={"source":"Yahoo Finance (not guaranteed realtime)","quotes":quotes,"roster_meta":roster_meta,"event_sources":events,"event_count":n,"cash_and_futures_distinct":True,"captured_at":at.isoformat()}
    db.upsert("market_snapshots",[{"bucket":bucket,"captured_at":at.isoformat(),"payload":payload}])
    evaluated=evaluate(db,frames,at)
    return {"symbols":len(symbols),"fresh":sum(x.get("status")=="OK" for x in quotes.values()),"ym":quotes.get("YM=F"),"events":n,"event_sources":events,"evaluated":evaluated}
