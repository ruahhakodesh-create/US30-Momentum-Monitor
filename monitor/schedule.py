"""External dispatch only; Python enforces Warsaw wall-clock hours."""
from datetime import datetime, timezone
from .analysis_window import WARSAW, is_open, is_trading_day

DISPATCH_MODES = ("market", "weights", "daily")

def mode_for(mode, event="workflow_dispatch"):
    if event != "workflow_dispatch" or mode not in DISPATCH_MODES:
        raise ValueError("Unrecognized trigger or mode")
    return mode

def due(mode, at=None):
    at = at or datetime.now(timezone.utc)
    local = at.astimezone(WARSAW)
    minutes = local.hour * 60 + local.minute
    if not is_trading_day(local.date()):
        return False
    if mode == "market":
        return is_open(at)
    if mode == "weights":
        return 8*60+30 <= minutes < 13*60+15
    if mode == "daily":
        return 13*60+30 <= minutes < 21*60
    return False
