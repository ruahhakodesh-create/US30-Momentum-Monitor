"""GitHub's scheduler uses plain UTC; Python enforces Warsaw wall-clock hours."""
from datetime import datetime, timezone
from .analysis_window import WARSAW, is_open

UTC_MODES = {
    "37 7-19 * * 1-5": "market",
    "30 6,7 * * 1-5": "weights",
    "30 11,12 * * 1-5": "daily",
}

def mode_for(schedule, event="schedule"):
    if event == "push":
        # The workflow accepts only the explicitly named one-time release smoke.
        return "market"
    if event != "schedule":
        raise ValueError("Unrecognized trigger")
    return UTC_MODES[schedule]

def due(mode, at=None):
    at = at or datetime.now(timezone.utc)
    local = at.astimezone(WARSAW)
    minutes = local.hour * 60 + local.minute
    if local.weekday() >= 5:
        return False
    if mode == "market":
        return is_open(at)
    if mode == "weights":
        return 8*60+30 <= minutes < 13*60+15
    if mode == "daily":
        # Skip the earlier candidate outside Warsaw time; DB deduplicates
        # the later candidate and tolerates delays after the intended time.
        return 13*60+30 <= minutes < 21*60
    return False
