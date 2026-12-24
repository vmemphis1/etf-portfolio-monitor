"""Prices and percentages only. No execution interface."""
from datetime import date
from math import fsum

from .calendar import DAY, previous, session, SYD
from .config import require


def weights(values):
    total = fsum(values.values())
    require(total > 0, 'Zero valuation')
    return {t: v*100/total for t, v in values.items()}


def breaches(actual, target, threshold):
    return {t: ('above' if v > target.get(t, 0) else 'below')
            for t, v in actual.items() if abs(v-target.get(t, 0)) >= threshold-1e-10}


def paper(cfg, bars, last, target, prior, observed):
    # Carry each bucket by the same-response adjusted-close ratio. Only a
    # previously recorded decision can affect the interval being evaluated.
    ref, cash = cfg['benchmark'], cfg['fallback']
    fee = cfg['fee_bps'] / 10000

    def ratio(t, start, end):
        return bars[t][end][1] / bars[t][start][1]

    if prior is None:
        # All series start in uninvested cash pending the next session.
        values = dict.fromkeys(target, 0)
        passive = reserve = 100
        pending = target
        actual = {}
        cost = 0
    else:
        # A manual snapshot can advance as_of without revaluing paper buckets.
        anchor = date.fromisoformat(prior['paper_date'])
        p = prior['paper']
        values = p['buckets']
        due = p['next']
        first = not any(values.values())
        start = date.fromisoformat(due) if first else anchor
        passive = p['passive'] * ratio(ref, start, last) * (1-fee if first else 1)
        reserve = p['cash'] * ratio(cash, start, last) * (1-fee if first else 1)
        cost = 0
        if due:
            when = date.fromisoformat(due)
            before = {t: v*ratio(t, anchor, when) if v else 0 for t, v in values.items()}
            total = 100 if first else fsum(before.values())
            planned = {t: total*w/100 for t, w in p['pending'].items()}
            cost = fee*fsum(abs(v-before[t]) for t, v in planned.items())
            values = {t: v*(1-cost/total) for t, v in planned.items()}
            anchor = when
        values = {t: v*ratio(t, anchor, last) for t, v in values.items()}
        actual = weights(values)
        change = prior['target'] != target or breaches(actual, target, cfg['threshold'])
        pending = target if change else None
    return dict(model=fsum(values.values()) or 100, passive=passive, cash=reserve,
                buckets=values, weights=actual, cost=cost, pending=pending,
                next=str(session(observed+DAY, cfg['extra_closed'], 1)) if pending else None)


def evaluate(cfg, last, end, now, prior, get_quotes):
    """Prior is the most recent review with the same uninterrupted policy."""
    h = cfg.get('held')
    if h:
        require(0 <= (last-h['as_of']).days <= 45,
                'Holdings must be dated within 45 days of the valuation, never later')
    same_month = prior and prior['month'] == str(end)
    common = {last}
    if cfg['paper'] and prior and not same_month:
        p = prior['paper']
        if any(p['buckets'].values()):
            common.add(date.fromisoformat(prior['paper_date']))
        if p['next']:
            common.add(date.fromisoformat(p['next']))
        require(max(common) == last, 'Awaiting closed session for prior paper decision')
        require((last-min(common)).days <= 5*366, 'Paper gap exceeds five years. Start a new series')
    ends = [end]
    if not same_month and any(r['trend'] for r in cfg['assets'].values()):
        while len(ends) < cfg['months']:
            ends.append(previous(ends[-1], cfg['extra_closed']))
    bars, target, signals = {}, {}, {}
    for t, row in cfg['assets'].items():
        needed = common | set(ends) if row['trend'] and not same_month else common
        since = h['as_of'] if h and h['units'][t] else None
        bars[t] = get_quotes(t, needed, since, now)
        target[t] = row['weight']
        if row['trend']:
            if same_month:
                signals[t] = prior['signals'][t]
            else:
                levels = [bars[t][d][1] for d in ends]
                avg = fsum(levels)/len(levels)
                signals[t] = dict(level=levels[0], average=avg, active=levels[0] >= avg)
    for t, signal in signals.items():
        if not signal['active']:
            target[cfg['fallback']] += target[t]
            target[t] = 0
    actual = {}
    if h:
        actual = weights({t: u*bars[t][last][0] for t, u in h['units'].items()} | {'AUD': h['cash']})
    result = dict(month=str(end), as_of=str(last), target=target, signals=signals, manual=actual,
                  breaches=breaches(actual, target, cfg['threshold']),
                  observed=now.astimezone(SYD).isoformat(timespec='seconds'))
    if cfg['paper']:
        result['paper'] = prior['paper'] if same_month else paper(
            cfg, bars, last, target, prior, now.astimezone(SYD).date())
        result['paper_date'] = prior['paper_date'] if same_month else str(last)
    return result


def reason(new, old):
    reasons = []
    prev = old['signals'] if old else {}
    if any(s['active'] != prev.get(t, {'active': True})['active']
           for t, s in new['signals'].items()):
        reasons.append('trend')
    if new['breaches'] and (not old or new['breaches'] != old['breaches']
                            or new['target'] != old['target']):
        reasons.append('manual drift')
    if not new['manual'] and 'paper' in new and old and 'paper' in old:
        p = new['paper']
        if p['weights'] and p['pending'] and p['next'] != old['paper']['next']:
            reasons.append('paper allocation')
    return reasons
