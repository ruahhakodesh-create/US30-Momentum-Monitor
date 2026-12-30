"""Ordinal information impact and conservative event-time YM reaction check.

No price forecast, technical indicators, causal inference or price-driven reversal.
Thresholds are explicit initial heuristics, not fitted/calibrated probabilities.
"""
import math
from datetime import datetime,timedelta,timezone
from .common import now,stamp
from .market import lead_contracts,dated_symbol
from . import sources, scoring

VERSION="api_information_v2"
CONTROL="impulse_monitor"
LAYERS=("fundamental","daily","combined")
SIGNS={"UP":1,"DOWN":-1}
# Fixed observation windows, not prediction horizons.
EARLY_MIN=15
SETTLE_MIN=30
MATERIAL_MOVE_PCT=.25
FLAT_BAND_PCT=.10
ABSORPTION_FACTOR=.5
DOMINANT_SHARE=.5
BROAD_WEIGHT=.10
MAX_AGE_MIN=25
MAX_HISTORY_DAYS=5

def dt(value):
    try:
        x=datetime.fromisoformat(str(value).replace("Z","+00:00"))
        return x.astimezone(timezone.utc) if x.tzinfo else None
    except (ValueError,TypeError):return None

def validate_scores(assessments,events):
    known={e["event_key"] for e in events}
    for a in assessments:
        for layer in LAYERS:
            direction=a[layer];field=layer+"_impact"
            if field not in a:raise RuntimeError("Missing constituent impact")
            v=a[field]
            if direction in SIGNS:
                if type(v) is not int or v not in (1,2,3):raise RuntimeError("Invalid directional impact")
            elif direction=="NEUTRAL":
                if type(v) is not int or v!=0:raise RuntimeError("Neutral impact must be zero")
            elif direction=="UNKNOWN":
                if v is not None:raise RuntimeError("Unknown impact must be null")
            else:raise RuntimeError("Invalid constituent direction")
        if "impulse_event_key" not in a:raise RuntimeError("Missing impulse reference")
        k=a["impulse_event_key"]
        if a["daily"] in SIGNS:
            if not isinstance(k,str) or k not in known or k not in a["event_keys"]:
                raise RuntimeError("Unsupported dominant impulse reference")
        elif k is not None:raise RuntimeError("Non-directional daily impulse reference")

def weighted_impact(assessments,weights,layer,adjust_event=None,factor=1.0,adjust_direction=None):
    """Signed normalized ordinal impact, with full unknown-weight bound."""
    up=down=neutral=unknown=0.0
    for a in assessments:
        w=weights[a["ticker"]];d=a[layer]
        if d=="UNKNOWN":unknown+=w;continue
        if d=="NEUTRAL":neutral+=w;continue
        v=w*a[layer+"_impact"]/3.0
        # Do not discount persistent fundamental background or a conflicting
        # combined assessment. Only matched daily-linked support is attenuated.
        if (layer!="fundamental" and adjust_event is not None and
            a.get("impulse_event_key")==adjust_event and a["daily"]==d and d==adjust_direction):
            v*=factor
        if d=="UP":up+=v
        else:down+=v
    return {"up":up,"down":down,"neutral_weight":neutral,"unknown_bound":unknown,"net":up-down}

def scores(assessments,weights,adjust_event=None,factor=1.0,adjust_direction=None):
    return {k:weighted_impact(assessments,weights,k,adjust_event,factor,adjust_direction) for k in LAYERS}

def supports(direction,weighted,combined_only=False):
    sign=SIGNS.get(direction)
    if not sign:return True
    c=weighted["combined"];d=weighted["daily"]
    return sign*c["net"]>c["unknown_bound"]+1e-9 and (combined_only or sign*d["net"]>d["unknown_bound"]+1e-9)

