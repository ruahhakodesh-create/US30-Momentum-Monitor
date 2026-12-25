"""One real data/AI cycle per hour; the daily job only refreshes free data."""
import argparse, os, sys
from .common import DB,stamp,now
from . import hourly_monitor as h, analysis_window
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--mode",choices=["daily","market","all","check","weights"],required=True)
    a=parser.parse_args()
    if a.mode != "check" and analysis_window.holiday_at(now()):
        print("MARKET_HOLIDAY_SKIP",flush=True);return
    db=DB()
    runid=os.getenv("GITHUB_RUN_ID","local-"+stamp())+"-"+os.getenv("GITHUB_RUN_ATTEMPT","1")+"-"+a.mode
    at=stamp();summary={};status="OK"
    try:
        # Delayed/retried scheduled runs may overlap a claimed hour. Duplicates
        # and outside-window market runs exit before collectors or paid APIs.
        if a.mode=="market" and not h.claim(db):print("HOURLY_SKIP",flush=True);return
        if a.mode=="weights":
            from . import morning_weights
            if not morning_weights.due(now()):return
            summary["morning_weights"]=morning_weights.refresh(db)
            status="OK" if summary["morning_weights"].get("status") in ("OK","ALREADY_REFRESHED","ALREADY_ATTEMPTED") else "PARTIAL"
        elif a.mode in ("daily","all"):
            from .daily import run_daily
            day=now().astimezone(analysis_window.WARSAW).date().isoformat()
            if analysis_window.is_trading_day(now().astimezone(analysis_window.WARSAW).date()) and (h.m.control(db,"hourly_daily") or {}).get("day")!=day:
                summary["daily"]=run_daily(db);db.rpc("monitor_retention")
                h.m.set_control(db,"hourly_daily",{"day":day,"at":stamp()})
            if a.mode=="daily":
                if not summary:return
            elif not h.claim(db):
                if not summary:return
            else:
                astat,asummary=h.run(db,runid,a.mode)
                summary["api_monitor"]={"status":astat,"analysis":asummary.get("analysis"),"error":asummary.get("error")}
                status="FAILED" if astat=="ERROR" else "PARTIAL" if astat!="OK" else "OK"
        elif a.mode=="market":
            astat,asummary=h.run(db,runid,a.mode)
            summary["api_monitor"]={"status":astat,"analysis":asummary.get("analysis"),"error":asummary.get("error")}
            status="FAILED" if astat=="ERROR" else "PARTIAL" if astat!="OK" else "OK"
        else:
            from .api_monitor import api_check
            summary["api_check"]=api_check()
    except Exception as e:
        status="FAILED";summary["error"]=type(e).__name__
    db.upsert("collector_runs",[{"id":runid,"captured_at":at,"mode":a.mode,"status":status,"summary":summary}])
    print("Collector:",status,"mode:",a.mode,"summary:",summary,flush=True)
    if status=="FAILED":sys.exit(1)
if __name__=="__main__":main()
