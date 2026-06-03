from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from src.hca_backtest.models import DailyWindow


# America/New_York handles EDT/EST automatically. This matters because noon ET
# is 16:00 UTC during daylight saving time and 17:00 UTC during standard time.
ET = ZoneInfo("America/New_York")

# West Africa Time is fixed at UTC+1 and has no daylight-saving transition.
WAT = timezone(timedelta(hours=1))


# Convert a calendar date's noon in New York into UTC. This gives the Binance
# candle timestamp used for Polymarket daily BTC market open/close references.
def et_noon_to_utc(year: int, month: int, day: int) -> datetime:
    local_noon = datetime(year, month, day, 12, 0, tzinfo=ET)
    return local_noon.astimezone(timezone.utc)


# Helper for displaying timestamps in the user's local WAT timezone.
def utc_to_wat(value: datetime) -> datetime:
    return value.astimezone(WAT)


# Build the 24-hour daily Polymarket window for a given ET calendar date.
def daily_window(year: int, month: int, day: int) -> DailyWindow:
    open_time = et_noon_to_utc(year, month, day)
    close_time = open_time + timedelta(days=1)
    return DailyWindow(open_time_utc=open_time, close_time_utc=close_time)