def choose_event(assessments,weights,events,direction):
    """Dominant index-wide group only. YM cannot identify single-stock causality."""
    if direction not in SIGNS:return None,"NO_DIRECTION"
    by={e["event_key"]:e for e in events}
    groups={}
    gross=0.0
    for a in assessments:
        if a["daily"] not in SIGNS:continue
        w=weights[a["ticker"]];v=w*a["daily_impact"]/3.0
        gross+=v
        k=a["impulse_event_key"]
        g=groups.setdefault(k,{"net":0.0,"gross":0.0,"weight":0.0,"tickers":[]})
        g["net"]+=SIGNS[a["daily"]]*v;g["gross"]+=v;g["weight"]+=w;g["tickers"].append(a["ticker"])
    if not groups or gross<=0:return None,"NO_DIRECTIONAL_EVENT"
    key,g=max(groups.items(),key=lambda x:SIGNS[direction]*x[1]["net"])
    share=SIGNS[direction]*g["net"]/gross
    if share<DOMINANT_SHARE or g["weight"]<BROAD_WEIGHT or len(g["tickers"])<2:
        return None,"NO_DOMINANT_INDEX_EVENT"
    event=by.get(key)
    if not event:return None,"MISSING_EVENT"
    t=dt(event.get("fact_time")) if event.get("fact_time_precision") in ("TIMESTAMP","SEC_ACCEPTED_AT") else None
    if not t:return None,"PUBLICATION_TIME_UNKNOWN"
    # If two distinct directional catalysts could share the first reaction
    # window, do not attribute the YM move to either.
    for other in groups:
        if other==key:continue
        e=by.get(other,{})
        ot=dt(e.get("fact_time")) if e.get("fact_time_precision") in ("TIMESTAMP","SEC_ACCEPTED_AT") else None
        if ot and abs((ot-t).total_seconds())<=1800:return None,"OVERLAPPING_EVENTS"
        if not ot and str(e.get("fact_time") or e.get("published_at") or "")[:10]==t.date().isoformat():
            return None,"OVERLAPPING_UNKNOWN_TIME"
    return {"event_key":key,"time":t,"share":share,"weight":g["weight"],"tickers":g["tickers"],"direction":direction},"OK"

def observe_reaction(rows,event_time,at,symbol,direction):
    """Compare completed closes on a single dated contract, no interpolation."""
    t=dt(event_time);at=dt(at)
    if not t or not at or t>at or at-t>timedelta(days=MAX_HISTORY_DAYS):
        return {"status":"UNAVAILABLE_EVENT_TIME"}
    if direction not in SIGNS or not dated_symbol(symbol) or lead_contracts(t)["YM=F"]!=symbol or lead_contracts(at)["YM=F"]!=symbol:
        return {"status":"UNAVAILABLE_CONTRACT"}
    data={}
    for r in rows:
        end=dt(r.get("bar_end"));p=r.get("price")
        try:p=float(p)
        except (TypeError,ValueError):continue
        if r.get("symbol")!=symbol or not end or end>at or not math.isfinite(p) or p<=0:continue
        data[end]=p
    times=sorted(data)
    if not times or at-times[-1]>timedelta(minutes=MAX_AGE_MIN):
        return {"status":"STALE_OR_MISSING_PRICE"}
    baseline=max((x for x in times if x<=t),default=None)
    if not baseline or t-baseline>timedelta(minutes=5):return {"status":"MISSING_PRE_EVENT_BAR"}
    early=min((x for x in times if x>=t+timedelta(minutes=EARLY_MIN)),default=None)
    if not early:return {"status":"WAITING_POST_EVENT_BARS"}
    if early>t+timedelta(minutes=EARLY_MIN+5):return {"status":"MISSING_POST_EVENT_BAR"}
    path=[x for x in times if x>=baseline]
    if any(b-a!=timedelta(minutes=5) for a,b in zip(path,path[1:])):
        return {"status":"NONCONTIGUOUS_BARS"}
    last=times[-1];base=data[baseline];sign=SIGNS[direction]
    initial=100*(data[early]/base-1);current=100*(data[last]/base-1)
    first=sign*initial;latest=sign*current
    out={"status":"NO_CLEAR_REACTION","symbol":symbol,"event_time":t.isoformat(),
         "baseline_at":baseline.isoformat(),"baseline_price":base,"early_at":early.isoformat(),
         "latest_at":last.isoformat(),"latest_price":data[last],
         "initial_pct":round(initial,4),"current_pct":round(current,4),"factor":1.0}
    if latest<=-MATERIAL_MOVE_PCT:
        out["status"]="OPPOSITE_REACTION"
    elif first>=MATERIAL_MOVE_PCT and latest<=first*.5:
        out["status"]="RETRACED_REACTION"
    elif first>=MATERIAL_MOVE_PCT and latest>=MATERIAL_MOVE_PCT and last-early>=timedelta(minutes=SETTLE_MIN):
        # A material initial repricing followed by a quiet observed range is
        # merely consistent with absorption, not evidence of full pricing-in.
        flat=all(abs(100*(data[x]/data[early]-1))<=FLAT_BAND_PCT for x in times if x>=early)
        if flat:out.update(status="POSSIBLY_ABSORBED",factor=ABSORPTION_FACTOR)
        elif latest>=first+FLAT_BAND_PCT:out["status"]="CONTINUING_REACTION"
        else:out["status"]="ALIGNED_REACTION"
    elif latest>=MATERIAL_MOVE_PCT:out["status"]="ALIGNED_REACTION"
    return out

