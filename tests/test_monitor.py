import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from etf import market, model, notify
from etf.__main__ import main, state, latest
from etf.calendar import SYD, completed, session
from etf.config import load, Invalid

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = (ROOT/'example.toml').read_text()
TREND = SAMPLE.replace('trend = false', 'trend = true').replace('months = 10', 'months = 3')
HELD = """
[held]
as_of = 2026-05-29
cash = 100
units = { "VAS.AX" = 8, "VAF.AX" = 1, "AAA.AX" = 0 }
"""
END = date(2026, 5, 29)
NOW = datetime(2026, 5, 29, 20, tzinfo=SYD)
NEXT = datetime(2026, 6, 30, 20, tzinfo=SYD)
T = 'VAS.AX'


def fake(t, dates, since, now):
    # May adjusted close falls below its trailing average while raw stays flat.
    return {d: (100, 80 if d == END and t == T else 100) for d in dates}


def chart():
    return {'error': None, 'result': [{
        'meta': dict(currency='AUD', symbol=T, exchangeName='ASX', instrumentType='ETF',
                     exchangeTimezoneName='Australia/Sydney', dataGranularity='1d',
                     regularMarketTime=market.stamp(END)+16*3600),
        'timestamp': [market.stamp(END)+10*3600],
        'indicators': {'quote': [{'close': [110], 'volume': [10]}],
                       'adjclose': [{'adjclose': [90]}]}
    }]}


class Market(unittest.TestCase):
    def test_sydney_boundaries_and_holidays(self):
        self.assertEqual(completed(NOW, []), (END, END))
        self.assertEqual(completed(NOW.replace(hour=18), [])[1], date(2026, 4, 30))
        self.assertEqual(completed(NOW.astimezone(timezone.utc), [])[1], END)
        self.assertEqual(completed(NOW.replace(day=31), [])[1], END)
        self.assertEqual(completed(NOW, [END])[1], date(2026, 5, 28))
        for d, expected in [('2026-04-06','2026-04-02'), ('2027-04-26','2027-04-26'),
                            ('2027-12-28','2027-12-24'), ('2026-06-08','2026-06-05'),
                            ('2026-12-31','2026-12-31'), ('2026-01-26','2026-01-23')]:
            self.assertEqual(str(session(date.fromisoformat(d), [])), expected)

    def test_prices_and_sydney_day(self):
        data = chart()
        data['result'][0]['timestamp'][0] -= 3600
        with patch.object(market, 'fetch', return_value=data):
            self.assertEqual(market.quotes(T, {END}, None, NOW)[END], (110, 90))

    def test_bad_metadata_or_missing_bar(self):
        for field, value in [('currency','USD'), ('currency', None), ('exchangeName','NYSE'),
                             ('regularMarketTime', market.stamp(END)+14*3600),
                             ('regularMarketTime', market.stamp(END)-3600),
                             ('instrumentType','EQUITY'), ('symbol','FAKE.AX')]:
            data = chart()
            data['result'][0]['meta'][field] = value
            with self.subTest(field=field), patch.object(market, 'fetch', return_value=data):
                self.assertRaises(Invalid, market.quotes, T, {END}, None, NOW)
        for v in (None, -10, 0, float('nan'), float('inf')):
            data = chart()
            data['result'][0]['indicators']['adjclose'][0]['adjclose'][0] = v
            with patch.object(market, 'fetch', return_value=data):
                self.assertRaises(Invalid, market.quotes, T, {END}, None, NOW)
        with patch.object(market, 'fetch', return_value=chart()):
            self.assertRaises(Invalid, market.quotes, T, {END, date(2026, 4, 30)}, None, NOW)

    def test_split_after_manual_snapshot(self):
        data = chart()
        data['result'][0]['events'] = {'splits': {'event': {'date': market.stamp(END)}}}
        with patch.object(market, 'fetch', return_value=data):
            self.assertRaises(Invalid, market.quotes, T, {END}, date(2026, 5, 1), NOW)

    @patch('etf.market.time.sleep')
    def test_retries(self, sleep):
        response = io.BytesIO(json.dumps({'chart': chart()}).encode())
        with patch.object(market, 'urlopen', side_effect=[TimeoutError(), response]) as op:
            self.assertEqual(market.fetch(T, END, END), chart())
            self.assertEqual(op.call_count, 2)
        with patch.object(market, 'urlopen', side_effect=TimeoutError()) as op:
            self.assertRaises(Invalid, market.fetch, T, END, END)
            self.assertEqual(op.call_count, 3)
        with patch.object(market, 'urlopen', side_effect=HTTPError('x',404,'x',{},None)) as op:
            self.assertRaises(Invalid, market.fetch, T, END, END)
            self.assertEqual(op.call_count, 1)


