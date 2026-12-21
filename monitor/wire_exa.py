"""Bounded public RSS reader and optional Exa research. No article scraping.

Business Wire is a metadata-only shadow comparison pending reuse rights.
GlobeNewswire official RSS supplies discovery candidates, not verified facts.
Exa is a selective cached-index search, never an always-on news stream.
"""
import os,re,hashlib,concurrent.futures
from datetime import timedelta,timezone
from urllib.parse import urlsplit,urlunsplit
import requests,feedparser
from .common import now,stamp
from . import sources

FEEDS={
 "wire_bw_earnings":("https://feed.businesswire.com/rss/home/?rss=G1QFDERJXkJeEF9YXA==","businesswire.com",False),
 "wire_bw_filings":("https://feed.businesswire.com/rss/home/?rss=G1QFDERJXkJeGVtWWA==","businesswire.com",False),
 "wire_gn_earnings":("https://www.globenewswire.com/RssFeed/subjectcode/13-Earnings%20Releases%20And%20Operating%20Results/feedTitle/GlobeNewswire%20-%20Earnings%20Releases%20And%20Operating%20Results","globenewswire.com",True),
 "wire_gn_press":("https://www.globenewswire.com/RssFeed/subjectcode/72-Press%20Releases/feedTitle/GlobeNewswire%20-%20Press%20Releases","globenewswire.com",True),
}
ALIASES={
"AAPL":("apple inc","apple announces","apple reports"),"AMGN":("amgen",),"AMZN":("amazon.com","amazon web services","amazon announces","amazon reports"),"AXP":("american express",),"BA":("boeing",),"CAT":("caterpillar",),"CRM":("salesforce",),"CSCO":("cisco systems","cisco announces","cisco reports"),"CVX":("chevron",),"DIS":("walt disney","disney announces","disney reports"),"GOOGL":("alphabet inc","google announces","google reports"),"GS":("goldman sachs",),"HD":("home depot",),"HON":("honeywell",),"IBM":("ibm",),"JNJ":("johnson & johnson","johnson and johnson"),"JPM":("jpmorgan","jp morgan","jpmorgan chase"),"KO":("coca-cola","coca cola"),"MCD":("mcdonald's","mcdonald’s"),"MMM":("3m company","3m announces","3m reports"),"MRK":("merck",),"MSFT":("microsoft",),"NKE":("nike inc","nike announces","nike reports"),"NVDA":("nvidia",),"PG":("procter & gamble","procter and gamble","p&g"),"SHW":("sherwin-williams","sherwin williams"),"TRV":("travelers companies","travelers announces","travelers reports","travelers schedules"),"UNH":("unitedhealth","unitedhealth group"),"V":("visa inc","visa announces","visa reports"),"WMT":("walmart",)
}
EXA_KEY="exa_research_usage"
MAX_DAILY=50
MAX_MONTHLY=1500
EXA_URL="https://api.exa.ai/search"
def valid_host(url,domain):
    try:
        p=urlsplit(url)
        return p.scheme=="https" and not p.username and not p.password and p.port in (None,443) and (p.hostname==domain or (p.hostname or "").endswith("."+domain))
    except (TypeError,ValueError):return False
def canonical(url):
    p=urlsplit(url)
    return urlunsplit((p.scheme,p.netloc,p.path,"",""))
def match_tickers(title,roster):
    # Avoid ambiguous bare ticker strings such as V, BA, CAT, KO.
    t=title.casefold()
    out=[]
    for ticker in roster:
        aliases=ALIASES.get(ticker,())
        if re.search(r"\b(?:NYSE|NASDAQ|Nasdaq)\s*:\s*"+re.escape(ticker)+r"\b",title,re.I) or any(re.search(r"(?<!\w)"+re.escape(a)+r"(?!\w)",t) for a in aliases):
            out.append(ticker)
    return sorted(set(out))
def parse_wire(raw,domain,roster,at):
    parsed=feedparser.parse(raw)
    if not parsed.version or (parsed.bozo and not parsed.entries):
        return [],{"status":"INVALID_FEED","received":len(parsed.entries)}
    rows=[];seen=set();dated=0;recent=0
    for entry in parsed.entries[:100]:
        title=str(entry.get("title","")).strip()
        url=str(entry.get("link",""))
        pub=sources.publication(entry.get("published") or entry.get("updated"))
        if not title or not valid_host(url,domain) or not pub:continue
        value,precision,index=pub
        if index>at+timedelta(minutes=2):continue
        dated+=1
        if index<at-timedelta(days=3):continue
        recent+=1
        matches=match_tickers(title,roster)
        if not matches:continue
        url=canonical(url)
        if url in seen:continue
        seen.add(url)
        rows.append({"id":hashlib.sha256(url.encode()).hexdigest(),"first_seen":at.isoformat(),"published_at":index.isoformat(),"payload":{"title":title[:300],"url":url,"publisher":domain,"theme":"company_"+matches[0] if len(matches)==1 else "sector","source_type":"DISCOVERY_VERIFY_ORIGINAL","publication_time":value,"publication_precision":precision,"snippet":"","matched_tickers":matches}})
    return rows,{"status":"OK" if recent else "NO_RECENT_ITEMS" if dated else "NO_DATED_ITEMS" if parsed.entries else "EMPTY_FEED","received":len(parsed.entries),"dated":dated,"recent":recent}
