"""Wall-clock policy for paid analysis; daylight saving follows Warsaw."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

WARSAW = ZoneInfo("Europe/Warsaw")
START_HOUR = 9
END_HOUR = 21
PAUSE_REASON = "OUTSIDE_ANALYSIS_WINDOW"


class WindowClosed(RuntimeError):
    pass


def is_open(at=None):
    at = at if at is not None else datetime.now(timezone.utc)
    if at.tzinfo is None or at.utcoffset() is None:
        raise ValueError("Analysis window requires a timezone-aware timestamp")
    local = at.astimezone(WARSAW)
    return local.weekday() < 5 and START_HOUR <= local.hour < END_HOUR


def require_open(at=None):
    if not is_open(at):
        raise WindowClosed(PAUSE_REASON)
