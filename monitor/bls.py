"""Official BLS API observations: no fabricated release timestamps or surprises."""
import hashlib, json, os
from datetime import datetime, timedelta
from .common import now, stamp, num, NY, clean
from . import sources
import requests

URL="https://api.bls.gov/publicAPI/v2/timeseries/data/"
# SA for month-to-month, NSA for year-over-year CPI/PPI.
SERIES={
"CUSR0000SA0":("CPI headline SA","CPI","index"),
"CUUR0000SA0":("CPI headline NSA","CPI","index"),
"CUSR0000SA0L1E":("CPI core SA","CPI","index"),
"CUUR0000SA0L1E":("CPI core NSA","CPI","index"),
"CES0000000001":("Nonfarm payroll employment SA","JOBS","thousands"),
"LNS14000000":("Unemployment rate SA","JOBS","percent"),
"CES0500000003":("Average hourly earnings, private SA","JOBS","USD/hour"),
"WPSFD4":("PPI final demand SA","PPI","index"),
"WPUFD4":("PPI final demand NSA","PPI","index"),
}
RELEASES={"CPI":"https://www.bls.gov/news.release/cpi.htm","JOBS":"https://www.bls.gov/news.release/empsit.htm","PPI":"https://www.bls.gov/news.release/ppi.htm"}
KEY="bls_api_observations"

def fetch(at):
    key=os.getenv("BLS_API_KEY","").strip()
    if not key:return {},{"status":"MISSING_KEY"}
    try:
        # One registered query per run, normally <=96 per 24h.
        year=at.astimezone(NY).year
        res=requests.post(URL,json={"seriesid":list(SERIES),"startyear":str(year-2),"endyear":str(year),"registrationkey":key},timeout=20,allow_redirects=False)
        if res.status_code!=200:return {},{"status":"HTTP_"+str(res.status_code)}
        data=res.json()
        if data.get("status")!="REQUEST_SUCCEEDED":return {},{"status":"API_REQUEST_FAILED"}
        found={}
        for s in data.get("Results",{}).get("series",[]):
            sid=s.get("seriesID")
            if sid not in SERIES:continue
            rows={}
            for r in s.get("data",[]):
                y,p=str(r.get("year","")),str(r.get("period",""))
                if not y.isdigit() or len(y)!=4 or p not in {"M%02d"%i for i in range(1,13)}:continue
                k=y+"-"+p[1:];v=num(r.get("value"))
                if v is not None and k<=at.astimezone(NY).strftime("%Y-%m"):rows[k]=v
            if rows:found[sid]=dict(sorted(rows.items())[-15:])
        meta={"status":"OK" if len(found)==len(SERIES) else "PARTIAL" if found else "NO_USABLE_DATA","series_count":len(found),"expected":len(SERIES),"missing":sorted(set(SERIES)-set(found))}
        return found,meta
    except Exception as e:return {},{"status":type(e).__name__}

