"""Test harness only. Inject synthetic Yahoo responses before launching zipapp."""
import io
import json
import runpy
import sys
import urllib.request
from datetime import datetime, timedelta
from urllib.parse import urlsplit, parse_qs
from zoneinfo import ZoneInfo

SYD = ZoneInfo("Australia/Sydney")


def synthetic(req, timeout):
    url = urlsplit(req.full_url)
    assert req.get_method() == 'GET' and url.hostname == 'query1.finance.yahoo.com'
    q = parse_qs(url.query)
    start, stop = [datetime.fromtimestamp(int(q[k][0]), SYD) for k in ('period1','period2')]
    n = (stop.date() - start.date()).days
    bars = [int((start + timedelta(days=i, hours=10)).timestamp()) for i in range(n)]
    r = dict(meta=dict(currency='AUD', exchangeName='ASX', exchangeTimezoneName='Australia/Sydney',
                       symbol=url.path.split('/')[-1], dataGranularity='1d', instrumentType='ETF',
                       regularMarketTime=bars[-1]+6*3600),
             timestamp=bars,
             indicators=dict(quote=[dict(close=[10]*n, volume=[1]*n)],
                             adjclose=[dict(adjclose=[10]*n)]))
    return io.BytesIO(json.dumps({'chart': {'error': None, 'result': [r]}}).encode())


if __name__ == '__main__':
    urllib.request.urlopen = synthetic
    sys.argv = [sys.argv[1], "run"]
    runpy.run_path(sys.argv[0], run_name='__main__')
