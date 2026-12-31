"""Independent primary and secondary information sources, without LLM calls.
Missing entitlements, missing dates and inaccessible issuer pages are explicit.
"""
import concurrent.futures, hashlib, json, os, re
from datetime import datetime, date, time, timedelta, timezone
from urllib.parse import urljoin, urlsplit
from email.utils import parsedate_to_datetime
import requests
import pandas as pd
from bs4 import BeautifulSoup
from .common import now, stamp, num, clean, NY

# Official release listings, not guessed vendor feeds. Each listing is fetched
# directly, then a linked RSS/Atom feed or individually dated release is parsed.
IR={
"AAPL":"https://investor.apple.com/investor-relations/",
"AMGN":"https://investors.amgen.com/news-releases",
"AMZN":"https://ir.aboutamazon.com/overview/default.aspx",
"AXP":"https://ir.americanexpress.com/investor-relations/default.aspx",
"BA":"https://investors.boeing.com/investors/news/default.aspx",
"CAT":"https://www.caterpillar.com/en/news/corporate-press-releases.html",
"CRM":"https://investor.salesforce.com/news/",
"CSCO":"https://investor.cisco.com/news/",
"CVX":"https://www.chevron.com/newsroom/archive?contenttype=press+release",
"DIS":"https://investors.thewaltdisneycompany.com/news/",
"GOOGL":"https://abc.xyz/investor/news/",
"GS":"https://www.goldmansachs.com/pressroom/",
"HD":"https://ir.homedepot.com/news-releases/2026",
"HON":"https://investor.honeywell.com/",
"IBM":"https://newsroom.ibm.com/latest-news-corporate?l=25",
"JNJ":"https://investor.jnj.com/overview/",
"JPM":"https://www.jpmorganchase.com/ir/news",
"KO":"https://investors.coca-colacompany.com/news-events/press-releases",
"MCD":"https://corporate.mcdonalds.com/corpmcd/our-stories/press-releases.html",
"MMM":"https://investors.3m.com/news-events/press-releases",
"MRK":"https://www.merck.com/media/news/",
"MSFT":"https://news.microsoft.com/source/tag/press-releases/",
"NKE":"https://investors.nike.com/news-events/press-releases",
"NVDA":"https://investor.nvidia.com/home/default.aspx",
"PG":"https://us.pg.com/newsroom/news-releases/",
"SHW":"https://investors.sherwin-williams.com/press-releases/",
"TRV":"https://investor.travelers.com/newsroom/press-releases/default.aspx",
"UNH":"https://www.unitedhealthgroup.com/newsroom/press-releases.html",
"V":"https://investor.visa.com/news/",
"WMT":"https://stock.walmart.com/",
}
# Explicitly published feeds and a bounded probe of the common Q4 RSS endpoint.
# A probe is never counted as a working source unless valid, dated feed entries
# are actually returned. These are public endpoints; never bypass HTTP blocks.
IR_RSS={
"AAPL":"https://www.apple.com/newsroom/rss-feed.rss",
"BA":"https://investors.boeing.com/rss/pressrelease.aspx",
"NVDA":"https://nvidianews.nvidia.com/cats/press_release.xml",
}
# Separate public first-party newsroom, not a way around a blocked endpoint.
IR_ALTERNATE={"AMZN":"https://www.aboutamazon.com/news/company-news"}
# Walmart investor relations explicitly links releases on its corporate domain.
IR_DOCUMENT_HOSTS={"WMT":{"corporate.walmart.com"},"AMZN":{"aboutamazon.com"}}
Q4_IR={"AMZN","AXP","CRM","CSCO","DIS","GOOGL","JNJ","SHW","TRV","V"}
PRIMARY_FEEDS={
"official_bea":"https://apps.bea.gov/rss/rss.xml",
"official_treasury_announcements":"https://www.treasurydirect.gov/TA_WS/securities/announced/rss",
"official_treasury_auctions":"https://www.treasurydirect.gov/TA_WS/securities/auctioned/rss",
"official_eia":"https://www.eia.gov/rss/press_rss.xml",
"official_eia_energy":"https://www.eia.gov/rss/todayinenergy.xml",
"official_ecb":"https://www.ecb.europa.eu/rss/press.html",
}
OFFICIAL_LISTINGS={
"official_treasury_news":"https://home.treasury.gov/news/press-releases",
"official_white_house_actions":"https://www.whitehouse.gov/presidential-actions/",
"official_house_china":"https://chinaselectcommittee.house.gov/media/press-releases",
}
TRADE_POLICY_FEEDS={"official_white_house_actions","official_house_china"}
def priority_trade_policy(row):
    """Prioritize official decision documents, not predicted direction.
    The original release must still be fetched and verified before inference.
    """
    p=row.get("payload") or {}
    feed=p.get("feed");title=str(p.get("title") or "")
    if feed not in TRADE_POLICY_FEEDS or p.get("source_type")!="OFFICIAL":return False
    if not https_url(p.get("url")) or not same_host(p["url"],OFFICIAL_LISTINGS[feed]):return False
    if re.search(r"\badjusting imports\b",title,re.I):return True
    topic=re.search(r"\b(tariffs?|dut(?:y|ies)|export controls?|import restrictions?|trade restrictions?|sanctions|export restrictions?)\b",title,re.I)
    action=re.search(r"\b(pass(?:es|ed)|approv(?:es|ed)|impos(?:es|ed|ing)|sign(?:s|ed)|adopt(?:s|ed)|announc(?:es|ed|ing)|order(?:s|ed)|proclamation)\b",title,re.I)
    return bool(topic and action and not re.search(r"\b(floor remarks|hearing notice|opening statement|media package)\b",title,re.I))