def poll_one(name,config,roster,at):
    url,domain,enabled=config
    try:
        # Only the published RSS endpoint; never crawl linked article pages.
        with requests.get(url,timeout=(5,12),headers={"User-Agent":"US30 private RSS reader","Accept":"application/rss+xml, application/xml, text/xml"},allow_redirects=False,stream=True) as resp:
            if resp.status_code!=200:return [],{"status":"HTTP_"+str(resp.status_code),"mode":"DISCOVERY" if enabled else "SHADOW"}
            raw=bytearray()
            for chunk in resp.iter_content(65536):
                raw.extend(chunk)
                if len(raw)>2_000_000:return [],{"status":"RESPONSE_TOO_LARGE","mode":"SHADOW" if not enabled else "DISCOVERY"}
        rows,meta=parse_wire(bytes(raw),domain,roster,at)
        for r in rows:r["payload"]["feed"]=name
        meta=sources.metrics(rows,meta,at)
        meta.update(mode="DISCOVERY" if enabled else "SHADOW",matched_tickers=sorted({t for r in rows for t in r["payload"]["matched_tickers"]}),matched_rows=len(rows))
        return rows,meta
    except Exception as e:return [],{"status":type(e).__name__,"mode":"DISCOVERY" if enabled else "SHADOW"}
def collect_wires(db,roster):
    at=now();prior=sources.state(db,"wire_pilot")
    if len(set(roster))!=30:return {name:{"status":"ROSTER_INCOMPLETE"} for name in FEEDS}
    # Keep comparisons of match counts/age only. Do not retain wire body text.
    health={};active=[]
    seen={};cutoff=(at-timedelta(days=3)).isoformat()
    due={};previous_health=prior.get("health") or {}
    for name,c in FEEDS.items():
        p=previous_health.get(name,{})
        last=sources.publication(p.get("last_poll_at"))
        status=p.get("status")
        # Respect access denials and rate limiting; no evasion or proxy.
        delay=timedelta(hours=24) if status in ("HTTP_403","HTTP_401","HTTP_429") else timedelta(hours=1) if status in ("EMPTY_FEED","INVALID_FEED","NO_DATED_ITEMS") or not c[2] else timedelta(minutes=14)
        if last and timedelta(0)<=at-last[2]<delay:
            health[name]={**p,"cached":True}
            seen[name]={k:v for k,v in (prior.get("seen") or {}).get(name,{}).items() if v>=cutoff}
        else:due[name]=c
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        jobs={n:pool.submit(poll_one,n,c,roster,at) for n,c in due.items()}
        for name,f in jobs.items():
            rows,meta=f.result()
            meta["last_poll_at"]=at.isoformat()
            meta["cached"]=False
            health[name]=meta
            previous={k:v for k,v in (prior.get("seen") or {}).get(name,{}).items() if v>=cutoff}
            # Store only hashes/timestamps for shadow feeds, never article contents.
            new=[r for r in rows if r["id"] not in previous]
            try:
                existing=db.get("market_events",{"id":"in.("+",".join(r["id"] for r in new)+")","select":"id,first_seen","limit":"100"}) if new else []
                by={r["id"]:r for r in existing}
                meta["already_in_market_events"]=sum(r["id"] in by for r in new)
                meta["not_in_existing_urls"]=sum(r["id"] not in by for r in new)
                meta["comparison_status"]="OK"
            except Exception:meta["comparison_status"]="UNAVAILABLE"
            meta["new_sample_urls"]=len(new)
            meta["comparison_note"]="Exact URL sample only; not proof of unique events or feed speed."
            for r in new:previous[r["id"]]=at.isoformat()
            seen[name]=dict(sorted(previous.items(),key=lambda x:x[1],reverse=True)[:300])
            if FEEDS[name][2]:active.extend(rows)
    # Exact URL deduplication and normal review pipeline handle the remainder.
    sources.upsert_events(db,active)
    totals={}
    for name,m in health.items():
        p=(prior.get("totals") or {}).get(name,{})
        totals[name]={"polls":int(p.get("polls",0))+int(not m.get("cached")),"successful_polls":int(p.get("successful_polls",0))+int(not m.get("cached") and m.get("status") in ("OK","NO_RECENT_ITEMS")),
                      "matched_tickers":sorted(set(p.get("matched_tickers",[]))|set(m.get("matched_tickers",[])))}
    sources.put(db,"wire_pilot",{"at":at.isoformat(),"health":health,"totals":totals,"seen":seen})
    return health

