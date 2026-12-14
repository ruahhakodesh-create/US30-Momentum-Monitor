import argparse, os, sys
from .common import DB,stamp,now
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--mode",choices=["daily","market","all","check"],required=True)
    a=parser.parse_args();db=DB()
    runid=os.getenv("GITHUB_RUN_ID","local-"+stamp())+"-"+os.getenv("GITHUB_RUN_ATTEMPT","1")+"-"+a.mode
    at=stamp();summary={};status="OK"
    try:
        size=db.rpc("monitor_storage_bytes");summary["db_bytes_before"]=size
        if not isinstance(size,int):raise RuntimeError("Unexpected storage size response")
        if size>=400_000_000:
            db.rpc("monitor_retention");size=db.rpc("monitor_storage_bytes")
            if size>=400_000_000:raise RuntimeError("Database storage guard reached")
        if a.mode in ("daily","all"):
            from .daily import run_daily
            summary["daily"]=run_daily(db);db.rpc("monitor_retention")
            d=summary["daily"]
            if not d["weights_complete"] or any(n<30 for n in d["coverage"].values()) or d["roster_status"]=="FALLBACK_UNVERIFIED":status="PARTIAL"
        if a.mode in ("market","all"):
            from .market import run_market,HEALTHY_SOURCE_STATES
            summary["market"]=run_market(db)
            m=summary["market"]
            if m["fresh"]<1 or (m.get("ym") or {}).get("status")!="OK" or any(s["status"] not in HEALTHY_SOURCE_STATES for s in m["event_sources"].values()):status="PARTIAL"
        summary["db_bytes_after"]=db.rpc("monitor_storage_bytes")
    except Exception as e:
        status="FAILED";summary["error"]=type(e).__name__
        # Do not log exceptions that might contain credentials or request URLs.
    db.upsert("collector_runs",[{"id":runid,"captured_at":at,"mode":a.mode,"status":status,"summary":summary}])
    print("Collector:",status,"mode:",a.mode,"summary:",summary,flush=True)
    if status=="FAILED":sys.exit(1)
if __name__=="__main__":main()