BLS_CAL="https://www.bls.gov/schedule/news_release/bls.ics"
BEA_CAL="https://www.bea.gov/news/schedule"
FMP_BASE="https://financialmodelingprep.com/stable/"
FMP_FIELDS={
"analyst-estimates":("date","epsAvg","epsLow","epsHigh","revenueAvg","revenueLow","revenueHigh","numAnalystsEps","numAnalystsRevenue"),
"price-target-consensus":("targetHigh","targetLow","targetConsensus","targetMedian"),
"grades-consensus":("strongBuy","buy","hold","sell","strongSell","consensus"),
}
UA={"User-Agent":"Mozilla/5.0 (compatible; US30 information monitor)","Accept":"text/html, application/rss+xml, application/atom+xml, application/xml, */*"}
DATE_PAT=re.compile(r"\b(?:\d{4}-\d{2}-\d{2}|(?:January|February|March|April|May|June|July|August|September|October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.?\s+\d{1,2},?\s+\d{4}|\d{1,2}[./]\d{1,2}[./]\d{4})\b",re.I)

def state(db,key):
    return next(iter(db.get("api_monitor_control",{"key":"eq."+key,"select":"payload","limit":"1"})),{}).get("payload") or {}
def put(db,key,payload):
    db.upsert("api_monitor_control",[{"key":key,"payload":clean(payload),"updated_at":stamp()}])

def publication(value):
    """Return original publication value, precision and ordering timestamp.
    Midnight for a date-only item is only a database ordering key.
    """
    if value is None:return None
    if isinstance(value,(int,float)) and not isinstance(value,bool):
        try:
            d=datetime.fromtimestamp(value,timezone.utc)
            return d.isoformat(),"TIMESTAMP",d
        except (ValueError,OverflowError,OSError):return None
    raw=str(value).strip()
    if not raw:return None
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}",raw):raise ValueError()
        d=datetime.fromisoformat(raw.replace("Z","+00:00"))
        if d.tzinfo is not None:return d.isoformat(),"TIMESTAMP",d.astimezone(timezone.utc)
    except ValueError:
        try:
            d=parsedate_to_datetime(raw)
            if d.tzinfo is not None:return d.isoformat(),"TIMESTAMP",d.astimezone(timezone.utc)
        except (TypeError,ValueError,OverflowError):pass
    m=DATE_PAT.search(raw)
    if not m:return None
    v=re.sub(r"(?i)\bSept\.","Sep",m.group())
    v=re.sub(r"(?i)([a-z])\.",r"\1",v)
    v=re.sub(r"(?i)\bSept\b","Sep",v)
    if re.fullmatch(r"\d{1,2}\.\d{1,2}\.\d{4}",v):v=v.replace(".","/")
    for fmt in ("%Y-%m-%d","%B %d, %Y","%b %d, %Y","%B %d %Y","%b %d %Y","%m/%d/%Y"):
        try:
            d=datetime.strptime(v,fmt).date()
            return d.isoformat(),"DATE",datetime.combine(d,time.min,timezone.utc)
        except ValueError:pass
    return None

def same_host(a,b):
    def h(u):return (urlsplit(u).hostname or "").lower().removeprefix("www.")
    return bool(h(a) and h(a)==h(b))
def https_url(u):
    try:return urlsplit(u).scheme=="https" and bool(urlsplit(u).hostname) and not urlsplit(u).username
    except (TypeError,ValueError):return False
def event(name,title,url,pub,at,snippet="",official=False,theme=None,publisher=None):
    if not title or not https_url(url) or not pub:return None
    value,precision,index=pub
    if index<at-timedelta(days=3) or index>at+timedelta(minutes=2):return None
    return {"id":hashlib.sha256(url.encode()).hexdigest(),"first_seen":at.isoformat(),"published_at":index.isoformat(),
       "payload":{"title":str(title),"url":url,"publisher":publisher or name,"theme":theme or name,
       "snippet":str(snippet or ""),"source_type":"OFFICIAL" if official else "DISCOVERY_VERIFY_ORIGINAL",
       "feed":name,"publication_time":value,"publication_precision":precision}}

def metrics(rows,meta,at):
    # Observed sample lag, NOT a measure of all unseen/missed news. Date-only
    # entries cannot yield minute-level lag. First discovery in DB is retained.
    lags=[]
    for r in rows:
        p=r["payload"]
        if p.get("publication_precision") in ("DATE","API_OBSERVED_AT"):continue
        try:lags.append(max(0,(at-datetime.fromisoformat(r["published_at"].replace("Z","+00:00"))).total_seconds()/60))
        except (TypeError,ValueError):pass
    return {**meta,"recent_rows":len(rows),"timestamp_rows":len(lags),"date_only_rows":sum(r["payload"].get("publication_precision") in ("DATE","API_OBSERVED_AT") for r in rows),
            "oldest_sample_age_min":round(max(lags),1) if lags else None,"newest_sample_age_min":round(min(lags),1) if lags else None,
            "measured_at":at.isoformat()}

def upsert_events(db,rows):
    unique={r["id"]:r for r in rows}
    for i in range(0,len(unique),100):db.upsert("market_events",list(unique.values())[i:i+100],ignore=True)
    return len(unique)

def linked_official_document(name,link,listing):
    if not https_url(link):return False
    if same_host(link,listing):return True
    host=(urlsplit(link).hostname or "").lower().removeprefix("www.")
    return host in IR_DOCUMENT_HOSTS.get(name.removeprefix("ir_"),set()) and name.startswith("ir_") and urlsplit(link).path.startswith("/news/")

