"""Two connected information horizons. Context is not a forecast or entry signal."""
import math
from datetime import datetime, timezone
from . import scoring

METHOD = "two_horizon_v1"
CONTROL = "directional_context"
SIGN = {"UP": 1, "DOWN": -1}
EPS = 1e-9


def carry_background(a):
    """No new material impulse isn't a reversal or zero fundamental context.

    Only carry an explicitly assessed no-impulse row; never turn unresolved
    or missing information into a directional daily or combined assessment.
    """
    if (a.get("daily") == "NEUTRAL" and a.get("daily_basis") == "NO_MATERIAL_IMPULSE"
            and not a.get("blocking_event_keys") and a.get("information_transport") != "SOURCE_GAP"):
        return {**a, "combined": a["fundamental"], "combined_impact": a["fundamental_impact"]}
    return dict(a)


def score(rows, weights, layer):
    up = down = unknown = neutral = 0.0
    for a in rows:
        w = weights[a["ticker"]]
        d, v = a[layer], a[layer+"_impact"]
        if d == "UNKNOWN" and v is None:
            unknown += w
        elif d == "NEUTRAL" and type(v) is int and v == 0:
            neutral += w
        elif d in SIGN and type(v) is int and v in (1, 2, 3):
            if d == "UP": up += w * v / 3
            else: down += w * v / 3
        else:
            raise ValueError("Invalid impact")
    return {"up":up, "down":down, "net":up-down, "unknown_bound":unknown, "neutral_weight":neutral}


def decisive(s):
    if s["net"] > s["unknown_bound"] + EPS: return "UP"
    if -s["net"] > s["unknown_bound"] + EPS: return "DOWN"
    return "NEUTRAL" if s["unknown_bound"] <= EPS else "NO_DATA"


def evaluate(assessments, weights, confirmed="NO_DATA", risk="UNKNOWN", scoring_method=None, signal_policy=None):
    if (len(assessments) != 30 or len(weights) != 30
            or len({a["ticker"] for a in assessments}) != 30
            or {a["ticker"] for a in assessments} != set(weights)
            or any(not math.isfinite(w) or w <= 0 for w in weights.values())
            or abs(sum(weights.values())-1) > .001):
        raise ValueError("Incomplete index weights")
    rows = [carry_background(a) for a in assessments]
    scores = {layer:score(rows,weights,layer) for layer in ("fundamental","daily","combined")}
    f,d,c = (scores[k] for k in ("fundamental","daily","combined"))
    base, daily, joined = (decisive(x) for x in (f,d,c))
    daily_mix = ("MIXED" if d["up"] > EPS and d["down"] > EPS else
                 "UP_ONLY" if d["up"] > EPS else "DOWN_ONLY" if d["down"] > EPS else
                 "UNRESOLVED" if d["unknown_bound"] > EPS else "NO_IMPULSE")
    bias, state = "NO_DATA", "NO_RELIABLE_BACKGROUND"
    counter = False
    if base in SIGN:
        sign = SIGN[base]
        counter = (d["down"] if base=="UP" else d["up"]) > EPS
        against = daily in SIGN and daily != base
        crossed = sign * c["net"] < -EPS and sign * d["net"] < -EPS
        if against or crossed:
            # Warn before a confirmed reversal. Never promote an uncertain
            # counterimpulse to a new directional bias.
            if against and joined == daily and confirmed == daily:
                bias, state = daily, "OPPOSITE_EVIDENCE"
            else:
                bias,state = "NEUTRAL","REVERSAL_RISK"
        else:
            bias = base
            if daily == base and joined == base:
                state = "SUPPORTED"
            elif joined == base:
                state = "BACKGROUND_INTACT"
            else:
                state = "BACKGROUND_UNCERTAIN"
    elif daily in SIGN and daily == joined and confirmed == daily:
        bias,state = daily,"ACTIVE_IMPULSE"
    elif base == "NEUTRAL" and d["unknown_bound"] <= EPS:
        bias,state = "NEUTRAL","NO_RELIABLE_BACKGROUND"
    # Keep historical classifications intact. In the revised method, the
    # combined balance alone defines the information direction; daily pressure
    # describes whether background is supported, weakened or overturned.
    if scoring_method == scoring.METHOD:
        bias=joined
        known=scoring.known_direction(c)
        counter=(d["down"] if base=="UP" else d["up"])>EPS if base in SIGN else False
        opposed=base in SIGN and SIGN[base]*d["net"] < -EPS
        if base in SIGN and joined==base:
            if opposed:state="BACKGROUND_WEAKENED"
            elif SIGN[base]*c["net"]>SIGN[base]*f["net"]+EPS:state="SUPPORTED"
            else:state="BACKGROUND_INTACT"
        elif base in SIGN and joined in SIGN and joined!=base:
            state="OPPOSITE_EVIDENCE"
        elif base in SIGN and (opposed or (known in SIGN and known!=base)):
            state="REVERSAL_RISK"
        elif base in SIGN:
            state="BACKGROUND_UNCERTAIN"
        elif joined in SIGN:
            state="ACTIVE_IMPULSE"
        else:
            state="NO_RELIABLE_BACKGROUND"
    else:
        known=scoring.known_direction(c)
    # In the current policy the weighted daily score already reflects the
    # documented current impact of facts, judged in fundamental context.
    # A separate longer-horizon grade cannot override that pressure.
    session = scoring.session_direction(scores)
    session_known = scoring.known_direction(d)
    current = signal_policy == scoring.SESSION_POLICY
    if current:
        bias=session
        if session=="NO_DATA":
            state="SESSION_UNRESOLVED"
        elif session=="NEUTRAL":
            state="SESSION_NO_PRESSURE" if daily_mix=="NO_IMPULSE" else "SESSION_BALANCED"
        elif base in SIGN:
            state="SESSION_SUPPORTED" if session==base else "SESSION_CONTRARY_BACKGROUND"
        else:
            state="SESSION_INDEPENDENT"
    # Preserve the uncertainty of the layer determining the direction.
    # This is not a claim about a trend of the market price.
    return {"method":METHOD,"scoring_method":scoring_method,"combined_known_direction":known,
            "session_direction":session,"session_known_direction":session_known,
            "bias":bias,"state":state,"fundamental_direction":base,
            "daily_direction":daily,"daily_mix":daily_mix,"combined_direction":joined,
            "counterevidence":counter,"confirmed_direction":confirmed,"risk":risk,
            "scores":scores,"unknown_weight":d["unknown_bound"] if current or scoring_method!=scoring.METHOD else c["unknown_bound"],
            "carried_count":sum(a["daily"]=="NEUTRAL" and a.get("daily_basis")=="NO_MATERIAL_IMPULSE"
                                and not a.get("blocking_event_keys") and a.get("information_transport")!="SOURCE_GAP"
                                for a in rows)}


