# ETF Portfolio Monitor

A local, monthly ASX ETF review for a Raspberry Pi 400. An unprivileged user timer starts a short Python program once daily. It usually does no network work. There is no resident monitor, broker connection, order entry or automatic trading.

**Start with the example.** It is a fictional policy, with no actual holdings. The default comparison is hypothetical, the trend rule is off and the only output is local. All percentages and costs are examples. Check any review independently.

## Install

Target environment is Raspberry Pi OS 64-bit with systemd, a regular user, a correct system clock, current CA certificates and tzdata. Use the system Python 3.11+ with sqlite3, ssl, tomllib, zipapp and zlib. No pip, virtual environment, container, GUI or scientific libraries. Only tested on Linux x86-64. There is no ARM32 support claim.

From the extracted directory or repository, run as your ordinary Pi account. The two installation steps let you edit settings before enabling any schedule.

```sh
./install.sh --files-only
nano ~/.config/etf-monitor/portfolio.toml
~/.local/bin/etf-monitor check
~/.local/bin/etf-monitor run
~/.local/bin/etf-monitor status
./install.sh
systemctl --user list-timers etf-monitor.timer
```

If extraction loses executable permissions, use `chmod +x install.sh`. The first run contacts Yahoo for the configured symbols. The installer checks the config, builds one compressed executable and installs two user units. Rerunning preserves an existing configuration and history. A standard install enables the timer. `--files-only` never calls systemctl.

The timer runs at **19:30 Australia/Sydney** with a five-minute accuracy window. `Persistent=true` requests a catch-up when the timer next starts after a missed time. For unattended operation, check `loginctl show-user "$USER" -p Linger`. If it says no, the user manager may stop on logout. To allow it to run from boot, use `loginctl enable-linger "$USER"` if permitted by the local administrator. This affects all your user services. The installer leaves that account setting alone. Keep the Pi's clock synchronized.

## Change the portfolio

Edit **~/.config/etf-monitor/portfolio.toml**. Use [example.toml](example.toml) as a reference. Global settings belong *above* the first instrument table. Run `check` then `run` after an edit. No reinstall is needed.

* Repeat the block below for each instrument. Give each a unique uppercase ticker. Names are local labels. Weights are percentages and must total 100. Optional `trend` defaults to false for each sleeve.
* Set `fallback` to an unfiltered cash-like ETF you have verified, and `benchmark` to the passive comparator. Both must be listed, possibly with weight 0. For a single cash fund the two can be identical. A cash ETF can lose value.
* To simplify, remove a block and redistribute its weight. Update references and manual units at the same time. Keep a still-held position at weight 0 until you've accounted for it. The monitor cannot detect omitted assets.
* This release accepts Yahoo ASX ETF listings in AUD only. It checks symbol, instrument type, exchange, timezone and currency. It rejects unsupported providers, foreign quotes and unknown currencies. There is no implicit FX rate. An AUD listing can still have overseas currency exposure.
* `threshold` is absolute drift in percentage points (default 5, range 0.0001–100). `months` is the inclusive moving-average length (default 10, range 2–60). `paper` toggles the hypothetical comparison. `fee_bps` is an assumed one-way turnover charge in basis points (0–1000). `push` defaults to false.

```toml
[[instrument]]
ticker = "VAS.AX"
name = "Example equity sleeve"
provider = "yahoo"
currency = "AUD"
weight = 60
trend = true
```

### Manual drift

Without `[held]`, actual drift is unknown. For manual drift, append a **complete**, dated snapshot using confirmed units, including explicit zeros, and uninvested AUD. This fictional example matches the three tickers in the sample. Replace every value, including the date, before use.

```toml
[held]
as_of = 2026-05-29
cash = 100
units = { "VAS.AX" = 8, "VAF.AX" = 1, "AAA.AX" = 0 }
```

The snapshot must be dated on or before the valuation session and at most 45 calendar days old. Reconfirm it monthly and after trades, splits, distributions, deposits or withdrawals. A detected split since the snapshot blocks review. The monitor assumes balances remain unchanged and cannot verify them. Use actual distributions received in your cash or updated units. Manual values use units times the provider close, plus loose AUD as its own zero-target bucket. Each weight less its effective target is the drift. An asterisk marks a threshold hit. No balances are sent to quote providers.

