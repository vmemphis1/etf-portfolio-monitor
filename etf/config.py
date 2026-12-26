"""Validate the entire allocation before doing any network I/O."""
import hashlib
import json
import math
import re
import tomllib
from datetime import date


class Invalid(ValueError):
    pass


def require(ok, message):
    if not ok:
        raise Invalid(message)


def number(value, limit=1e15):
    return type(value) in (int, float) and 0 <= value <= limit and math.isfinite(value)


def read(path):
    try:
        with path.open('rb') as f:
            return tomllib.load(f)
    except (ValueError, OSError):
        raise Invalid('Cannot read ' + path.name + ' or invalid TOML') from None


def fingerprint(obj):
    data = json.dumps(obj, default=str, sort_keys=True, allow_nan=False)
    return hashlib.sha256(data.encode()).hexdigest()


def load(path):
    cfg = read(path)
    defaults = dict(months=10, threshold=5, paper=False, fee_bps=0, push=False, extra_closed=[], series=1)
    require(not cfg.keys() - defaults.keys() - {'instrument', 'fallback', 'benchmark', 'held'},
            'Unknown portfolio setting')
    cfg = defaults | cfg
    require(type(cfg['months']) is int and 2 <= cfg['months'] <= 60, 'months must be 2..60')
    require(number(cfg['threshold'], 100) and cfg['threshold'] >= 0.0001, 'Invalid threshold')
    require(type(cfg['series']) is int and cfg['series'] >= 1, 'series must be a positive integer')
    require(number(cfg['fee_bps'], 1000), 'Invalid fee_bps')
    require(all(type(cfg[k]) is bool for k in ('paper', 'push')), 'Invalid switch')
    require(isinstance(cfg['extra_closed'], list)
            and all(type(d) is date for d in cfg['extra_closed']), 'Use TOML dates for closures')
    rows = cfg.pop('instrument', None)
    require(isinstance(rows, list) and rows, 'Expected [[instrument]] entries')
    assets = {}
    fields = {'name', 'ticker', 'currency', 'weight', 'provider'}
    for row in rows:
        require(isinstance(row, dict) and fields <= row.keys() <= fields | {'trend'},
                'Missing or unknown instrument setting')
        t = row['ticker']
        require(isinstance(t, str) and re.fullmatch(r'[A-Z0-9]{2,12}\.AX', t)
                and t not in assets, 'Expected unique ASX tickers ending in .AX')
        require(row['currency'] == 'AUD' and row['provider'] == 'yahoo',
                'Only Yahoo ASX in AUD is supported. No FX conversion available')
        require(isinstance(row['name'], str) and row['name'].strip()
                and row['name'].isprintable(), 'Invalid instrument name')
        require(number(row['weight'], 100) and type(row.setdefault('trend', False)) is bool,
                'Invalid weight or trend')
        require(not row['trend'] or row['weight'] > 0, 'Zero-weight trends are meaningless')
        assets[t] = row
    require(abs(math.fsum(r['weight'] for r in rows) - 100) < 1e-8, 'Weights must total 100%')
    for key in ('fallback', 'benchmark'):
        require(isinstance(cfg.get(key), str) and cfg[key] in assets,
                key + ' must be a configured instrument')
    require(not assets[cfg['fallback']]['trend'], 'Fallback must be unfiltered')
    if 'held' in cfg:
        h = cfg['held']
        require(isinstance(h, dict) and h.keys() == {'as_of', 'cash', 'units'}
                and type(h['as_of']) is date and number(h['cash'])
                and isinstance(h['units'], dict) and h['units'].keys() == assets.keys()
                and all(number(n) for n in h['units'].values())
                and (h['cash'] or any(h['units'].values())),
                'Expected dated nonempty holdings, cash and explicit units for every ticker')
    return cfg | {'assets': assets}


def policy(cfg):
    # Display names, notifications and manual balances do not reset paper results.
    return {k: v for k, v in cfg.items() if k not in ('held', 'push', 'assets')} | {
        'extra_closed': [str(d) for d in cfg['extra_closed']],  # saved as JSON
        'assets': {t: [r['weight'], r['trend']] for t, r in cfg['assets'].items()}}