def extract_listing(name,url,html,at,theme):
    soup=BeautifulSoup(html,"html.parser")
    dated={};newest=None
    def release_url(href):
        try:link=urljoin(url,href or "");path=urlsplit(link).path
        except (ValueError,TypeError):return None
        if not linked_official_document(name,link,url) or link.rstrip("/")==url.rstrip("/"):return None
        if not re.search(r"news|press|release|story|stories|article|media|presidential-actions",path,re.I) or path.lower().endswith((".pdf",".zip",".xlsx")):return None
        return link
    def add(link,title,pub):
        if not pub or pub[2]>at+timedelta(minutes=2) or not 12<=len(title)<=300:return
        previous=dated.get(link)
        if previous is None or (pub[1]=="TIMESTAMP" and previous[1][1]=="DATE"):
            dated[link]=(title,pub)
    # Structured publication metadata, only from the actual item (not an
    # enclosing WebPage date, its modification time, or a date in a headline).
    def walk(obj):
        if isinstance(obj,list):
            for item in obj:yield from walk(item)
        elif isinstance(obj,dict):
            yield obj
            for key in ("@graph","itemListElement","item","mainEntity"):
                yield from walk(obj.get(key))
    for tag in soup.select('script[type="application/ld+json"]'):
        try:items=json.loads(tag.string or tag.get_text())
        except (ValueError,TypeError):continue
        for item in walk(items):
            types=item.get("@type",[]);types=[types] if isinstance(types,str) else types
            if not isinstance(types,list) or not any(t in ("NewsArticle","Article","PressRelease") for t in types):continue
            raw=item.get("url") or item.get("mainEntityOfPage") or item.get("@id")
            if isinstance(raw,dict):raw=raw.get("@id") or raw.get("url")
            title=item.get("headline") or item.get("name")
            if not isinstance(raw,str) or not isinstance(title,str):continue
            link=release_url(raw)
            if link:add(link,title.strip(),publication(item.get("datePublished")))
    generic=re.compile(r"^(?:read|learn|view|see|more|details|continue|full (?:story|release|article))(?:\s+(?:more|release|press release|article|story|details|the press release))?[ .›»→]*$",re.I)
    for a in soup.find_all("a",href=True):
        link=release_url(a["href"])
        if not link:continue
        text=" ".join(a.stripped_strings)
        text=re.sub(r"\s+(?:view|read) (?:the )?press release$","",text,flags=re.I)
        direct=12<=len(text)<=300 and not generic.fullmatch(text)
        for parent in list(a.parents)[:8]:
            if parent.name in ("main","body","html","nav","footer","[document]"):break
            txt=" ".join(parent.stripped_strings)
            if len(txt)>2200:break
            # Never borrow the date or title from a neighboring release card.
            siblings={x for tag in parent.find_all("a",href=True) if (x:=release_url(tag["href"]))}
            if siblings-{link}:break
            title=text if direct else None
            if not title:
                headings={" ".join(x.stripped_strings) for x in parent.select("h2,h3,h4,h5,[itemprop=headline]")}
                headings={x for x in headings if 12<=len(x)<=300 and not generic.fullmatch(x)}
                if len(headings)==1:title=next(iter(headings))
                elif len(headings)>1:break
            ts=[]
            for tag in parent.select("time, [itemprop=datePublished], [class*='date'], [class*='Date']"):
                if tag.get("itemprop")=="dateModified":continue
                raw=tag.get("datetime") or tag.get("content") or tag.get_text(" ",strip=True)
                if not raw:continue
                if not (tag.get("datetime") or tag.get("content") or DATE_PAT.match(str(raw).strip())):continue
                p=publication(raw)
                if p:ts.append(p)
            if not ts:
                # Separate visible date text, not the release title or body
                # mentioning a future earnings date. Support date + category.
                for node in parent.find_all(string=True):
                    if node.find_parent(["a","h1","h2","h3","h4","h5","h6","script","style"]):continue
                    raw=str(node).strip();match=DATE_PAT.match(raw)
                    if not match:continue
                    rest=raw[match.end():].strip()
                    if rest and not re.match(r"^[|·–—]",rest):continue
                    if p:=publication(match.group()):ts.append(p)
            days={p[2].date() for p in ts}
            if len(days)>1:break
            if title and len(days)==1:
                exact={p[2] for p in ts if p[1]=="TIMESTAMP"}
                if len(exact)>1:break
                pub=next((p for p in ts if p[1]=="TIMESTAMP"),ts[0])
                add(link,title,pub);break
            if parent.name in ("article","li","tr"):break
    result=[]
    for link,(title,pub) in dated.items():
        if newest is None or pub[2]>newest:newest=pub[2]
        row=event(name,title,link,pub,at,official=True,theme=theme)
        if row:result.append(row)
    status="OK" if result else "NO_RECENT_ITEMS" if dated else "NO_DATED_RELEASES"
    return result,{"status":status,"dated_links":len(dated),"latest_published_at":newest.isoformat() if newest else None,"url":url,"method":"DATED_HTML"}

def primary_feed(name,url,at):
    from .market import read_feed
    rows,meta=read_feed(name,url,at,wide=True,official=True)
    # A primary RSS channel with old releases is only healthy as a transport;
    # freshness and coverage are reported separately.
    rows=[r for r in rows if r["published_at"]>=(at-timedelta(days=3)).isoformat()]
    if not rows and meta.get("status")=="OK":meta={**meta,"status":"NO_RECENT_ITEMS"}
    for r in rows:r["payload"].update(publication_time=r["published_at"],publication_precision="TIMESTAMP")
    return rows,metrics(rows,meta,at)

