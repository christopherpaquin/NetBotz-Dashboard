#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat << 'EOF'
Usage: ./uninstall.sh [--purge-data] [--help]

Removes the service and program. Keeps your history, snapshots, and settings
unless you pass --purge-data.
EOF
}

purge=false
for arg in "$@"; do
  case "$arg" in
    --purge-data) purge=true ;;
    -h | --help)
      usage
      exit 0
      ;;
    *)
      usage >&2
      exit 2
      ;;
  esac
done

name=netbotz-dashboard
# Not set in some shells (cron, su), but systemctl --user needs it.
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$EUID}"
config_dir="${XDG_CONFIG_HOME:-$HOME/.config}/$name"
unit="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/$name.service"
data_dir=""
if [[ -r "$config_dir/config.env" ]]; then
  data_dir="$(sed -n 's/^DATA_DIR=//p' "$config_dir/config.env")"
  data_dir="${data_dir/#\~/$HOME}"
fi

systemctl --user disable --now "$name.service" 2> /dev/null || true
rm -f "$unit"
systemctl --user daemon-reload
rm -rf "$HOME/.local/lib/$name"

if $purge; then
  # Only remove what the dashboard created, in case DATA_DIR is shared.
  if [[ -n "$data_dir" && -d "$data_dir" ]]; then
    rm -f "$data_dir"/history.sqlite3{,-wal,-shm}
    rm -rf "$data_dir/snapshots"
    for unit_dir in "$data_dir"/devices/*/; do
      [[ -d "$unit_dir" ]] || continue
      rm -f "$unit_dir"history.sqlite3{,-wal,-shm}
      rm -rf "${unit_dir}snapshots"
      rmdir --ignore-fail-on-non-empty "$unit_dir"
    done
    [[ ! -d "$data_dir/devices" ]] || rmdir --ignore-fail-on-non-empty "$data_dir/devices"
    rmdir --ignore-fail-on-non-empty "$data_dir"
  fi
  rm -rf "$config_dir"
  echo "Removed the dashboard, its settings, and its data. The repo's .env and devices/ are still here."
else
  echo "Removed the dashboard. Kept settings in $config_dir and data in ${data_dir:-(unknown)}."
fi
