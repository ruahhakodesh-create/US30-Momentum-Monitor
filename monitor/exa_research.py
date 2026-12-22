"""Optional bounded Exa research with per-event and spending safeguards."""
import os
from datetime import timedelta,timezone
from urllib.parse import urlsplit
import requests
from .common import now,stamp
from . import sources, analysis_window

EXA_KEY="exa_research_usage"
MAX_DAILY=12
MAX_MONTHLY=300
EXA_URL="https://api.exa.ai/search"
def valid_host(url,domain):
    try:
        p=urlsplit(url)
        return p.scheme=="https" and not p.username and not p.password and p.port in (None,443) and (p.hostname==domain or (p.hostname or "").endswith("."+domain))
    except (TypeError,ValueError):return False
def exa_usage(db):
    value=sources.state(db,EXA_KEY)
    return value if isinstance(value,dict) else {}
def get_exa_status(db):
    at=now().astimezone(timezone.utc);u=exa_usage(db)
    calls=[r for r in u.get("calls",[]) if str(r.get("at",""))[:7]==at.strftime("%Y-%m")]
    return {"status":u.get("status","READY") if os.getenv("EXA_API_KEY","").strip() else "MISSING_KEY",
            "key_configured":bool(os.getenv("EXA_API_KEY","").strip()),"day_calls":sum(str(r.get("at",""))[:10]==at.date().isoformat() for r in calls),"month_calls":len(calls),
            "estimated_month_max_usd":round(len(calls)*.004,4),"last":u.get("last")}
def released_daily(at):
    if not analysis_window.is_open(at):return 0
    return min(MAX_DAILY,3*(1+(at.astimezone(analysis_window.WARSAW).hour-9)//3))

def exa_search(db,row,at=None,outcome=None,reuse_documents=False):
    """One bounded search per unique event per day. Existing collector lock
    serializes writes; reserve attempt before network I/O. No extra endpoints,
    summaries, live-crawl or paid upgrades. Never log the credential or text."""
    at=(at or now()).astimezone(timezone.utc)
    if outcome is not None:outcome.update(attempted=False,status='NOT_ATTEMPTED')
    if not analysis_window.is_open(at):return []
    key=os.getenv("EXA_API_KEY","").strip()
    if not key:return []
    u=exa_usage(db);calls=[r for r in u.get("calls",[]) if str(r.get("at",""))[:7]==at.strftime("%Y-%m")]
    event=row["event_key"];today=at.date().isoformat()
    title=str(row.get("payload",{}).get("title") or "")[:300]
    if not title:return []
    group=row.get("payload",{}).get("group_key") or event
    previous=next((r for r in reversed(calls) if (r.get("event")==event or r.get("group")==group) and str(r.get("at",""))[:10]==today),None)
    if previous:
        if reuse_documents and previous.get("status") in ("OK","NO_USABLE_RESULTS"):
            docs=previous.get("documents",[])
            if previous["status"]=="NO_USABLE_RESULTS" or docs:
                if outcome is not None:outcome.update(attempted=True,status=previous["status"],cached=True)
                return docs
        return []
    if len(calls)>=MAX_MONTHLY or sum(str(r.get("at",""))[:10]==today for r in calls)>=released_daily(at):return []
    if u.get("cooldown_until","")>at.isoformat():return []
    # This project has no paid Exa allowance. A dedicated free-tier key is
    # required; local 300/month cap limits estimated search charges to $1.20.
    # An external account's billing/other usage is not visible here.
    call={"at":at.isoformat(),"event":event,"group":group,"status":"ATTEMPTED"};calls.append(call)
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
    # Bounded source cache permits verification after a failed/deferred
    # inference without buying a second search. The ledger remains intact.
    if status=="OK" and docs:call["documents"]=docs
    cached=[r for r in calls if r.get("documents")]
    for r in cached[:-12]:r.pop("documents",None)
    u={"calls":calls,"status":status,"last":stamp()}
    if cooldown:u["cooldown_until"]=cooldown
    sources.put(db,EXA_KEY,u)
    if outcome is not None:outcome.update(attempted=True,status=status)
    return docs