def issuer_listing(name,url,at,theme):
    try:
        r=requests.get(url,headers=UA,timeout=12);r.raise_for_status()
        final=r.url
        if not same_host(final,url):return [],metrics([],{"status":"UNVERIFIED_REDIRECT","url":url},at)
        soup=BeautifulSoup(r.content,"html.parser")
        # Prefer an explicitly linked feed on the same issuer host.
        for link in soup.select("link[rel=alternate][href], a[href]"):
            href=link.get("href","");kind=link.get("type","")
            if not ("rss" in kind.lower() or "atom" in kind.lower() or re.search(r"(?:rss|atom)(?:[./?]|$)",href,re.I)):continue
            u=urljoin(final,href)
            if not https_url(u) or not same_host(u,final):continue
            rows,meta=primary_feed(name,u,at)
            if meta["status"] in ("OK","NO_RECENT_ITEMS"):
                for row in rows:row["payload"]["theme"]=theme
                return rows,{**meta,"method":"LINKED_FEED","listing_url":url}
            break
        rows,meta=extract_listing(name,final,r.content,at,theme)
        return rows,metrics(rows,{**meta,"http_status":r.status_code},at)
    except requests.HTTPError as e:return [],metrics([],{"status":"HTTP_ERROR","http_status":e.response.status_code if e.response is not None else None,"url":url},at)
    except Exception as e:return [],metrics([],{"status":type(e).__name__,"url":url},at)

def issuer_news(ticker,url,at):
    name="ir_"+ticker;theme="company_"+ticker
    candidate=IR_RSS.get(ticker)
    if not candidate and ticker in Q4_IR:
        candidate="https://"+urlsplit(url).netloc+"/rss/pressrelease.aspx"
    if candidate:
        rows,meta=primary_feed(name,candidate,at)
        if meta["status"] in ("OK","NO_RECENT_ITEMS") and meta.get("latest_published_at"):
            for row in rows:row["payload"]["theme"]=theme
            return rows,{**meta,"method":"DIRECT_RSS","listing_url":url}
    rows,meta=issuer_listing(name,url,at,theme)
    if meta.get("status")=="NO_DATED_RELEASES" and ticker in IR_ALTERNATE:
        alternate,alt_meta=issuer_listing(name,IR_ALTERNATE[ticker],at,theme)
        if alt_meta.get("status") in ("OK","NO_RECENT_ITEMS") and alt_meta.get("latest_published_at"):
            return alternate,{**alt_meta,"fallback":"OFFICIAL_COMPANY_NEWSROOM","primary":meta}
        meta={**meta,"alternate":alt_meta}
    return rows,meta

def collect_primary(db,tickers):
    at=now()
    jobs=[(k,u,None) for k,u in PRIMARY_FEEDS.items()]
    jobs.extend((k,u,k) for k,u in OFFICIAL_LISTINGS.items())
    for ticker in tickers:
        if ticker in IR:
            url=IR[ticker]
            if ticker=="HD":url=url.rsplit("/",1)[0]+"/"+str(at.astimezone(NY).year)
            jobs.append(("ir_"+ticker,url,"company_"+ticker))
    def run(job):
        k,u,theme=job
        return k,issuer_news(k[3:],u,at) if k.startswith("ir_") else issuer_listing(k,u,at,theme) if theme else primary_feed(k,u,at)
    rows=[];health={"ir_"+t:{"status":"NO_CONFIGURED_ISSUER_SOURCE"} for t in tickers if t not in IR}
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        for k,(items,meta) in pool.map(run,jobs):
            health[k]=meta;rows.extend(items)
    upsert_events(db,rows)
    return health

def yahoo_rows(ticker,items,at):
    rows=[]
    for n in items or []:
        if not isinstance(n,dict):continue
        c=n.get("content",n)
        if not isinstance(c,dict):continue
        u=c.get("url") or (c.get("canonicalUrl") or {}).get("url") or c.get("link")
        provider=c.get("provider")
        if isinstance(provider,dict):provider=provider.get("displayName")
        p=publication(c.get("published_at") or c.get("pubDate") or c.get("providerPublishTime"))
        r=event("yahoo_"+ticker,c.get("title"),u,p,at,c.get("snippet") or c.get("summary"),
                theme="company_"+ticker,publisher=c.get("publisher") or provider or "Yahoo Finance")
        if r:rows.append(r)
    return rows
def collect_yahoo(db,tickers,mode):
    at=now();last=state(db,"yahoo_news_poll")
    try:
        age=(at-datetime.fromisoformat(last["at"])).total_seconds()
        if 0<=age<3600:return {k:{**v,"cached":True} for k,v in last["health"].items()}
    except (KeyError,ValueError,TypeError):pass
    def one(t):
        try:
            import yfinance as yf
            news=yf.Ticker(t).get_news(count=8) or []
            rows=yahoo_rows(t,news,at)
            return t,rows,metrics(rows,{"status":"OK" if rows else "NO_DATED_RECENT_ITEMS" if news else "NO_RESULTS","received":len(news)},at)
        except Exception as e:return t,[],metrics([],{"status":type(e).__name__},at)
    rows=[];health={}
    # Daily's existing Yahoo news fetch is reused when it belongs to this run.
    if mode in ("daily","all"):
        day=at.astimezone(NY).date().isoformat()
        stored=db.get("fundamental_daily",{"day":"eq."+day,"select":"ticker,payload,captured_at","limit":"31"})
        for item in stored:
            t=item["ticker"];p=item["payload"];news=p.get("news")
            if t not in tickers:continue
            found=yahoo_rows(t,news,at);rows.extend(found)
            status=p.get("errors",{}).get("news") or ("OK" if found else "NO_DATED_RECENT_ITEMS" if news else "NO_RESULTS")
            health["yahoo_"+t]=metrics(found,{"status":status,"method":"DAILY_SNAPSHOT"},at)
    missing=[t for t in tickers if "yahoo_"+t not in health]
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        for ticker,found,meta in pool.map(one,missing):
            rows.extend(found);health["yahoo_"+ticker]=meta
    upsert_events(db,rows)
    put(db,"yahoo_news_poll",{"at":at.isoformat(),"health":health})
    return health

