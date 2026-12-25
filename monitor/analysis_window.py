"""Wall-clock policy for paid analysis; daylight saving follows Warsaw."""
import json
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

WARSAW = ZoneInfo("Europe/Warsaw")
START_HOUR = 9
END_HOUR = 21
PAUSE_REASON = "OUTSIDE_ANALYSIS_WINDOW"
HOLIDAY_REASON = "MARKET_HOLIDAY"
# Shared published YM calendar; no external request or trading-day guess.
CALENDAR = json.loads((Path(__file__).resolve().parents[1] / "dashboard" / "market-holidays.json").read_text(encoding="utf-8"))
FULL_CLOSURES = CALENDAR["fullClosures"]


def holiday_on(day):
    return FULL_CLOSURES.get(day.isoformat())


def is_trading_day(day):
    return day.weekday() < 5 and not holiday_on(day)


def holiday_at(at):
    if at.tzinfo is None or at.utcoffset() is None:
        raise ValueError("Holiday check requires a timezone-aware timestamp")
    return holiday_on(at.astimezone(WARSAW).date())


class WindowClosed(RuntimeError):
    pass


def is_open(at=None):
    at = at if at is not None else datetime.now(timezone.utc)
    if at.tzinfo is None or at.utcoffset() is None:
        raise ValueError("Analysis window requires a timezone-aware timestamp")
    local = at.astimezone(WARSAW)
    return is_trading_day(local.date()) and START_HOUR <= local.hour < END_HOUR


def require_open(at=None):
    at = at if at is not None else datetime.now(timezone.utc)
    if not is_open(at):
        raise WindowClosed(HOLIDAY_REASON if holiday_at(at) else PAUSE_REASON)
