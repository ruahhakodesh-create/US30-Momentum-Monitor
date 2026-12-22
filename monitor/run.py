import argparse, os, sys
from .common import DB,stamp,now
from . import analysis_window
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
            # Reuse the already scheduled 08:30 market cycle, never add a cron.
            from . import morning_weights
            if morning_weights.due(now()):
                summary["morning_weights"]=morning_weights.refresh(db)
                if summary["morning_weights"]["status"]=="FAILED":status="PARTIAL"
            # Existing external cron dispatches the preceding 15-minute cycle.
            # Capture before broad collection, inside the existing collector lock.
            from . import macro_watch
            try:
                watched=macro_watch.watch(db)
                summary["macro_watch"]={k:watched.get(k) for k in ("status","target","events","completed_at","sources")}
                if watched.get("events") and analysis_window.is_open(now()):
                    from .api_monitor import run_monitor
                    fstat,freport=run_monitor(db,"fast",collect=False)
                    summary["fast_macro_analysis"]={"status":fstat,"analysis":freport.get("analysis"),"error":freport.get("error")}
                    if fstat!="OK" and freport.get("analysis")!=analysis_window.PAUSE_REASON:status="PARTIAL"
            except Exception as e:
                summary["macro_watch"]={"status":"ERROR","error":type(e).__name__}
                status="PARTIAL"
            from .api_monitor import collect_market
            from .market import HEALTHY_SOURCE_STATES
            summary["market"]=collect_market(db)
            m=summary["market"]
            if m["quote_status"]!="OK" or any(s not in HEALTHY_SOURCE_STATES for s in m["event_sources"].values()):status="PARTIAL"
        if a.mode=="check":
            from .api_monitor import api_check
            summary["api_check"]=api_check()
        if a.mode in ("daily","market","all"):
            from .api_monitor import run_monitor
            astat,asummary=run_monitor(db,a.mode)
            summary["api_monitor"]={"status":astat,"analysis":asummary.get("analysis"),"error":asummary.get("error")}
            if astat=="ERROR":status="FAILED"
            elif astat!="OK" and asummary.get("analysis")!=analysis_window.PAUSE_REASON:status="PARTIAL"
        summary["db_bytes_after"]=db.rpc("monitor_storage_bytes")
    except Exception as e:
        status="FAILED";summary["error"]=type(e).__name__
        # Do not log exceptions that might contain credentials or request URLs.
    db.upsert("collector_runs",[{"id":runid,"captured_at":at,"mode":a.mode,"status":status,"summary":summary}])
    print("Collector:",status,"mode:",a.mode,"summary:",summary,flush=True)
    if status=="FAILED":sys.exit(1)
if __name__=="__main__":main()