class FMP:
    """Optional read-only provider, capped below the advertised free quota.
    No key in logs, errors, database or source URLs.
    """
    def __init__(self,db):
        self.db=db;self.key=os.getenv("FMP_API_KEY","").strip()
        self.usage=state(db,"fmp_usage")
    def get(self,endpoint,params):
        if not self.key:return None,"MISSING_KEY"
        at=now()
        cutoff=(at-timedelta(hours=24)).isoformat()
        calls=[t for t in self.usage.get("calls",[]) if t>=cutoff]
        if len(calls)>=200:return None,"LOCAL_QUOTA_GUARD"
        calls.append(at.isoformat());self.usage={"calls":calls};put(self.db,"fmp_usage",self.usage)
        try:
            r=requests.get(FMP_BASE+endpoint,params={**params,"apikey":self.key},timeout=12)
            if r.status_code in (401,402,403):return None,"ENTITLEMENT_OR_KEY_"+str(r.status_code)
            if r.status_code==429:return None,"RATE_LIMIT"
            if r.status_code!=200:return None,"HTTP_"+str(r.status_code)
            data=r.json()
            if not isinstance(data,list):return None,"INVALID_RESPONSE"
            return data,"OK" if data else "EMPTY"
        except Exception as e:return None,type(e).__name__

def fmp_daily(db,tickers):
    client=FMP(db);out={t:{"source":"Financial Modeling Prep","retrieved_at":stamp(),"status":{},"data":{}} for t in tickers}
    if not client.key:
        for t in tickers:out[t]["status"]={k:"MISSING_KEY" for k in FMP_FIELDS}
        return out
    # Probe the most commonly covered Basic ticker first. Endpoint access
    # denied for AAPL is not silently treated as a zero consensus.
    ordered=sorted(tickers,key=lambda t:t!="AAPL")
    for endpoint,fields in FMP_FIELDS.items():
        blocked=None
        for t in ordered:
            if blocked:data,status=None,blocked
            else:
                params={"symbol":t}
                if endpoint=="analyst-estimates":params.update(period="annual",page=0,limit=5)
                data,status=client.get(endpoint,params)
                if status in ("RATE_LIMIT","LOCAL_QUOTA_GUARD","ENTITLEMENT_OR_KEY_401") or (t=="AAPL" and status in ("ENTITLEMENT_OR_KEY_402","ENTITLEMENT_OR_KEY_403")):
                    blocked=status
            values=[{k:x[k] for k in fields if k in x} for x in (data or []) if isinstance(x,dict) and (not x.get("symbol") or x["symbol"]==t)]
            values=[v for v in values if v and any(x is not None for x in v.values())]
            if status=="OK" and not values:status="NO_USABLE_FIELDS"
            out[t]["status"][endpoint]=status
            if values:out[t]["data"][endpoint]=values[:5] if endpoint=="analyst-estimates" else values[:1]
    return out

def fmp_fingerprint(x):
    # Retrieval time, transient access failures and price data are not revisions.
    data=(x or {}).get("data") or {}
    return {k:v for k,v in data.items() if v}

def merge_calendar(previous,items,at):
    """Keep the last observed forecast strictly BEFORE its scheduled release.
    Never backfill an 'expected' value from a post-release calendar response.
    """
    keep={}
    for k,v in previous.items():
        try:
            when=datetime.fromisoformat(v["scheduled_at"])
            if at-timedelta(days=3)<=when<=at+timedelta(days=8):keep[k]=v
        except (KeyError,TypeError,ValueError):pass
    for x in items or []:
        if not isinstance(x,dict) or x.get("country")!="US" or str(x.get("impact","")).lower() not in ("high","medium"):continue
        title=x.get("event")
        try:
            d=datetime.fromisoformat(str(x["date"]).replace("Z","+00:00"))
            d=d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d.astimezone(timezone.utc)
        except (KeyError,ValueError,TypeError):continue
        if not title or not at-timedelta(days=3)<=d<=at+timedelta(days=8):continue
        k=hashlib.sha256((str(title)+"|"+d.isoformat()+"|"+str(x.get("unit"))).encode()).hexdigest()
        row={**keep.get(k,{}),"event":str(title)[:180],"scheduled_at":d.isoformat(),"unit":x.get("unit"),
             "impact":x.get("impact"),"source":FMP_BASE+"economic-calendar","previous":num(x.get("previous"))}
        estimate=num(x.get("estimate"));actual=num(x.get("actual"))
        if at<d and estimate is not None and actual is None:
            row.update(pre_release_estimate=estimate,estimate_observed_at=at.isoformat())
        if at>=d and actual is not None:
            row.update(vendor_actual=actual,actual_observed_at=at.isoformat(),actual_status="VERIFY_OFFICIAL_RELEASE")
        keep[k]=row
    return keep

