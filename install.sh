#!/bin/sh
set -eu
umask 077
[ "$(id -u)" != 0 ] || { echo "Use a regular account, without sudo." >&2; exit 1; }
cd "$(dirname "$0")"
bin="$HOME/.local/bin"
units="$HOME/.config/systemd/user"
cfg="$HOME/.config/etf-monitor"
case "${1:-install}" in
  uninstall|--remove-files)
    if [ "$1" = uninstall ]; then
      if [ -e "$units/etf-monitor.timer" ]; then
        systemctl --user disable --now etf-monitor.timer
        systemctl --user stop etf-monitor.service
      fi
    fi
    rm -f "$bin/etf-monitor" "$units/etf-monitor.service" "$units/etf-monitor.timer"
    if [ "$1" = uninstall ]; then systemctl --user daemon-reload; fi
    echo "Retained settings and history."
    exit 0 ;;
  install|--files-only) ;;
  *) echo "Usage: ./install.sh [install|uninstall|--files-only|--remove-files]" >&2; exit 2 ;;
esac
/usr/bin/python3 -IS -c 'import sys, sqlite3, ssl, tomllib, zlib, zoneinfo; zoneinfo.ZoneInfo("Australia/Sydney"); assert sys.version_info >= (3,11)'
mkdir -p "$bin" "$units" "$cfg"
work=$(mktemp -d "$bin/.etf-build.XXXXXXXX")
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/app/etf"
cp etf/*.py "$work/app/etf/"
echo 'from etf.__main__ import main; raise SystemExit(main())' > "$work/app/__main__.py"
/usr/bin/python3 -IS -m zipapp "$work/app" -c -p '/usr/bin/python3 -IS' -o "$work/etf-monitor"
chmod 700 "$work/etf-monitor"
if [ ! -e "$cfg/portfolio.toml" ]; then
    (set -C; cat example.toml > "$cfg/portfolio.toml")
fi
"$work/etf-monitor" check
mv -f "$work/etf-monitor" "$bin/etf-monitor"
for unit in etf-monitor.service etf-monitor.timer; do
    install -m 600 "deploy/$unit" "$units/$unit"
done
if [ "${1:-install}" = install ]; then
    systemctl --user daemon-reload
    systemctl --user enable --now etf-monitor.timer
fi
echo "Edit $cfg/portfolio.toml then use $bin/etf-monitor run"
