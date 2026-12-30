"""Comparable ordinal impact grades and a transparent two-horizon cross.

The grades are evidence-anchored categories, not return forecasts. The model
chooses the residual strength; Python checks that it is logically consistent.
No fixed fundamental/intraday coefficient is used.
"""
METHOD = "strength_cross_v2"
SESSION_POLICY = "current_pressure_v1"
ACTIVE_POLICIES = ("documented_active_v1", SESSION_POLICY)
EPS = 1e-9
SIGNS = {"UP": 1, "DOWN": -1}

def grade(direction, impact):
    if direction == "UNKNOWN" or impact is None:
        return None
    if direction == "NEUTRAL":
        return 0
    return SIGNS[direction] * impact

def direction(value):
    return "UNKNOWN" if value is None else "UP" if value > 0 else "DOWN" if value < 0 else "NEUTRAL"

def cross(f, d, proposed):
    """Return (validated grade, relation, status).

    A zero or equal opposing pair has a determined result on this scale.
    For aligned or unequal opposing grades, require a coherent residual from
    the AI instead of inventing a magnitude or adding two weighted layers.
    """
    if f is None or d is None:
        return None, "UNRESOLVED", "UNRESOLVED"
    if d == 0:
        return f, "BACKGROUND_ONLY", "DERIVED"
    if f == 0:
        return d, "DAILY_ONLY", "DERIVED"
    if f*d > 0:
        if proposed is None:return None,"ALIGNED","UNRESOLVED"
        valid = (type(proposed) is int and proposed*f > 0 and
                 max(abs(f),abs(d)) <= abs(proposed) <= min(3,abs(f)+abs(d)))
        return (proposed,"ALIGNED","VALID") if valid else (None,"ALIGNED","INCONSISTENT")
    if abs(f) == abs(d):
        return 0,"BALANCED_OPPOSITION","DERIVED"
    dominant = f if abs(f)>abs(d) else d
    relation = "BACKGROUND_DOMINATES" if dominant==f else "DAILY_DOMINATES"
    if proposed is None:return None,relation,"UNRESOLVED"
    valid=(type(proposed) is int and proposed*dominant>0 and 1<=abs(proposed)<abs(dominant))
    return (proposed,relation,"VALID") if valid else (None,relation,"INCONSISTENT")

def known_direction(score):
    net=score["net"]
    return "UP" if net>EPS else "DOWN" if net<-EPS else "NEUTRAL"

def decisive(score):
    net=score["net"];unknown=score["unknown_bound"]
    if net>unknown+EPS:return "UP"
    if -net>unknown+EPS:return "DOWN"
    return "NEUTRAL" if unknown<=EPS else "NO_DATA"


def session_direction(scores):
    """Primary intraday information direction, never a price prediction.

    The daily grades measure economically documented current impact *in the
    context of each constituent's fundamentals*. A long-term grade is not
    added a second time; it remains a separate contextual assessment. No
    minimum point threshold or fixed two-horizon coefficient is introduced.
    """
    return decisive(scores["daily"])