def fmp_calendar(db):
    at=now();prior=state(db,"fmp_macro_calendar")
    try:
        age=(at-datetime.fromisoformat(prior["at"])).total_seconds()
        # A denied endpoint is not polled 96 times per day.
        interval=900 if prior.get("status") in ("OK","EMPTY") else 43200
        if 0<=age<interval and not (prior.get("status")=="MISSING_KEY" and os.getenv("FMP_API_KEY","").strip()):return {**prior,"cached":True}
    except (KeyError,ValueError,TypeError):pass
    client=FMP(db)
    items,status=client.get("economic-calendar",{"from":(at.date()-timedelta(days=3)).isoformat(),"to":(at.date()+timedelta(days=7)).isoformat()})
    rows=merge_calendar(prior.get("entries",{}),items,at)
    result={"at":at.isoformat(),"status":status,"entries":rows}
    put(db,"fmp_macro_calendar",result)
    return result

def parse_bls_calendar(text,at):
    rows=[];event_data=None
    for line in re.sub(r"\r?\n[ \t]","",text).splitlines():
        if line=="BEGIN:VEVENT":event_data={}
        elif line=="END:VEVENT" and event_data is not None:
            try:
                raw=event_data["DTSTART"];name=event_data["SUMMARY"]
                if raw.endswith("Z"):when=datetime.strptime(raw,"%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
                elif event_data.get("DTSTART_TZ")=="America/New_York":when=datetime.strptime(raw,"%Y%m%dT%H%M%S").replace(tzinfo=NY)
                else:when=None
                if when and at-timedelta(days=3)<=when<=at+timedelta(days=7):
                    rows.append({"event":name.replace(r"\,",","),"scheduled_at":when.isoformat(),"source":BLS_CAL,"consensus":None})
            except (KeyError,ValueError):pass
            event_data=None
        elif event_data is not None and ":" in line:
            key,val=line.split(":",1);parts=key.split(";")
            event_data[parts[0]]=val
            if parts[0]=="DTSTART":
                for p in parts[1:]:
                    if p.startswith("TZID="):event_data["DTSTART_TZ"]=p[5:]
    return rows

def official_calendar(db):
    at=now();prior=state(db,"official_macro_calendar")
    try:
        if 0<=(at-datetime.fromisoformat(prior["at"])).total_seconds()<21600:return prior
    except (KeyError,TypeError,ValueError):pass
    entries=[];health={}
    try:
        r=requests.get(BLS_CAL,headers=UA,timeout=12);r.raise_for_status()
        if "BEGIN:VCALENDAR" not in r.text:raise ValueError()
        rows=parse_bls_calendar(r.text,at);entries.extend(rows);health["bls_calendar"]="OK" if rows else "NO_DATED_UPCOMING_RELEASES"
    except requests.HTTPError as e:health["bls_calendar"]="HTTP_"+str(e.response.status_code if e.response is not None else "ERROR")
    except Exception as e:health["bls_calendar"]=type(e).__name__
    try:
        r=requests.get(BEA_CAL,headers=UA,timeout=12);r.raise_for_status()
        soup=BeautifulSoup(r.content,"html.parser");rows=[]
        for tr in soup.select("tr"):
            cells=tr.find_all("td")
            if len(cells)<2:continue
            raw=" ".join(cells[0].stripped_strings)
            title=" ".join(cells[-1].stripped_strings)
            # BEA page explicitly reports Eastern time.
            for year in (at.astimezone(NY).year,at.astimezone(NY).year+1):
                try:when=datetime.strptime(raw+" "+str(year),"%B %d %I:%M %p %Y").replace(tzinfo=NY)
                except ValueError:continue
                if title and at-timedelta(days=3)<=when<=at+timedelta(days=7):
                    rows.append({"event":title[:200],"scheduled_at":when.isoformat(),"source":BEA_CAL,"consensus":None})
        entries.extend(rows);health["bea_calendar"]="OK" if rows else "NO_DATED_UPCOMING_RELEASES"
    except requests.HTTPError as e:health["bea_calendar"]="HTTP_"+str(e.response.status_code if e.response is not None else "ERROR")
    except Exception as e:health["bea_calendar"]=type(e).__name__
    result={"at":at.isoformat(),"health":health,"entries":entries[:50]}
    put(db,"official_macro_calendar",result)
    return result

def macro_context(db):
    calendar=fmp_calendar(db);official=official_calendar(db)
    watch=state(db,"macro_watch_calendar")
    dol_rows=[r for r in watch.get("entries",[]) if r.get("group")=="DOL_CLAIMS"]
    dol_health={"DOL":watch.get("health",{}).get("DOL","UNAVAILABLE")}
    surveyed=state(db,"macro_pre_release_consensus")
    return {"survey_consensus":sorted(surveyed.get("entries",{}).values(),key=lambda x:x["scheduled_at"])[-20:],
            "vendor_calendar_status":calendar.get("status"),"vendor_calendar_observed_at":calendar.get("at"),
            "vendor_events":sorted(calendar.get("entries",{}).values(),key=lambda x:x["scheduled_at"])[:60],
            "official_release_schedule":official.get("entries",[])+dol_rows,"official_schedule_health":{**official.get("health",{}),**dol_health},
            "note":"Only a pre_release_estimate with observation strictly before the release is a stored expectation; vendor actual requires official verification. Schedule alone is not consensus."}

def official_direct_evidence(row,full=False):
    """Fetch the original document only from a configured official hostname.
    Exact source date is preserved; do not use an inferred time of day.
    A listing headline or snippet alone cannot verify a release.
    """
    p=row["payload"];feed=p.get("feed") or "";u=p.get("url")
    if p.get("source_type")!="OFFICIAL" or not https_url(u):return []
    if feed.startswith("ir_"):base=IR.get(feed[3:])
    else:base=PRIMARY_FEEDS.get(feed) or OFFICIAL_LISTINGS.get(feed) or {"fed":"https://www.federalreserve.gov/feeds/press_all.xml","bls":"https://www.bls.gov/feed/bls_latest.rss","census_indicators":"https://www.census.gov/economic-indicators/indicator.xml"}.get(feed)
    if not base:return []
    allowed=same_host(u,base) or (feed.startswith("ir_") and bool(IR_RSS.get(feed[3:])) and same_host(u,IR_RSS[feed[3:]]))
    if feed.startswith("ir_") and linked_official_document(feed,u,base):allowed=True
    if feed=="official_bea":allowed=(urlsplit(u).hostname or "") in ("www.bea.gov","bea.gov","apps.bea.gov")
    if not allowed:return []
    try:
        # Redirects are permitted only within the configured origin. No
        # credential is sent to publisher URLs.
        r=requests.get(u,headers=UA,timeout=12,allow_redirects=False)
        if r.status_code!=200:return []
        soup=BeautifulSoup(r.content,"html.parser")
        h=soup.find("h1");title=" ".join(h.stripped_strings) if h else ""
        if len(title)<15:return []
        # Reject landing/index pages and require the release title to match
        # the discovered headline, not simply the host.
        words=lambda s:{w for w in re.findall(r"[a-z0-9]+",s.lower()) if len(w)>3}
        a,b=words(title),words(p.get("title",""))
        if not b or len(a&b)<max(2,min(len(b),len(a))//2):return []
        body=soup.find("article") or soup.find("main") or soup.select_one("[role=main]")
        if body is None:return []
        for x in body.select("script,style,nav,footer,aside,form"):x.decompose()
        paragraphs=[" ".join(x.stripped_strings) for x in body.select("p,li,table")]
        paragraphs=[x for x in paragraphs if 35<len(x)<12000]
        if not paragraphs:return []
        text=" ".join(paragraphs)
        if len(text)<250:return []
        # Preserve the beginning and high-information paragraphs.
        ranked=[x for x in paragraphs if re.search(r"\d|guidance|outlook|forecast|expect|earnings|rate|policy|announc|revenue",x,re.I)]
        if priority_trade_policy(row):
            # Preserve operative provisions and exceptions as well as the
            # preamble; the applicable rate/date is often near the end.
            operative=[x for x in paragraphs if re.search(r"effective|ad valorem|shall be|shall apply|except|exempt|entry into force|effective date|applicable rate|export control",x,re.I)]
            excerpt=text if len(text)<=10000 else (text[:2500]+"\n"+"\n".join(operative))[:10000]
        else:
            excerpt=(text[:4500]+"\n"+"\n".join(ranked[:10]))[:10000]
        if full:excerpt=" ".join(body.stripped_strings)
        pub=p.get("publication_time")
        precision=p.get("publication_precision")
        if not pub or precision not in ("DATE","TIMESTAMP"):return []
        return [{"url":u,"title":title,"publication_time":pub,"publication_precision":precision,
                 "excerpt":excerpt,"origin":"DIRECT_OFFICIAL_RELEASE"}]
    except Exception:return []

# Direct retrieval of known original, publicly accessible company articles.
# No arbitrary URL fetching or paywall bypass. Google wrappers are resolved separately.
PUBLIC_PUBLISHERS={"reuters.com","apnews.com","cnbc.com","investing.com","finance.yahoo.com","uk.finance.yahoo.com","ca.finance.yahoo.com","au.finance.yahoo.com","sg.finance.yahoo.com",
                   "bbc.com","bbc.co.uk","ft.com","bloomberg.com","wsj.com","fool.com","marketwatch.com","marketbeat.com","fxstreet.com","benzinga.com","thestreet.com","gurufocus.com","stocktitan.net","cbsnews.com"}
GOOGLE_NEWS_HOST="news.google.com"

def allowed_article_url(url):
    try:
        p=urlsplit(url)
        return bool(https_url(url) and p.port in (None,443) and not p.password
                    and (p.hostname or "").lower().removeprefix("www.") in PUBLIC_PUBLISHERS
                    and p.path not in ("","/"))
    except (TypeError,ValueError):return False

def google_wrapper(url):
    try:
        p=urlsplit(url)
        return https_url(url) and p.hostname==GOOGLE_NEWS_HOST and p.port in (None,443) and not p.password and bool(re.fullmatch(r"/(?:rss/)?articles/[A-Za-z0-9_-]+",p.path))
    except (ValueError,TypeError):return False

def embedded_article_url(url):
    """Older public Google RSS links embed a URL. New opaque IDs are not URLs."""
    if not google_wrapper(url):return None
    import base64
    try:
        token=urlsplit(url).path.rsplit("/",1)[1]
        data=base64.urlsafe_b64decode(token+"="*((-len(token))%4))
        if not data.startswith(b"\x08\x13\x22"):return None
        pos=3;size=0;shift=0
        while pos<len(data) and shift<28:
            n=data[pos];pos+=1;size|=(n&127)<<shift
            if n<128:break
            shift+=7
        else:return None
        if not size or pos+size>len(data):return None
        target=data[pos:pos+size].decode("utf-8")
        return target if allowed_article_url(target) else None
    except (ValueError,UnicodeError,IndexError):return None

def resolve_google_article(url):
    """Use only the public link and explicit public redirects; no private RPC,
    anti-bot circumvention, arbitrary hosts or speculative URL construction."""
    if not google_wrapper(url):return None
    target=embedded_article_url(url)
    if target:return target
    try:
        with requests.get(url,headers=UA,timeout=(3,5),allow_redirects=False,stream=True) as resp:
            if resp.status_code in (301,302,303,307,308):
                target=urljoin(url,resp.headers.get("Location",""))
                return target if allowed_article_url(target) else None
            if resp.status_code!=200:return None
            body=bytearray()
            for chunk in resp.iter_content(16384):
                body.extend(chunk)
                if len(body)>400_000:return None
        soup=BeautifulSoup(bytes(body),"html.parser")
        # Only an explicitly identified canonical/redirect URL; ordinary links
        # on the interstitial are not proof of the article identity.
        candidates=[x.get("href") for x in soup.select('link[rel="canonical"]')]
        candidates += [x.get("content") for x in soup.select('meta[property="og:url"]')]
        for x in soup.select('meta[http-equiv]'):
            if str(x.get("http-equiv","")).lower()=="refresh":
                match=re.search(r"(?i)url\s*=\s*(.+)",str(x.get("content","")))
                if match:candidates.append(match.group(1).strip(" '\""))
        targets={x for x in candidates if allowed_article_url(x)}
        return next(iter(targets)) if len(targets)==1 else None
    except (requests.RequestException,ValueError,TypeError):return None


def publisher_direct_evidence(row,at=None,full=False):
    p=row.get("payload") or {};url=p.get("url")
    if not https_url(url):return []
    at=at or now()
    try:
        host=(urlsplit(url).hostname or "").lower().removeprefix("www.")
        if host not in PUBLIC_PUBLISHERS or urlsplit(url).port not in (None,443):return []
        # Restrict to a public page, never follow an untrusted redirect.
        import json
        with requests.get(url,headers=UA,timeout=(5,10),allow_redirects=False,stream=True) as resp:
            if resp.status_code!=200:return []
            body=bytearray()
            for chunk in resp.iter_content(32768):
                body.extend(chunk)
                if len(body)>2_000_000:return []
        soup=BeautifulSoup(bytes(body),"html.parser")
        h=soup.find("h1");title=" ".join(h.stripped_strings) if h else ""
        words=lambda value:{w for w in re.findall(r"[a-z0-9]+",value.casefold()) if len(w)>3}
        a,b=words(title),words(str(p.get("title") or ""))
        if not a or not b or len(a&b)<max(2,min(len(a),len(b))//2):return []
        dates=[]
        for tag in soup.select('meta[property="article:published_time"],meta[itemprop="datePublished"]'):
            value=publication(tag.get("content"))
            if value:dates.append(value)
        # Some publishers expose the original date in Article JSON-LD.
        def visit(data):
            if isinstance(data,list):
                for x in data:visit(x)
            elif isinstance(data,dict):
                kinds=data.get("@type",[])
                if isinstance(kinds,str):kinds=[kinds]
                if any(k in ("NewsArticle","Article","ReportageNewsArticle","BlogPosting") for k in kinds):
                    value=publication(data.get("datePublished"))
                    if value:dates.append(value)
                if "@graph" in data:visit(data["@graph"])
        for tag in soup.select('script[type="application/ld+json"]'):
            try:visit(json.loads(tag.string or tag.get_text()))
            except (TypeError,ValueError,RecursionError):continue
        if not dates or len({d[2].date() for d in dates})!=1:return []
        pub=next((x for x in dates if x[1]=="TIMESTAMP"),dates[0])
        if pub[2]<at-timedelta(days=4) or pub[2]>at:return []
        article=soup.find("article") or soup.find("main")
        if article is None:return []
        for tag in article.select("script,style,nav,footer,aside,form"):tag.decompose()
        paragraphs=[" ".join(x.stripped_strings) for x in article.find_all("p")]
        text=" ".join(x for x in paragraphs if len(x)>=35)
        if len(text)<250:return []
        # The source's actual metadata is included as an attributable date
        # fragment; not an invented publication time from the RSS headline.
        excerpt=("Publication date in original article metadata: "+pub[0]+"\n"+(" ".join(article.stripped_strings) if full else text))
        if not full:excerpt=excerpt[:4000]
        return [{"url":url,"title":title,"provider_publication":pub[0],"provider_precision":pub[1],
                 "excerpt":excerpt,"origin":"DIRECT_PUBLISHER"}]
    except (requests.RequestException,ValueError,TypeError,AttributeError):return []

def source_review_stats(reviews):
    stats={}
    for r in reviews:
        k=r["payload"].get("feed") or "unknown"
        counts=stats.setdefault(k,{})
        counts[r["status"]]=counts.get(r["status"],0)+1
    return stats

def first_seen_stats(rows):
    """Latency among captured unique URLs, not a measure of uncaptured news."""
    import statistics
    groups={}
    for r in rows:
        p=r.get("payload") or {};k=p.get("feed") or "unknown"
        g=groups.setdefault(k,{"lags":[],"dated_only":0,"captured":0})
        g["captured"]+=1
        if p.get("publication_precision") in ("DATE","API_OBSERVED_AT"):
            g["dated_only"]+=1;continue
        try:
            seen=datetime.fromisoformat(r["first_seen"].replace("Z","+00:00"))
            published=datetime.fromisoformat(r["published_at"].replace("Z","+00:00"))
            lag=(seen-published).total_seconds()/60
            if lag>=0:g["lags"].append(lag)
        except (KeyError,ValueError,TypeError):pass
    result={}
    for k,g in groups.items():
        values=sorted(g["lags"])
        result[k]={"captured_unique_urls":g["captured"],"date_only":g["dated_only"],"timed_samples":len(values),
                   "median_detection_min":round(statistics.median(values),1) if values else None,
                   "p90_detection_min":round(values[max(0,int(len(values)*.9+.999)-1)],1) if values else None}
    return result