def snapshot(signal, coverage=None, at=None, checked_at=None,current_weights=None,weight_date=None):
    if not signal: return None
    e = signal.get("evidence") or {}
    try:
        # Legacy assessments without the explicit basis cannot be reinterpreted.
        aa = e["assessments"]
        if not all("daily_basis" in a for a in aa): return None
        old_weights=e["index_weights"]
        weights=current_weights if current_weights is not None and set(current_weights)==set(old_weights) else old_weights
        reweighted=weights!=old_weights
        method=e.get("scoring_method")
        policy=e.get("signal_policy")
        context = evaluate(aa,weights,signal["direction"],signal["risk"],method,policy)
        # A weight refresh does not create a new confirmed impulse. It
        # can, however, remove a previous confirmation that no longer has
        # the required directional support; historical signal is immutable.
        if policy==scoring.SESSION_POLICY:
            active_supported=context["session_direction"]==signal["direction"]
        else:
            active_supported=context["combined_direction"]==signal["direction"] and (method==scoring.METHOD or context["daily_direction"]==signal["direction"])
        if reweighted and signal["direction"] in SIGN and not active_supported:
            context=evaluate(aa,weights,"NO_DATA",signal["risk"],method,policy)
        context["signal_policy"]=e.get("signal_policy")
        context["signal_basis"]=e.get("signal_basis")
        context["assessment_method"]=e.get("assessment_method")
        context["pressure_change"]=e.get("pressure_change")
        context["weight_date"]=weight_date if weights is current_weights and weight_date else e.get("weight_date")
        context["weights_recomputed"]=reweighted
    except (KeyError,ValueError,TypeError):
        return None
    context.update(analysis_id=signal["id"],analysis_at=signal["asof"],
                   evaluated_at=(at or datetime.now(timezone.utc)).isoformat(),
                   checked_at=checked_at,coverage=coverage or {})
    return context