def load_reaction(db,chosen,at):
    t=chosen["time"];symbol=lead_contracts(at)["YM=F"]
    if at-t>timedelta(days=MAX_HISTORY_DAYS):return {"status":"UNAVAILABLE_EVENT_TIME"}
    rows=[]
    for offset in (0,1000):
        batch=db.get("api_price_bars",{"select":"symbol,bar_end,price","symbol":"eq."+symbol,
             "bar_end":"gte."+(t-timedelta(minutes=10)).isoformat(),"order":"bar_end.asc","limit":"1000","offset":str(offset)})
        rows.extend(batch)
        if len(batch)<1000:break
    return observe_reaction(rows,t.isoformat(),at.isoformat(),symbol,chosen["direction"])

def observed_change(rows, start, at, symbol):
    """Endpoint comparison of completed same-contract observations, not a trend model."""
    start,at=dt(start),dt(at)
    if not start or not at or start>=at or not dated_symbol(symbol):
        return {"status":"UNAVAILABLE_WINDOW"}
    if lead_contracts(start)["YM=F"]!=symbol or lead_contracts(at)["YM=F"]!=symbol:
        return {"status":"UNAVAILABLE_CONTRACT"}
    data={}
    for r in rows:
        t=dt(r.get("bar_end"))
        try:p=float(r.get("price"))
        except (ValueError,TypeError):continue
        if r.get("symbol")==symbol and t and t<=at and math.isfinite(p) and p>0:
            data[t]=p
    latest=max(data,default=None)
    if not latest or at-latest>timedelta(minutes=MAX_AGE_MIN):
        return {"status":"STALE_OR_MISSING_PRICE"}
    baseline=max((t for t in data if t<=start),default=None)
    if not baseline or start-baseline>timedelta(minutes=5) or latest<=baseline:
        return {"status":"MISSING_BASELINE"}
    points=data[latest]-data[baseline]
    return {"status":"OK","symbol":symbol,"from":baseline.isoformat(),"to":latest.isoformat(),
            "from_price":data[baseline],"to_price":data[latest],"points":round(points,4),
            "pct":round(100*points/data[baseline],6)}


def same_day_anchor(value,at):
    from .analysis_window import WARSAW
    x=dt(value);at=dt(at)
    if x and at and x<=at and x.astimezone(WARSAW).date()==at.astimezone(WARSAW).date():
        return x
    return None

def information_direction(signal):
    if not signal:return None
    e=signal.get("evidence") or {}
    if e.get("signal_policy")==scoring.SESSION_POLICY:
        # Validate the current pressure from the daily layer rather than
        # trusting a material-impulse label or the longer-horizon balance.
        weighted=e.get("weighted_impact") or {}
        try:
            if "daily" not in weighted:weighted=scores(e["assessments"],e["index_weights"])
            d=scoring.session_direction(weighted)
            return d if d in SIGNS else None
        except (KeyError,ValueError,TypeError):return None
    if signal.get("direction") in SIGNS:return signal["direction"]
    layer="combined" if e.get("scoring_method")==scoring.METHOD else "daily"
    net=(e.get("weighted_impact") or {}).get(layer,{}).get("net")
    if net is None:
        try:net=scores(e["assessments"],e["index_weights"])[layer]["net"]
        except (KeyError,ValueError,TypeError):return None
    return "UP" if net>1e-9 else "DOWN" if net<-1e-9 else None

