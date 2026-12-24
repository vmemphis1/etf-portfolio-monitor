"""Sydney dates for ASX cash products. Settlement holidays can differ."""
from datetime import date, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo

from .config import require

SYD = ZoneInfo("Australia/Sydney")
DAY = timedelta(days=1)


@lru_cache(maxsize=32)
def holidays(y):
    # Gregorian computus for Easter Sunday (Meeus/Jones/Butcher).
    a = y % 19
    b, c = divmod(y, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19*a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2*e + 2*i - h - k) % 7
    m = (a + 11*h + 22*l) // 451
    month, offset = divmod(h + l - 7*m + 114, 31)
    easter = date(y, month, offset+1)
    june = date(y, 6, 8)
    closed = {easter-2*DAY, easter+DAY, date(y, 4, 25), june + (-june.weekday() % 7)*DAY}
    for mo, day in [(1, 1), (1, 26), (12, 25), (12, 26)]:
        dt = date(y, mo, day)
        while dt.weekday() >= 5 or dt in closed:
            dt += DAY
        closed.add(dt)
    if y == 2022:
        closed.add(date(2022, 9, 22))
    return closed


def session(day, extra, step=-1):
    for _ in range(31):
        if day.weekday() < 5 and day not in holidays(day.year) and day not in extra:
            return day
        day += step*DAY
    require(False, 'Check ASX calendar and extra_closed')


def month_end(day, extra):
    next_month = (day.replace(day=1) + 31*DAY).replace(day=1)
    return session(next_month - DAY, extra)


def previous(day, extra):
    return session(day.replace(day=1) - DAY, extra)


def completed(now, extra):
    local = now.astimezone(SYD)
    # Wait beyond the closing auction, including on shortened days.
    last = session(local.date() if local.hour >= 19 else local.date()-DAY, extra)
    end = month_end(last, extra)
    return last, end if last >= end else previous(last, extra)
