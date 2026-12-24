"""Run only in a temporary HOME, with a recording stand-in for systemctl."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipIf(os.getuid() == 0, "Installer requires a non-root user")
class Install(unittest.TestCase):
    def test_installed_application(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            unit = home/'.config/systemd/user'
            cfg = home/'.config/etf-monitor/portfolio.toml'
            app = home/'.local/bin/etf-monitor'
            stub = home/'systemctl'
            stub.write_text('#!/bin/sh\necho "$@" >> "$HOME/calls"\n')
            stub.chmod(0o700)
            env = dict(HOME=tmp, PATH=f"{tmp}:/usr/bin:/bin", XDG_RUNTIME_DIR=tmp,
                       https_proxy='http://127.0.0.1:1')

            def run(*args):
                result = subprocess.run(args, env=env, cwd=tmp, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                return result.stdout

            install = ROOT/'install.sh'
            run(install)
            sample = cfg.read_text().replace('trend = false', 'trend = true')
            cfg.write_text(sample)
            run(install)
            self.assertEqual(cfg.read_text(), sample)
            self.assertEqual(cfg.stat().st_mode & 0o777, 0o600)
            self.assertIn('Valid allocation', run(app, 'check'))
            self.assertIn('No completed', run(app, 'status'))
            if shutil.which('systemd-analyze'):
                run('systemd-analyze', '--user', 'verify', unit/'etf-monitor.service',
                    unit/'etf-monitor.timer')
                run('systemd-analyze', 'calendar', '*-*-* 19:30:00 Australia/Sydney')
            # Exercise the installed archive with synthetic HTTP in an isolated interpreter.
            run('/usr/bin/python3', '-IS', ROOT/'tests/smoke.py', app)
            self.assertIn('no requests', run(app, 'run'))
            self.assertIn('MA ', run(app, 'status'))
            self.assertEqual(run(app, 'history').count('Month end'), 1)
            run(install, 'uninstall')
            self.assertFalse(app.exists())
            self.assertFalse((unit/'etf-monitor.timer').exists())
            self.assertTrue((home/'.local/state/etf-monitor/reviews.sqlite').exists())
            self.assertEqual(cfg.read_text(), sample)
            calls = (home/'calls').read_text()
            self.assertIn('--user enable --now etf-monitor.timer', calls)
            self.assertIn('--user disable --now etf-monitor.timer', calls)
