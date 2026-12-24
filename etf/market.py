"""One bounded Yahoo chart response per ticker. Keep only required bars."""
import json
import time
from datetime import datetime
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from .calendar import DAY, SYD, session
from .config import Invalid, number, require


def stamp(d):
    return int(datetime(d.year, d.month, d.day, tzinfo=SYD).timestamp())


def fetch(t, start, end):
    url = (f'https://query1.finance.yahoo.com/v8/finance/chart/{t}?period1={stamp(start)}'
           f'&period2={stamp(end+DAY)}&interval=1d&events=splits&includeAdjustedClose=true')
    request = Request(url, headers={'User-Agent': 'Mozilla/5.0 ETFMonitor/1.0'})
    for attempt in range(3):
        try:
            with urlopen(request, timeout=10) as response:
                raw = response.read(1_000_001)
                require(len(raw) <= 1_000_000, f'{t} response too large')
                return json.loads(raw)['chart']
        except HTTPError as e:
            e.close()
            if e.code not in (408, 429, 500, 502, 503, 504):
                raise Invalid(f'{t} provider HTTP {e.code}') from None
        except (OSError, HTTPException):
            pass
        if attempt < 2:
            time.sleep(2 ** attempt)
    raise Invalid(f'{t} unavailable after three attempts')


def quotes(t, dates, held_since, now):
    end = max(dates)
    start = min(min(dates), held_since or end)
    try:
        chart = fetch(t, start, end)
        require(chart['error'] is None and len(chart['result']) == 1, f'{t} provider error')
        r = chart['result'][0]
        m = r['meta']
        require(m['currency'] == 'AUD' and m['symbol'] == t and m['exchangeName'] == 'ASX'
                and m['exchangeTimezoneName'] == 'Australia/Sydney'
                and m['instrumentType'] == 'ETF' and m['dataGranularity'] == '1d',
                f'{t} unsupported market, currency or instrument')
        updated = datetime.fromtimestamp(m['regularMarketTime'], SYD)
        require(end <= updated.date() and updated <= now, f'{t} stale or future feed')
        if updated.date() == end:
            early = end.month == 12 and end in {
                session(end.replace(day=24), ()), session(end.replace(day=31), ())}
            require(updated.hour >= (14 if early else 16), f'{t} close unconfirmed')
        if held_since:
            for split in r.get('events', {}).get('splits', {}).values():
                when = datetime.fromtimestamp(split['date'], SYD).date()
                require(not held_since < when <= end, f'{t} split, refresh manual units')
        ind = r['indicators']
        q = ind['quote'][0]
        adj = ind['adjclose'][0]['adjclose']
        bars = {}
        for ts, price, adjusted, volume in zip(r['timestamp'], q['close'], adj, q['volume'], strict=True):
            d = datetime.fromtimestamp(ts, SYD).date()
            if d in dates:
                require(d not in bars and all(number(v) and v > 0 for v in (price, adjusted, volume)),
                        f'{t} invalid or ambiguous bar on {d}')
                bars[d] = (price, adjusted)
        missing = dates - bars.keys()
        if missing:
            raise Invalid(f'{t} missing close on {min(missing)}')
        return bars
    except Invalid:
        raise
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, OSError, OverflowError):
        raise Invalid(f'{t} incomplete or malformed data') from None
