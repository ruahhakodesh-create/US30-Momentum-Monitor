"""Morning refresh of price weights only; no LLM, FMP or fundamental writes."""
from datetime import datetime,timedelta
import math
import yfinance as yf
from .common import NY,now
from .analysis_window import WARSAW, is_trading_day
from . import sources

KEY="morning_index_weights"
ATTEMPT="morning_index_weights_attempt"
INDEX="^DJI"

def valid_weights(snapshot,roster):
    if not isinstance(snapshot,dict):return False
    weights=snapshot.get("weights",{})
    if not isinstance(weights,dict) or len(roster)!=30 or set(weights)!=set(roster):return False
    try:
        date=datetime.fromisoformat(snapshot["price_date"]).date()
        if date.weekday()>=5:return False
        return all(type(v) in (float,int) and math.isfinite(v) and v>0 for v in weights.values()) and abs(sum(weights.values())-1)<.000001
    except (ValueError,TypeError,KeyError):return False

def close_weights(frame,roster,at):
    """Use the latest completed session from the stock or index data; never combine dates."""
    if len(roster)!=30 or len(set(roster))!=30:raise ValueError("Invalid roster")
    close=frame["Close"]
    # ^DJI is the calendar anchor, not a thirty-first weight.
    previous=close.loc[[x.date()<at.astimezone(NY).date() for x in close.index]]
    reference=previous.reindex(columns=roster+[INDEX]).dropna(how="all")
    if reference.empty:raise ValueError("No completed session")
    t=reference.index[-1]
    if t.date().weekday()>=5 or (at.astimezone(NY).date()-t.date()).days>7:raise ValueError("Stale index calendar")
    row=previous.loc[t]
    prices={ticker:float(row[ticker]) for ticker in roster}
    if not all(math.isfinite(x) and x>0 for x in prices.values()):raise ValueError("Incomplete same-session closing prices")
    total=sum(prices.values())
    return {"price_date":t.date().isoformat(),"prices":prices,"weights":{t:p/total for t,p in prices.items()},
            "source":"Yahoo Finance unadjusted daily closes, common completed stock session","captured_at":at.isoformat()}

def fetch(roster,at):
    # One bulk request, with bounded parallelism. No search or inference.
    frame=yf.download(roster+[INDEX],period="10d",interval="1d",auto_adjust=False,prepost=False,
                      group_by="column",threads=6,progress=False,timeout=15)
    return close_weights(frame,roster,at)

def expected_date(at):
    # Retry hint only; a holiday can legitimately have an older close.
    day=at.astimezone(NY).date()-timedelta(days=1)
    while not is_trading_day(day):day-=timedelta(days=1)
    return day.isoformat()

def due(at):
    local=at.astimezone(WARSAW)
    return is_trading_day(local.date()) and (8*60+30)<=local.hour*60+local.minute<13*60+15

def refresh(db,at=None):
    at=at or now()
    if not due(at):return {"status":"NOT_DUE"}
    local=at.astimezone(WARSAW);session=local.date().isoformat()
    slot=local.replace(minute=local.minute//15*15 if local.hour<9 else 0,second=0,microsecond=0).isoformat()
    current=sources.state(db,KEY)
    attempt=sources.state(db,ATTEMPT)
    if current.get("session")==session and current.get("price_date","")>=expected_date(at):return {"status":"ALREADY_REFRESHED","price_date":current["price_date"]}
    if attempt.get("slot")==slot:return {"status":"ALREADY_ATTEMPTED"}
    # Persist attempt separately: a source failure never overwrites good weights.
    sources.put(db,ATTEMPT,{"slot":slot,"status":"ATTEMPTED","at":at.isoformat()})
    try:
        ctx=next(iter(db.get("daily_context",{"select":"day,payload","order":"day.desc","limit":"1"})),{})
        roster=sorted(ctx.get("payload",{}).get("roster",[]))
        if len(set(roster))!=30 or len(roster)!=30:raise ValueError("Incomplete saved roster")
        value=fetch(roster,at)
        if not valid_weights(value,roster):raise ValueError("Invalid complete snapshot")
        if valid_weights(current,roster) and value["price_date"]<current["price_date"]:raise ValueError("Regressed close date")
        sources.put(db,KEY,{**value,"session":session})
        result="OK" if value["price_date"]>=expected_date(at) else "OLDER_CLOSE_RETRY"
        sources.put(db,ATTEMPT,{"slot":slot,"status":result,"at":at.isoformat(),"price_date":value["price_date"]})
        return {"status":result,"price_date":value["price_date"],"count":len(roster)}
    except Exception as exc:
        sources.put(db,ATTEMPT,{"slot":slot,"status":"FAILED","error":type(exc).__name__,"at":at.isoformat()})
        return {"status":"FAILED","error":type(exc).__name__}

def overlay(rows,roster,snapshot,daily_complete):
    """Prefer a complete morning snapshot no older than the daily close."""
    if not valid_weights(snapshot,roster):return False
    daily_dates=[str(x.get("weight_at") or "")[:10] for x in rows]
    if daily_complete and all(daily_dates) and snapshot["price_date"]<=max(daily_dates):return False
    for row in rows:
        row["weight"]=snapshot["weights"][row["ticker"]]
        row["weight_at"]=snapshot["price_date"]
    return True