### Timing and data quality

* The daily invocation first checks the last review, settings fingerprint and Sydney date. An unchanged successful review skips all requests until the next completed trading month. A config or snapshot edit can trigger a fresh valuation. A balance-only update reuses that month's recorded trend and paper model. Status always prints valuation dates. There is no daily price tracking.
* Sessions follow weekdays and the [ASX cash-market calendar](https://www.asx.com.au/markets/market-resources/trading-hours-calendar/cash-market-trading-hours/trading-calendar), including Easter, weekday ANZAC Day, June's second Monday and observed year-end holidays. The 2026 and 2027 schedules were checked. Other years use recurring rules. Review exchange notices each year. Add confirmed exceptional closures to `extra_closed = [YYYY-MM-DD]` using TOML dates. Unexpected openings or rule changes require a calendar update. The local safety cutoff is 19:00 even on early closes.
* A late run uses the latest completed trading month and the latest eligible closed session for valuation. Missed months are skipped, never backfilled as if alerts or decisions had happened earlier. The trend uses the last **N exact monthly closes** through that month. Below the arithmetic mean, the full sleeve weight moves to the configured fallback in the model. Equality stays active. Unfiltered sleeves keep their original targets.
* Each needed symbol gets one bounded public Yahoo Finance chart request for the required window, with up to two retries for transient failures. Tickers and IP address are visible to the provider. Only exact daily bars in Sydney time count. The monitor checks metadata, feed time, positive volume, close and adjusted close. It requires an update at or after 16:00 Sydney time on a final session (14:00 for shortened sessions) or a later feed date. Missing, stale, duplicate required bars, incomplete history or a bad snapshot block the entire review. No stale-value substitutions or partial pushes. Check `status` and the journal. A later invocation will retry without losing the previous review.
* Yahoo is an unofficial source with no finality guarantee. Access, adjustments and historical availability may change. Verify terms and important observations against issuer records. Adjusted close ratios approximate total returns with reinvested distributions and splits. No separate dividend credit is added. Errors in reported distributions, fund changes and later revisions can affect results. The app stores reviewed figures, without retroactively rewriting decisions.

### Paper comparison

When enabled, three hypothetical indices start at 100 in uninvested cash. The model uses fractional allocations. The passive index holds the benchmark and the cash proxy holds the fallback. The first allocation and each later target change or paper drift breach are recorded for the **first ASX session strictly after the observation date**. The next monthly review uses that session's close, if available, to apply the previously recorded decision. It never applies a new signal to returns already observed. Between observations the prior holdings carry forward. Missing required execution bars block the update.

Market movement uses within-request adjusted close ratios. Each side of hypothetical turnover pays the configured fee, deducted proportionally from the planned allocation. Initial entry costs also apply to both references. The indices have no terminal liquidation charge. Fund costs already reflected in prices remain embedded. The comparison omits personal taxes, franking, FX conversion, exact brokerage, spreads beyond the assumption, market impact and whole-unit constraints. It is a forward illustration, with no claim of outperformance.

## Alerts and local records

```sh
~/.local/bin/etf-monitor status
~/.local/bin/etf-monitor history
~/.local/bin/etf-monitor history --detail
systemctl --user status etf-monitor.timer
journalctl --user -u etf-monitor.service -n 30 --no-pager
```

Reviews are triggered by a trend state change (including an initially filtered sleeve), a changed allocation, a new or changed manual breach set/direction, or a new paper rebalance when there is no manual snapshot. An unchanged manual breach does not repeat. A return within the band rearms the next breach. A static setup without paper or manual holdings has no drift signal.

**Optional iPhone notifications.** Set up a private, access-controlled topic on an HTTPS ntfy server of your choice. Restrict read and publish access separately and subscribe to that topic in the ntfy iOS app. A secret topic name alone is insufficient. Check the server's iOS delivery configuration and privacy policy. See [ntfy authentication](https://docs.ntfy.sh/publish/#authentication) and [server settings](https://docs.ntfy.sh/config/).

```sh
umask 077
touch ~/.config/etf-monitor/ntfy.toml
chmod 600 ~/.config/etf-monitor/ntfy.toml
nano ~/.config/etf-monitor/ntfy.toml
```

Enter the following with your private HTTPS topic URL and a publish token. This file must be owned by you, without group or world permissions. Keep it outside the repository.

```toml
url = "https://your-server.invalid/your-private-topic"
token = "REPLACE_WITH_PUBLISH_TOKEN"
```

Only `~/.local/bin/etf-monitor test-alert --send` requests an explicit test. After verifying delivery, set `push = true` at the top of the portfolio config to enable future review alerts. The fixed review text is “ETF review available. Check local status. No orders placed.” No tickers, holdings, balances, target weights or personal details are included. Server acceptance cannot verify phone delivery. Redirects are refused. A failed or uncertain POST leaves a local review marked unconfirmed. To avoid duplicates, the decision is committed **before** sending. A crash can therefore miss a push. Inspect local history and use a test after repairing connectivity. No automatic replays.

## Updates, retention and recovery

* Configuration and the optional secret live under `~/.config/etf-monitor/`. A single-writer lock and SQLite database live under `~/.local/state/etf-monitor/`. Protect both directories and backups. Local history includes weights, signals, model indices, dates and policy revisions. The last 240 successful reviews, including edits, and the latest failure are retained. The database reuses freed pages. There is no persistent raw quote dataset. Archive history before it rolls off.
* When idle, back up both directories privately before upgrades. Pull with `git pull --ff-only` or unpack a fresh release, run `/usr/bin/python3 -m unittest -v`, then rerun `./install.sh`. The installer preserves settings and state. Allocation, rule, comparison, calendar or fee changes start a new paper baseline and retain prior records. Names, push and manual changes preserve the baseline. For a deliberate restart, add or increment the top-level `series = 2` integer. Use this for gaps over five years or irrecoverable missing paper execution history.
* On data errors, check time, coverage, connection, holdings and provider status. Correct the cause and rerun `~/.local/bin/etf-monitor run`. The next timer activation also retries. `systemctl --user start etf-monitor.service` exercises the unit directly. A completed oneshot normally becomes inactive.
* If the user bus is unavailable, run from a regular logged-in session with systemd user support. For unknown database versions or corruption, stop the timer, preserve the entire state directory and restore a compatible backup or update the program. Unsupported schemas are refused. To start over, move the old directory aside while the service is stopped. Starting over discards duplicate protection for earlier reviews.
* Uninstall with `./install.sh uninstall`. This removes the program and units while preserving settings and history. Use `./install.sh --remove-files` only for a files-only install. If you enabled linger solely for this program, decide whether to disable it separately.

## Verification and footprint

Run `/usr/bin/python3 -m unittest -v` as a normal user. The offline suite uses fixed bars, mock HTTP, temporary homes and a recording substitute for systemctl. It installs twice, checks the units with systemd-analyze where available, launches the installed archive with synthetic responses, verifies a no-network restart and uninstalls. The live user manager, boot persistence, ARM hardware, iOS delivery and real holdings were not tested.

For an optional benchmark run `/usr/bin/python3 -IS tests/measure.py --public-quotes`. This installs into a temporary home, enables the 10-month rule for the first example ETF and requests public quotes. It does not use personal configuration or send notifications.

| Cloud measurement | Elapsed | Peak process RSS |
| --- | ---: | ---: |
| First installed run, empty database, three public symbols | 3.86 s | 22,124 KiB |
| Ten fresh invocations, same review, no requests | 45.3 ms median | 14,848 KiB maximum |

Measured on Debian 13 x86-64, AMD EPYC 9V45, Python 3.13.5. Cold means empty application state, without flushing OS caches. Timing includes process launch and network time. The compressed executable was 10,647 bytes and the initial database 12,288 bytes. Program, units, sample configuration, lock and initial state totaled 24,487 bytes (36 KiB allocated file blocks). This excludes system Python, the source checkout, directories, temporary files, systemd journals and future history growth. Pi performance and network latency will differ.

## Origin

Independent standard-library implementation inspired by the ETF component of Carrybot (MIT), especially its month-end average rule and fallback allocation. No Carrybot code, account settings or trading components are included. See [LICENSE](LICENSE).