def bias_anchor(signal,old,at):
    """Same Warsaw day, same information sign; never reset on a new report ID."""
    direction=information_direction(signal)
    if direction not in SIGNS:return None
    if old.get("information_direction")==direction and ((signal.get("evidence") or {}).get("signal_policy")!=scoring.SESSION_POLICY or old.get("signal_policy")==scoring.SESSION_POLICY):
        anchor=same_day_anchor(old.get("bias_since"),at)
        if anchor:
            # Only a genuinely new, source-backed material surprise can
            # start a new reaction window within the same sign. A repeated
            # headline/report or re-evaluation of existing facts cannot.
            e=(signal or {}).get("evidence") or {}
            prior=same_day_anchor(old.get("assessed_at"),at)
            if (e.get("signal_policy") in scoring.ACTIVE_POLICIES and e.get("signal_basis")=="ACTIVE" and
                    signal.get("id")!=old.get("analysis_id") and prior):
                keys=set(e.get("signal_event_keys") or [])-set(old.get("signal_event_keys") or [])
                surprise={a.get("impulse_event_key") for a in e.get("assessments",[])
                          if a.get("daily")==direction and a.get("activity")=="NEW_SURPRISE"}
                arrivals=[dt(x.get("fact_time")) for x in e.get("active_events",[])
                          if x.get("event_key") in keys & surprise and
                          x.get("fact_time_precision") in ("TIMESTAMP","SEC_ACCEPTED_AT")]
                fresh=[t for t in arrivals if t and prior<t<=at and same_day_anchor(t,at)]
                if fresh:return min(fresh)
            return anchor
    return same_day_anchor((signal or {}).get("asof"),at)

def market_context(db,at,previous_at=None,bias_since=None):
    """Small price-only observation packet from the existing free quote store."""
    at=dt(at);previous=dt(previous_at)
    if not at:return {"last_hour":{"status":"UNAVAILABLE_WINDOW"}}
    start=at-timedelta(hours=1)
    # A previous assessment on the same Warsaw day is a comparison anchor,
    # not a new forecast horizon. Do not compare yesterday as today's impulse.
    from .analysis_window import WARSAW,START_HOUR
    previous=same_day_anchor(previous,at)
    anchor=same_day_anchor(bias_since,at)
    local=at.astimezone(WARSAW)
    session=local.replace(hour=START_HOUR,minute=0,second=0,microsecond=0).astimezone(timezone.utc)
    windows={"last_hour":start}
    if previous and previous<at:windows["since_previous_analysis"]=previous
    if anchor and anchor<at:windows["since_bias"]=anchor
    if session<at:windows["session_to_now"]=session
    symbol=lead_contracts(at)["YM=F"]
    try:
        rows=db.get("api_price_bars",{"select":"symbol,bar_end,price","symbol":"eq."+symbol,
             "bar_end":"gte."+(min(windows.values())-timedelta(minutes=5)).isoformat(),
             "order":"bar_end.asc","limit":"1000"})
        out={k:observed_change(rows,t,at,symbol) for k,t in windows.items()}
        if any(v["status"]!="OK" for v in out.values()):
            # A fallback quote is an observation, not a five-minute bar.
            # Compare two points from the same provider only; never splice
            # them with bars or use them for event-time/absorption sequences.
            try:
                snapshots=db.get("market_snapshots",{"select":"captured_at,payload",
                     "captured_at":"gte."+(min(windows.values())-timedelta(minutes=30)).isoformat(),
                     "order":"captured_at.desc","limit":"20"})
            except Exception:snapshots=[]
            points={"FMP":[],"Yahoo Finance":[]}
            expected={"FMP":"FMP_QUOTE","Yahoo Finance":"YAHOO_QUOTE"}
            for snap in snapshots:
                q=(snap.get("payload") or {}).get("quotes",{}).get(symbol,{})
                provider=q.get("provider")
                if provider in points and q.get("status")==expected[provider] and q.get("quote_kind")=="POINT":
                    points[provider].append({"symbol":symbol,"bar_end":q.get("bar_end"),"price":q.get("close")})
            for k,t in windows.items():
                if out[k]["status"]!="OK":
                    usable=[]
                    for provider,series in points.items():
                        obs=observed_change(series,t,at,symbol)
                        if obs["status"]=="OK":usable.append({**obs,"source":provider,"observation_kind":"POINT_QUOTES"})
                    if usable:out[k]=max(usable,key=lambda x:dt(x["to"]))
        if anchor:out["bias_anchor"]=anchor.isoformat()
        return out
    except Exception:
        return {"last_hour":{"status":"PRICE_READ_ERROR"}}


