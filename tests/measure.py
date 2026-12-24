"""Opt-in Linux measurement of the installed app with the public example only."""
import os
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def measure(home, env):
    app = str(home/'.local/bin/etf-monitor')
    start = time.perf_counter()
    pid = os.posix_spawn(app, [app, 'run'], env)
    _, exitstatus, usage = os.wait4(pid, 0)
    elapsed = time.perf_counter()-start
    if exitstatus:
        raise SystemExit('Measurement aborted, review failed')
    return elapsed*1000, usage.ru_maxrss


if __name__ == '__main__':
    if sys.argv[1:] != ['--public-quotes']:
        raise SystemExit('Pass --public-quotes to request the three example tickers from Yahoo')
    with tempfile.TemporaryDirectory() as temp:
        env = dict(os.environ, HOME=temp)
        home = Path(temp)
        subprocess.run([ROOT/'install.sh', '--files-only'], env=env, check=True)
        cfg = home/'.config/etf-monitor/portfolio.toml'
        cfg.write_text(cfg.read_text().replace('trend = false', 'trend = true'))
        cold = measure(home, env)
        warm = [measure(home, env) for _ in range(10)]
        print('Cold ms, peak KiB:', cold)
        print('Warm median ms, max peak KiB:', statistics.median(t for t,_ in warm),
              max(k for _,k in warm))
        files = [p for p in home.rglob('*') if p.is_file()]
        for p in files:
            print(p.relative_to(home), p.stat().st_size)
        print('Total file bytes:', sum(p.stat().st_size for p in files))
        print('Allocated file bytes:', sum(p.stat().st_blocks*512 for p in files))
