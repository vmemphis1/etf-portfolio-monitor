"""CLI and bounded, transactionally recorded monthly reviews."""
import argparse
import fcntl
import json
import os
import sqlite3
import sys
from contextlib import closing, contextmanager
from datetime import datetime, date
from pathlib import Path

from .calendar import completed, SYD
from .config import fingerprint, Invalid, load, policy, require


@contextmanager
def state(folder):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (folder/'lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Invalid('Another review is in progress') from None
        with closing(sqlite3.connect(folder/'reviews.sqlite')) as db:
            version = db.execute('PRAGMA user_version').fetchone()[0]
            require(version in (0, 1), 'Unsupported database version. Preserve state and update')
            if not version:
                db.executescript("""
                    BEGIN IMMEDIATE;
                    CREATE TABLE reviews(id INTEGER PRIMARY KEY, data TEXT NOT NULL);
                    CREATE TABLE problem(key INTEGER PRIMARY KEY, message TEXT NOT NULL);
                    PRAGMA user_version=1;
                    COMMIT;
                """)
            yield db


def latest(db):
    row = db.execute('SELECT data FROM reviews ORDER BY id DESC LIMIT 1').fetchone()
    return json.loads(row[0]) if row else None


def summary(r, detail=False):
    reasons = ', '.join(r['review']) or 'none'
    print(f"Month end {r['month']} | valued {r['as_of']} | review: {reasons} | {r['delivery']}")
    if not detail:
        return
    print(f"Observed {r['observed']} | policy {r['series'][:10]} | threshold {r['policy']['threshold']} pp")
    for t, w in r['target'].items():
        s = r['signals'].get(t)
        trend = ''
        if s:
            trend = f" | adjusted {s['level']:.4f} vs MA {s['average']:.4f} " + (
                'active' if s['active'] else 'redirected')
        print(f"  {t:12s} {r['names'][t]} | base {r['policy']['assets'][t][0]:.2f}%"
              f" | target {w:.2f}%{trend}")
    if r['manual']:
        print(f"Manual snapshot {r['held_date']} | weight and drift")
        for t, w in r['manual'].items():
            flag = ' *' if t in r['breaches'] else ''
            print(f"  {t:12s} {w:6.2f}% {w-r['target'].get(t,0):+7.2f} pp{flag}")
    else:
        print('No manual holdings. Actual drift unknown.')
    if 'paper' in r:
        p = r['paper']
        print(f"Hypothetical indices at {r['paper_date']} (base 100) | model {p['model']:.3f}"
              f" | passive {r['policy']['benchmark']} {p['passive']:.3f}"
              f" | cash proxy {r['policy']['fallback']} {p['cash']:.3f}")
        for t, weight in p['weights'].items():
            print(f"  {t:12s} paper {weight:6.2f}% {weight-r['target'][t]:+7.2f} pp")
        if p['next']:
            print('Pending hypothetical allocation for', p['next'])
    print('For review only. No orders placed.')


def review(db, path, now):
    cfg = load(path)
    last, end = completed(now, cfg['extra_closed'])
    prior = latest(db)
    series = fingerprint(policy(cfg))
    revision = fingerprint(cfg)
    if prior:
        require(last >= date.fromisoformat(prior['as_of'])
                and end >= date.fromisoformat(prior['month'])
                and now >= datetime.fromisoformat(prior['observed']), 'Check system clock or calendar')
    if prior and prior['month'] == str(end) and prior['revision'] == revision:
        if cfg.get('held'):
            require((last-cfg['held']['as_of']).days <= 45, 'Refresh the dated holdings snapshot')
        if db.execute('SELECT 1 FROM problem').fetchone():
            with db:
                db.execute('DELETE FROM problem')
        print('Already reviewed', end, '| no requests')
        return
    from .market import quotes
    from .model import evaluate, reason
    continuous = prior if prior and prior['series'] == series else None
    result = evaluate(cfg, last, end, now, continuous, quotes)
    reasons = reason(result, prior)
    if prior and prior['target'] != result['target'] and not continuous:
        reasons.append('allocation updated')
    push = bool(reasons and cfg['push'])
    result.update(series=series, revision=revision, policy=policy(cfg), review=reasons,
                  names={k:r['name'] for k,r in cfg['assets'].items()},
                  held_date=str(cfg.get('held', {}).get('as_of', '')),
                  delivery='push unconfirmed, see local review' if push else 'local')
    with db:
        db.execute('DELETE FROM problem')
        row = db.execute('INSERT INTO reviews(data) VALUES(?)',
                         (json.dumps(result, allow_nan=False),)).lastrowid
        db.execute('DELETE FROM reviews WHERE id <= ?', (row-240,))
    # Commit the decision before external I/O. Never replay an uncertain POST.
    summary(result)
    if push:
        from .notify import send
        send(path.with_name('ntfy.toml'))
        result['delivery'] = 'push accepted'
        with db:
            db.execute('UPDATE reviews SET data=? WHERE id=?', (json.dumps(result), row))
        print('Push accepted')


def main(argv=None, now=None):
    os.umask(0o077)
    parser = argparse.ArgumentParser(prog='etf-monitor')
    parser.add_argument('command', choices=['check', 'run', 'history', 'status', 'test-alert'])
    parser.add_argument('--send', action='store_true', help='Explicitly send a test notification')
    parser.add_argument('--detail', action='store_true', help='Expand history')
    args = parser.parse_args(argv)
    path = Path.home()/'.config/etf-monitor/portfolio.toml'
    folder = Path.home()/'.local/state/etf-monitor'
    now = now or datetime.now(SYD)
    try:
        if args.command == 'check':
            cfg = load(path)
            print('Valid allocation |', len(cfg['assets']), 'instruments |',
                  'manual snapshot' if 'held' in cfg else 'no manual holdings')
        elif args.command == 'test-alert':
            require(args.send, 'Use test-alert --send to opt in')
            from .notify import send
            send(path.with_name('ntfy.toml'), test=True)
            print('Test accepted')
        else:
            with state(folder) as db:
                if args.command == 'run':
                    try:
                        review(db, path, now)
                    except Invalid as exc:
                        with db:
                            db.execute('INSERT OR REPLACE INTO problem VALUES(1, ?)',
                                       (f'{now.isoformat(timespec="seconds")} {exc}',))
                        raise
                else:
                    issue = db.execute('SELECT message FROM problem').fetchone()
                    if issue:
                        print('Warning: last run failed |', issue[0], '| historical data only')
                    r = latest(db)
                    if not r:
                        print('No completed reviews')
                    elif args.command == 'history':
                        for row in db.execute('SELECT data FROM reviews ORDER BY id DESC'):
                            summary(json.loads(row[0]), args.detail)
                    else:
                        cfg = load(path)
                        last, end = completed(now, cfg['extra_closed'])
                        if (str(end) != r['month'] or r['revision'] != fingerprint(cfg)
                                or (cfg.get('held') and (last-cfg['held']['as_of']).days > 45)):
                            print('Historical only. Review due or snapshot needs updating.')
                        summary(r, True)
        return 0
    except Invalid as exc:
        print('Monitor:', exc, file=sys.stderr)
    except (OSError, sqlite3.Error, KeyError, ValueError, ArithmeticError, TypeError):
        print('Monitor: check file access, inputs and database integrity', file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