def compare_market(observations,direction):
    """Compare the full persistence window and recent response, not a forecast.

    A short aligned move cannot clear a contrary cumulative response.
    Today's overall move is descriptive (not evidence for a new catalyst).
    """
    valid={k:observations[k] for k in ("since_bias","last_hour","since_previous_analysis")
           if observations.get(k,{}).get("status")=="OK"}
    if direction not in SIGNS:return {"status":"NO_INFORMATION_BIAS","observation":next(iter(valid.values()),None)}
    if not valid:return {"status":"UNAVAILABLE","direction":direction}
    def signed(k):return SIGNS[direction]*valid[k]["pct"]
    opposite=[k for k in valid if signed(k)<0]
    key=opposite[0] if opposite else next(iter(valid))
    status="OPPOSITE" if opposite else "ALIGNED" if any(signed(k)>0 for k in valid) else "FLAT"
    if "since_bias" in valid and signed("since_bias")>0 and opposite:
        # A recent move conflicts with a still-aligned cumulative response:
        # warn but do not claim a reversal from a single short price window.
        status="MIXED"
    change=valid[key]
    return {"status":status,"direction":direction,"observation":change,"window":key,
            "material_opposition":status=="OPPOSITE" and any(signed(k)<=-MATERIAL_MOVE_PCT for k in opposite),
            "cumulative_opposition":"since_bias" in opposite}


def reaction_state(db,signal,at=None,market=None,old=None):
    at=at or now()
    e=(signal or {}).get("evidence") or {}
    base={"analysis_id":(signal or {}).get("id"),"at":at.isoformat(),"status":"AWAITING_WEIGHTED_ANALYSIS",
          "effective_direction":(signal or {}).get("direction"),"risk":(signal or {}).get("risk"),"strength":(signal or {}).get("strength")}
    if not signal or e.get("methodology")!=VERSION:return base
    aa=e["assessments"];weights=e["index_weights"];events=e["active_events"]
    validate_scores(aa,events)
    raw=scores(aa,weights)
    base.update(raw_scores=raw,adjusted_scores=raw)
    confirmed=signal["direction"]
    # Even an unresolved combined assessment can contain a directional daily
    # pressure. Check it against the market; never promote it to a signal.
    revised=e.get("scoring_method")==scoring.METHOD
    daily=raw["daily"]["net"]
    net=raw["combined"]["net"] if revised else daily
    direction=information_direction(signal) if e.get("signal_policy")==scoring.SESSION_POLICY else confirmed if confirmed in SIGNS else "UP" if net>1e-9 else "DOWN" if net<-1e-9 else None
    old=old or {}
    anchor=bias_anchor(signal,old,at)
    observations=market if market is not None else market_context(db,at,bias_since=anchor)
    active_policy=e.get("signal_policy") in scoring.ACTIVE_POLICIES
    if active_policy:
        # The packet supplied to the model described the previous bias.
        # For a changed sign, do not treat pre-assessment price moves as a
        # response to the new information. A fresh event may still be checked below.
        supplied=dt(observations.get("bias_anchor"))
        if market is not None and anchor and supplied!=anchor:
            observations=market_context(db,at,bias_since=anchor)
        relevant=dict(observations)
        if anchor and at-anchor<timedelta(hours=1):
            # The recent and previous-assessment windows may precede the
            # new bias; only completed observations after its own anchor count.
            relevant.pop("last_hour",None)
            relevant.pop("since_previous_analysis",None)
        comparison=compare_market(relevant,direction)
        # When the cumulative quote is missing, a one-hour correction
        # cannot establish that the previously observed contradiction ended.
        if (anchor and old.get("information_direction")==direction and
                (e.get("signal_policy")!=scoring.SESSION_POLICY or old.get("signal_policy")==scoring.SESSION_POLICY) and
                same_day_anchor(old.get("bias_since"),at)==anchor and
                (old.get("market_comparison") or {}).get("status")=="OPPOSITE" and
                relevant.get("since_bias",{}).get("status")!="OK" and
                comparison.get("status")!="OPPOSITE"):
            comparison={**(old.get("market_comparison") or {}),"status":"OPPOSITE",
                        "carried_opposition":True}
    else:comparison=compare_market(observations,direction)
    base.update(signal_policy=e.get("signal_policy"),bias_since=anchor.isoformat() if anchor else None,
                assessed_at=signal.get("asof"),signal_event_keys=e.get("signal_event_keys") or [])
    base.update(market_observations=observations,market_comparison=comparison,
                information_direction=direction)
    def finish(state):
        if comparison.get("status")=="MIXED" and state.get("risk")=="LOW":state["risk"]="ELEVATED"
        if comparison.get("material_opposition") or (active_policy and comparison.get("status")=="OPPOSITE"):
            state.update(effective_direction="NO_DATA",strength="UNKNOWN",risk="HIGH")
        return state
    if direction not in SIGNS:return {**base,"status":"NO_DIRECTION"}
    if revised and SIGNS[direction]*daily<=1e-9:
        # No aligned daily event is required for a combined, background-led
        # information direction. Aggregate price validation still ran above.
        return finish({**base,"status":"NO_ALIGNED_DAILY_EVENT"})
    chosen,status=choose_event(aa,weights,events,direction)
    if not chosen:return finish({**base,"status":status,"risk":"ELEVATED" if base["risk"]=="LOW" else base["risk"]})
    try:observed=load_reaction(db,chosen,at)
    except Exception:observed={"status":"PRICE_READ_ERROR"}
    base.update(observed,event_key=chosen["event_key"],event_share=round(chosen["share"],4),
                event_weight=round(chosen["weight"],4),event_tickers=chosen["tickers"])
    if observed["status"]=="POSSIBLY_ABSORBED":
        if base["risk"]=="LOW":base["risk"]="ELEVATED"
        if not revised:
            adjusted=scores(aa,weights,chosen["event_key"],ABSORPTION_FACTOR,direction)
            base["adjusted_scores"]=adjusted
            base["strength"]={"STRONG":"MODERATE","MODERATE":"WEAK"}.get(base["strength"],base["strength"])
            if not supports(direction,adjusted):
                base.update(effective_direction="NO_DATA",strength="UNKNOWN",risk="HIGH")
        # In the revised scoring, the price pattern cannot quantify how much
        # of a fundamental premise is discounted. Record risk, not a haircut.
    elif observed["status"] in ("OPPOSITE_REACTION","RETRACED_REACTION"):
        # A price contradiction suspends an information signal; never
        # creates the opposite directional signal or claims the news false.
        base.update(effective_direction="NO_DATA",risk="HIGH",strength="UNKNOWN")
    elif observed["status"] not in ("ALIGNED_REACTION","CONTINUING_REACTION") and base["risk"]=="LOW":
        base["risk"]="ELEVATED"
    return finish(base)