class Review(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        env = patch.dict(os.environ, HOME=tmp.name)
        env.start()
        self.addCleanup(env.stop)
        self.folder = self.home/'.local/state/etf-monitor'
        self.path = self.home/'.config/etf-monitor/portfolio.toml'
        self.path.parent.mkdir(parents=True)
        self.path.write_text(SAMPLE)
        self.secret = self.path.with_name('ntfy.toml')
        self.secret.write_text('url="https://private.invalid/secret"\ntoken="tk_private"')
        self.secret.chmod(0o600)
        old = os.umask(0o077)
        self.addCleanup(os.umask, old)

    def cli(self, *args, now=NOW, expect=0):
        stream = io.StringIO()
        with redirect_stdout(stream), redirect_stderr(stream):
            code = main(list(args), now)
        self.assertEqual(code, expect, stream.getvalue())
        return stream.getvalue()

    def last(self):
        with state(self.folder) as db:
            return latest(db)

    def test_strict_validation(self):
        for old, new in [('weight = 60','weight = 61'), ('weight = 30','weight = nan'),
                         ('VAS.AX','VAF.AX'), ('AUD','USD'), ('yahoo','other'),
                         ('AAA.AX','???'), ('months = 10','months = true'),
                         ('threshold = 5.0','threshold = 0'), ('trend = false','trnd = false'),
                         ('fallback = "AAA.AX"', 'fallback = "QQQ.AX"')]:
            self.path.write_text(SAMPLE.replace(old, new))
            with self.subTest(new=new):
                self.assertRaises(Invalid, load, self.path)
        for bad in [TREND.replace('fallback = "AAA.AX"', 'fallback = "VAS.AX"'),
                    SAMPLE+HELD.replace('8,','-8,'), SAMPLE+HELD.replace('"VAS.AX"','"XXX.AX"')]:
            self.path.write_text(bad)
            self.assertRaises(Invalid, load, self.path)

    def test_arbitrary_counts(self):
        for n in [1, 2, 7, 101]:
            rows = ['fallback="X0.AX"', 'benchmark="X0.AX"']
            for i in range(n):
                rows += ['[[instrument]]', f'ticker="X{i}.AX"', 'name="Test"',
                         'currency="AUD"', 'provider="yahoo"', f'weight={100/n}']
            self.path.write_text('\n'.join(rows))
            r = model.evaluate(load(self.path), END, END, NOW, None, fake)
            self.assertEqual(len(r['target']), n)
            self.assertAlmostEqual(sum(r['target'].values()), 100)
            self.assertFalse(r['manual'])

    def test_static_manual_cash_and_same_month_snapshot(self):
        self.path.write_text(SAMPLE+HELD)
        with patch.object(market, 'quotes', side_effect=fake) as op:
            self.cli('run')
            self.assertEqual(op.call_count, 3)
            self.assertEqual(op.call_args.args[1], {END})
            r = self.last()
            self.assertEqual(r['manual'][T], 80)
            self.assertEqual(r['manual']['AUD'], 10)
            self.assertEqual(r['breaches'][T], 'above')
            self.assertEqual(r['review'], ['manual drift'])
            self.path.write_text(SAMPLE+HELD.replace('8,', '9,'))
            self.cli('run')
            self.assertEqual(self.last()['review'], [])
            self.assertEqual(self.last()['paper'], r['paper'])
            self.assertIn('Manual snapshot', self.cli('status'))
            self.assertIn('manual drift', self.cli('history', '--detail'))
        self.assertEqual(model.breaches({'A': 35}, {'A': 30}, 5), {'A':'above'})

    def test_stale_and_future_snapshot(self):
        with patch.object(market, 'quotes') as op:
            for d in ['2026-06-01','2026-01-01']:
                self.path.write_text(SAMPLE+HELD.replace('2026-05-29', d))
                self.cli('run', expect=1)
            op.assert_not_called()

    def test_trend_catchup_restart_and_no_lookahead(self):
        self.path.write_text(TREND)
        later = datetime(2026, 6, 4, 20, tzinfo=SYD)
        with patch.object(market, 'quotes', side_effect=fake) as op:
            self.cli('run', now=later)
            r = self.last()
            self.assertEqual(r['month'], '2026-05-29')
            self.assertEqual(r['as_of'], '2026-06-04')
            self.assertEqual(r['paper']['next'], '2026-06-05')
            self.assertEqual(r['target']['AAA.AX'], 70)
            self.assertEqual(r['review'], ['trend'])
            self.assertAlmostEqual(r['signals'][T]['average'], 280/3)
            self.assertIn('no requests', self.cli('run', now=later))
            self.assertEqual(op.call_count, 3)
            self.cli('run', now=NEXT)
            r = self.last()
            self.assertEqual(r['target'][T], 60)
            self.assertEqual(r['paper']['buckets'][T], 0)
            self.assertAlmostEqual(r['paper']['model'], 99.9)
            self.assertAlmostEqual(r['paper']['passive'], 99.9)
            self.assertEqual(r['paper']['next'], '2026-07-01')

    def test_paper_dividends_and_reference(self):
        def rising(t, dates, since, now):
            return {d: (100, 120 if d == NEXT.date() and t == T else 100) for d in dates}
        with patch.object(market, 'quotes', side_effect=rising):
            self.cli('run')
            self.cli('run', now=NEXT)
            p = self.last()['paper']
            self.assertAlmostEqual(p['model'], 99.9*1.12)
            self.assertAlmostEqual(p['passive'], 99.9*1.2)
            self.assertAlmostEqual(p['cash'], 99.9)

    def paper_after_snapshot(self, pending):
        prices = {date(2026, 12, 15): 110, date(2026, 12, 31): 121}

        def quotes(t, dates, since, now):
            levels = prices.copy()
            if pending and t == T:
                levels.update({date(2026, 11, 2): 50, date(2026, 12, 1): 120})
            return {d: (levels.get(d, 100),)*2 for d in dates}

        cfg = SAMPLE.replace('fee_bps = 10', 'fee_bps = 0') + HELD
        self.path.write_text(cfg.replace('2026-05-29', '2026-10-30'))
        with patch.object(market, 'quotes', side_effect=quotes) as fetch:
            self.cli('run', now=datetime(2026, 10, 30, 20, tzinfo=SYD))
            self.cli('run', now=datetime(2026, 11, 30, 20, tzinfo=SYD))
            november = self.last()['paper']
            self.assertEqual(november['next'], '2026-12-01' if pending else None)
            self.path.write_text(cfg.replace('2026-05-29', '2026-12-15'))
            self.cli('run', now=datetime(2026, 12, 15, 20, tzinfo=SYD))
            refreshed = self.last()
            self.assertEqual(refreshed['as_of'], '2026-12-15')
            self.assertEqual(refreshed['paper_date'], '2026-11-30')
            self.assertEqual(refreshed['paper'], november)
            self.cli('run', now=datetime(2026, 12, 31, 20, tzinfo=SYD))
            self.assertEqual(self.last()['paper_date'], '2026-12-31')
            return self.last()['paper'], fetch.call_args.args[1]

    @patch('etf.market.quotes', side_effect=fake)
    def test_extra_closure_is_saved_and_reviewed_once(self, quotes):
        self.path.write_text('extra_closed = [2026-05-28]\n'+TREND)
        self.cli('run')
        self.assertEqual(self.last()['policy']['extra_closed'], ['2026-05-28'])
        self.assertIn('no requests', self.cli('run'))
        self.assertNotIn('Historical only', self.cli('status'))

    def test_snapshot_preserves_full_paper_return(self):
        paper, dates = self.paper_after_snapshot(pending=False)
        for index in ('model', 'passive', 'cash'):
            self.assertAlmostEqual(paper[index], 121)
        self.assertEqual(dates, {date(2026, 11, 30), date(2026, 12, 31)})

    def test_snapshot_after_pending_rebalance_preserves_both_intervals(self):
        paper, dates = self.paper_after_snapshot(pending=True)
        # At Dec 1, the first bucket has grown from 60 to 144. Rebalance
        # the resulting 184 at the Dec 1 prices before applying later returns.
        self.assertAlmostEqual(paper['model'], 184 * (0.6 * 121/120 + 0.4 * 121/100))
        self.assertAlmostEqual(paper['passive'], 242)
        self.assertAlmostEqual(paper['cash'], 121)
        self.assertEqual(dates, {date(2026, 11, 30), date(2026, 12, 1), date(2026, 12, 31)})

    def test_reallocation_keeps_history(self):
        with patch.object(market, 'quotes', side_effect=fake):
            self.cli('run')
            old = self.last()
            self.path.write_text(SAMPLE.replace('weight = 60','weight = 50').replace(
                'weight = 30','weight = 40'))
            self.cli('run')
            self.assertNotEqual(self.last()['series'], old['series'])
            self.assertIn('allocation updated', self.last()['review'])
            detail = self.cli('history', '--detail')
            self.assertIn('60.00%', detail)
            self.assertIn('50.00%', detail)

    def test_failed_close_retry_and_lock(self):
        self.path.write_text(TREND.replace('push = false','push = true'))
        with patch.object(notify, 'send') as send:
            with patch.object(market, 'quotes', side_effect=Invalid('missing close')):
                self.cli('run', expect=1)
                self.assertIsNone(self.last())
                self.assertIn('last run failed', self.cli('status'))
                send.assert_not_called()
            with patch.object(market, 'quotes', side_effect=fake):
                self.cli('run')
                self.cli('run')
                send.assert_called_once()
                self.assertNotIn('failed', self.cli('status'))
        with state(self.folder):
            self.assertIn('progress', self.cli('run', expect=1))

    def test_bound_and_schema_migration_guard(self):
        with patch.object(market, 'quotes', side_effect=fake):
            self.cli('run')
            with state(self.folder) as db:
                row = json.dumps(latest(db))
                with db:
                    db.executemany('INSERT INTO reviews(data) VALUES(?)', [(row,)] * 239)
            self.path.write_text('series=2\n'+SAMPLE)
            self.cli('run')
            self.assertEqual(self.cli('history').count('Month end'), 240)
            self.assertEqual(self.last()['policy']['series'], 2)

    def test_remove_instrument_and_restore_without_rewriting_history(self):
        with patch.object(market, 'quotes', side_effect=fake):
            self.cli('run')
            left, rest = SAMPLE.split('[[instrument]]', 1)
            shares, bonds, cash = rest.split('[[instrument]]')
            self.path.write_text(left + '[[instrument]]' + shares.replace('weight = 60','weight = 90')
                                 + '[[instrument]]' + cash)
            self.cli('run')
            self.assertNotIn('VAF.AX', self.last()['target'])
            self.path.write_text(SAMPLE)
            self.cli('run')
            self.assertIn('VAF.AX', self.last()['target'])
            self.assertEqual(self.cli('history').count('Month end'), 3)

    def test_no_paper_means_no_implied_holdings(self):
        self.path.write_text(SAMPLE.replace('paper = true', 'paper = false'))
        with patch.object(market, 'quotes', side_effect=fake):
            self.cli('run')
            r = self.last()
            self.assertNotIn('paper', r)
            self.assertFalse(r['manual'])
            self.assertFalse(r['review'])
            self.assertIn('Actual drift unknown', self.cli('status'))

    def test_missed_month_does_not_invent_decision(self):
        self.path.write_text(TREND)
        late = datetime(2026, 8, 31, 20, tzinfo=SYD)
        with patch.object(market, 'quotes', side_effect=fake):
            self.cli('run')
            self.cli('run', now=late)
            self.assertEqual(self.cli('history', now=late).count('Month end'), 2)
            self.assertEqual(self.last()['paper']['buckets'][T], 0)
            self.assertEqual(self.last()['paper']['next'], '2026-09-01')

    def test_drift_rearms_after_resolution(self):
        self.path.write_text(SAMPLE+HELD)
        with patch.object(market, 'quotes', side_effect=fake):
            self.cli('run')
            balanced = HELD.replace('100', '0').replace('8,', '6,').replace(
                '"VAF.AX" = 1', '"VAF.AX" = 3').replace('"AAA.AX" = 0', '"AAA.AX" = 1')
            self.path.write_text(SAMPLE+balanced)
            self.cli('run')
            self.assertFalse(self.last()['review'])
            self.path.write_text(SAMPLE+HELD)
            self.cli('run')
            self.assertEqual(self.last()['review'], ['manual drift'])

    def test_schema_guard(self):
        self.cli('status')
        with state(self.folder) as db:
            db.execute('PRAGMA user_version=9')
        self.assertIn('Unsupported', self.cli('run', expect=1))

    @patch('etf.notify.build_opener')
    def test_push_redaction_and_failure(self, build):
        self.path.write_text(TREND.replace('push = false','push = true')+HELD)
        post = build.return_value.open
        post.side_effect = OSError('tk_private private.invalid')
        with patch.object(market, 'quotes', side_effect=fake):
            text = self.cli('run', expect=1) + self.cli('run') + self.cli('status')
        self.assertEqual(post.call_count, 1)
        request = post.call_args.args[0]
        self.assertEqual(request.get_header('Authorization'), 'Bearer tk_private')
        self.assertEqual(request.data, b'ETF review available. Check local status. No orders placed.')
        self.assertNotIn('tk_private', text+json.dumps(self.last()))
        self.assertNotIn('private.invalid', text)
        self.assertIn('unconfirmed', text)

    @patch('etf.notify.build_opener')
    def test_test_alert_requires_opt_in_and_private_file(self, build):
        self.cli('test-alert', expect=1)
        self.secret.chmod(0o644)
        self.cli('test-alert','--send', expect=1)
        self.secret.chmod(0o600)
        self.secret.write_text('url="http://host/topic"\ntoken="x"')
        self.cli('test-alert','--send', expect=1)
        build.assert_not_called()
        self.secret.write_text('url="https://host/topic"\ntoken="x"')
        build.return_value.open.return_value.__enter__.return_value.status = 200
        self.cli('test-alert','--send')
        build.return_value.open.assert_called_once()