def previous_month(period,n=1):
    y,m=map(int,period.split("-"));q=y*12+m-1-n
    return "%04d-%02d"%(q//12,q%12+1)

def summarize(series):
    result={}
    for sid,rows in series.items():
        if sid not in SERIES or not rows:continue
        period=max(rows);val=rows[period]
        last=rows.get(previous_month(period));year=rows.get(previous_month(period,12))
        title,group,unit=SERIES[sid]
        d={"label":title,"period":period,"value":val,"unit":unit,"source":"https://data.bls.gov/timeseries/"+sid}
        if sid in ("CES0000000001","LNS14000000"):
            if last is not None:d["month_change"]=round(val-last,4)
        elif sid in ("CUUR0000SA0","CUUR0000SA0L1E","WPUFD4"):
            if year:d["yoy_pct_calculated"]=round((val/year-1)*100,4)
        else:
            if last:d["mom_pct_calculated"]=round((val/last-1)*100,4)
            if sid=="CES0500000003" and year:d["yoy_pct_calculated"]=round((val/year-1)*100,4)
        result[sid]=d
    return result

def changes(old,new):
    """Compare the same series and reference period only.
    Old observations are never presented as newly released on bootstrap.
    """
    groups={}
    for sid,rows in new.items():
        prev=old.get(sid) or {}
        if not prev or not rows or sid not in SERIES:continue
        last=max(prev);latest=max(rows)
        if latest<last:continue
        for period,val in sorted(rows.items()):
            # New months, or revisions to the most recent three comparable
            # months. Seasonal/history revisions remain in context, not alerts.
            if period>last:kind="NEW_REFERENCE_PERIOD";before=None
            elif period>=previous_month(latest,2) and period in prev and val!=prev[period]:kind="REVISION";before=prev[period]
            else:continue
            title,group,unit=SERIES[sid]
            groups.setdefault(group,[]).append({"series_id":sid,"label":title,"period":period,"kind":kind,
                  "previous_snapshot_value":before,"observed_value":val,"unit":unit})
    return groups

def build_events(old,new,old_times,at):
    rows=[]
    for group,deltas in changes(old,new).items():
        ids=sorted({d["series_id"] for d in deltas})
        detail={sid:summarize({sid:new[sid]})[sid] for sid in new if SERIES[sid][1]==group}
        # Hash exact transition; same release retried after failure is idempotent.
        key=hashlib.sha256(json.dumps({"group":group,"deltas":deltas},sort_keys=True).encode()).hexdigest()
        title="BLS API "+group+" — nowe obserwacje / rewizje "+", ".join(sorted({d["period"] for d in deltas}))
        evidence={"changes":deltas,"latest_series":detail,"observed_at":at.isoformat(),
                  "last_success_by_changed_series":{sid:old_times.get(sid) for sid in ids},
                  "publication_time":None,"release_time_precision":"UNKNOWN","release_url":RELEASES[group],
                  "note":"API observations confirmed; exact publication time NOT supplied. Observation time is not release time. Compare consensus only for matched reference period/unit and proven pre-release timing."}
        rows.append({"id":key,"first_seen":at.isoformat(),"published_at":at.isoformat(),
             "payload":{"title":title,"url":RELEASES[group],"publisher":"Bureau of Labor Statistics","theme":"macro_bls_"+group.lower(),
             "snippet":json.dumps(deltas,ensure_ascii=False,separators=(",",":"))[:350],"source_type":"OFFICIAL","feed":"bls_api",
             "publication_precision":"API_OBSERVED_AT","bls_observation":evidence}})
    return rows

def collect(db,at=None):
    at=at or now()
    prior=sources.state(db,KEY)
    old=prior.get("series") or {};old_times=prior.get("series_observed_at") or {}
    # Cache only successful/failed attempts within the existing cron interval.
    try:
        age=(at-datetime.fromisoformat(prior["attempted_at"])).total_seconds()
        if 0<=age<600 and not (prior.get("status")=="MISSING_KEY" and os.getenv("BLS_API_KEY","").strip()):
            return {**prior,"cached":True}
    except (KeyError,ValueError,TypeError):pass
    new,meta=fetch(at)
    # Prevent a shorter/regressed provider response from replacing a newer baseline.
    stale=[sid for sid,rows in new.items() if old.get(sid) and max(rows)<max(old[sid])]
    for sid in stale:new.pop(sid)
    if stale:meta.update(status="PARTIAL",regressed_series=stale)
    events=build_events(old,new,old_times,at)
    # Persist events BEFORE advancing baseline. Do not lose changes on a retry.
    sources.upsert_events(db,events)
    state={**meta,"attempted_at":at.isoformat(),"series":{**old,**new},
           "series_observed_at":{**old_times,**{sid:at.isoformat() for sid in new}},
           "events_added":len(events),"bootstrap_series":sorted(set(new)-set(old))}
    sources.put(db,KEY,state)
    return state

def context(state):
    latest=summarize(state.get("series") or {})
    for sid,row in latest.items():row["observed_at"]=(state.get("series_observed_at") or {}).get(sid)
    return {"status":state.get("status"),"attempted_at":state.get("attempted_at"),"series":latest,
            "note":"Observed official BLS series, not publication timestamps. Baseline is background; only stored transitions enter the event queue. Calculated percentages are explicitly labelled, with SA m/m and NSA y/y for CPI/PPI."}

def direct_evidence(row):
    p=row.get("payload") or {};e=p.get("bls_observation")
    if p.get("feed")!="bls_api" or p.get("source_type")!="OFFICIAL" or not isinstance(e,dict):return []
    if not e.get("changes") or e.get("release_url") not in RELEASES.values() or not e.get("observed_at"):return []
    try:
        t=datetime.fromisoformat(e["observed_at"])
        if t.tzinfo is None or t>now()+timedelta(minutes=2):return []
    except (ValueError,TypeError):return []
    return [{"url":e["release_url"],"observed_at":e["observed_at"],"publication_precision":"API_OBSERVED_AT",
             "origin":"DIRECT_BLS_API","data":e}]