def refresh(db,signal,at=None,market=None):
    """Persist only bounded transition history; keep Sol evidence immutable."""
    at=at or now();previous=sources.state(db,CONTROL)
    old=previous.get("current") or {}
    state=reaction_state(db,signal,at,market=market,old=old)
    history=[x for x in previous.get("history",[]) if dt(x.get("asof")) and dt(x["asof"])>=at-timedelta(days=3)]
    # Do not re-enable a suspended direction on price alone. A new
    # independently justified information analysis can restore it.
    if signal and old.get("analysis_id")==signal["id"] and old.get("effective_direction")=="NO_DATA" and signal["direction"] in SIGNS:
        state.update(effective_direction="NO_DATA",strength="UNKNOWN",risk="HIGH",suspended_until_new_analysis=True)
    if signal and signal["evidence"].get("methodology")==VERSION:
        if state.get("effective_direction")=="NO_DATA" and signal["direction"] in SIGNS:
            state["suspended_until_new_analysis"]=True
        fields=("effective_direction","risk","strength")
        reference=old if old.get("analysis_id")==signal["id"] else {"effective_direction":signal["direction"],"risk":signal["risk"],"strength":signal["strength"]}
        changed=any(state.get(k)!=reference.get(k) for k in fields)
        state["transition_at"]=at.isoformat() if changed else old.get("transition_at",signal["asof"]) if old.get("analysis_id")==signal["id"] else signal["asof"]
        if changed:
            history.append({"analysis_id":signal["id"],"asof":at.isoformat(),"direction":state["effective_direction"],
               "risk":state["risk"],"strength":state["strength"],"status":state["status"],"event_key":state.get("event_key"),
               "current_pct":state.get("current_pct"),"suspended_until_new_analysis":bool(state.get("suspended_until_new_analysis"))})
    sources.put(db,CONTROL,{"current":state,"history":history[-300:]})
    return state