def exa_usage(db):
    value=sources.state(db,EXA_KEY)
    return value if isinstance(value,dict) else {}
def get_exa_status(db):
    at=now().astimezone(timezone.utc);u=exa_usage(db)
    calls=[r for r in u.get("calls",[]) if str(r.get("at",""))[:7]==at.strftime("%Y-%m")]
    return {"status":u.get("status","READY") if os.getenv("EXA_API_KEY","").strip() else "MISSING_KEY",
            "key_configured":bool(os.getenv("EXA_API_KEY","").strip()),"day_calls":sum(str(r.get("at",""))[:10]==at.date().isoformat() for r in calls),"month_calls":len(calls),
            "estimated_month_max_usd":round(len(calls)*.004,4),"last":u.get("last")}
def exa_search(db,row,at=None):
    """One bounded search per unique event per day. Existing collector lock
    serializes writes; reserve attempt before network I/O. No extra endpoints,
    summaries, live-crawl or paid upgrades. Never log the credential or text."""
    at=(at or now()).astimezone(timezone.utc)
    key=os.getenv("EXA_API_KEY","").strip()
    if not key:return []
    u=exa_usage(db);calls=[r for r in u.get("calls",[]) if str(r.get("at",""))[:7]==at.strftime("%Y-%m")]
    event=row["event_key"];today=at.date().isoformat()
    title=str(row.get("payload",{}).get("title") or "")[:300]
    if not title:return []
    if len(calls)>=MAX_MONTHLY or sum(str(r.get("at",""))[:10]==today for r in calls)>=MAX_DAILY:return []
    if any(r.get("event")==event and str(r.get("at",""))[:10]==today for r in calls):return []
    if u.get("cooldown_until","")>at.isoformat():return []
    # This project has no paid Exa allowance. A dedicated free-tier key is
    # required; local 1500/month cap is within the published $10 allowance.
    # An external account's billing/other usage is not visible here.
    call={"at":at.isoformat(),"event":event,"status":"ATTEMPTED"};calls.append(call)
    sources.put(db,EXA_KEY,{"calls":calls,"status":"ATTEMPTED","last":at.isoformat()})
    body={"query":title+" original dated source and confirmed new facts, not old republications",
          "objective":"Find original issuer, regulatory/government documents or reliable independent reporting on this exact event. Distinguish publication date from event date. Return actual relevant passages and original URLs.",
          "type":"lite","numResults":5,"startPublishedDate":(at-timedelta(days=4)).isoformat(),
          "endPublishedDate":at.isoformat(),"contents":{"highlights":True},
          "excludeDomains":["businesswire.com","globenewswire.com","prnewswire.com"]}
    docs=[];status="OK";cooldown=None;reported=None
    try:
        r=requests.post(EXA_URL,headers={"x-api-key":key,"Content-Type":"application/json"},json=body,timeout=(5,15),allow_redirects=False)
        if r.status_code!=200:
            status="HTTP_"+str(r.status_code)
            cooldown=(at+timedelta(hours=24 if r.status_code in (400,401,402,403,429) else 1)).isoformat()
        else:
            data=r.json()
            reported=sources.num((data.get("costDollars") or {}).get("total"))
            seen=set()
            for x in (data.get("results") or [])[:5]:
                if not isinstance(x,dict):continue
                url=x.get("url")
                if not sources.https_url(url) or url in seen:continue
                if any(valid_host(url,d) for d in ("businesswire.com","globenewswire.com","prnewswire.com")):continue
                pub=sources.publication(x.get("publishedDate"))
                if not pub or pub[2]<at-timedelta(days=4) or pub[2]>at:continue
                hi=x.get("highlights") or []
                if not isinstance(hi,list):continue
                excerpt=" ".join(v for v in hi if isinstance(v,str))[:1800]
                if len(excerpt)<100:continue
                seen.add(url);docs.append({"url":url,"title":str(x.get("title") or "")[:260],"provider_publication":pub[0],"provider_precision":pub[1],"excerpt":excerpt})
            if not docs:status="NO_USABLE_RESULTS"
            if reported is not None and reported>.004001:
                status="UNEXPECTED_PRICE";cooldown=(at+timedelta(days=31)).isoformat();docs=[]
    except Exception as e:
        status=type(e).__name__;cooldown=(at+timedelta(hours=1)).isoformat()
    call.update(status=status,returned=len(docs),reported_cost_usd=reported)
    u={"calls":calls,"status":status,"last":stamp()}
    if cooldown:u["cooldown_until"]=cooldown
    sources.put(db,EXA_KEY,u)
    return docs
