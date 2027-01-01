#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat << 'EOF'
Usage: ./install.sh [OPTION]

Installs or updates the NetBotz dashboard as a systemd user service. Needs no
root. Safe to run again: it redeploys with the current settings and restarts
the service.

  --add-device ID     Add another NetBotz. ID is a short name for files and web
                      addresses, such as server-room.
  --remove-device ID  Stop watching a NetBotz. Its history and page layout stay,
                      and come back if you add the same ID again.
  --set-password      Change the password of the dashboard's web page.
  --trust-new-certificate[=ID]
                      Accept the current certificate of the first NetBotz, or of
                      the one named. Only if you changed it yourself.
  --help
EOF
}

die() {
  echo "ERROR: $1" >&2
  exit "${2:-1}"
}

action=install
device=""
trust=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --add-device | --remove-device)
      [[ $# -ge 2 && "$action" == install ]] || {
        usage >&2
        exit 2
      }
      action="${1#--}"
      device="${2:-empty ID}"
      shift
      ;;
    --set-password) action=set-password ;;
    --trust-new-certificate) trust=main ;;
    --trust-new-certificate=*) trust="${1#*=}" ;;
    -h | --help)
      usage
      exit 0
      ;;
    *)
      usage >&2
      exit 2
      ;;
  esac
  shift
done
for id in "$device" "$trust"; do
  [[ -z "$id" || "$id" =~ ^[a-z0-9][a-z0-9-]{0,31}$ ]] ||
    die "an ID has 1 to 32 lower-case letters, digits, and dashes" 2
done
[[ "$device" != main && "$device" != overview ]] || die "$device is a reserved ID" 2

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
name=netbotz-dashboard
# Not set in some shells (cron, su), but systemctl --user needs it.
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$EUID}"
app_dir="$HOME/.local/lib/$name"
config_dir="${XDG_CONFIG_HOME:-$HOME/.config}/$name"
unit_dir="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
env_file="$repo/.env"

[[ $EUID -ne 0 ]] || die "run this as your normal user, not root" 2
for tool in python3 openssl systemctl; do
  command -v "$tool" > /dev/null || die "$tool is required" 3
done
python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' || die "Python 3.9 or newer is required" 3
systemctl --user show-environment > /dev/null 2>&1 || die "no systemd user session is available" 3

umask 077
mkdir -p "$config_dir" "$unit_dir" "$HOME/.local/lib"
[[ -e "$env_file" ]] || cp "$repo/.env-template" "$env_file"
chmod 600 "$env_file"

ask=()
[[ -t 0 ]] && ask=(--ask)
cd "$repo"

setup() { python3 -m netbotz_dashboard.setup_env "$@" "${ask[@]}"; }
trusted() { [[ "$trust" != "$1" ]] || echo --trust-new-certificate; }

[[ "$action" != set-password ]] || python3 -m netbotz_dashboard.setup_env "$env_file" --set-password
case "$action" in
  add-device)
    [[ ! -e "devices/$device.env" ]] || die "$device exists already: edit devices/$device.env"
    mkdir -p devices
    cp .env-device-template "devices/$device.env"
    if ! setup "devices/$device.env" --device; then
      rm -f "devices/$device.env" "devices/$device.env.tmp"
      die "$device was not added"
    fi
    ;;
  remove-device)
    [[ -e "devices/$device.env" ]] || die "there is no device $device"
    rm "devices/$device.env"
    ;;
esac
[[ -z "$trust" || "$trust" == main || -e "devices/$trust.env" ]] || die "there is no device $trust"
for file in devices/*.env; do
  [[ -e "$file" ]] || continue
  chmod 600 "$file"
  # shellcheck disable=SC2046 # one option or nothing
  setup "$file" --device $(trusted "$(basename "$file" .env)")
done
# Last, because this also checks all files together.
# shellcheck disable=SC2046
setup "$env_file" "$config_dir" $(trusted main)

setting() {
  python3 - "$env_file" "$1" << 'EOF'
import sys
from pathlib import Path
from netbotz_dashboard.config import parse_env
print(parse_env(Path(sys.argv[1]).read_text()).get(sys.argv[2], ""))
EOF
}
bind="$(setting DASHBOARD_BIND)"
port="$(setting DASHBOARD_PORT)"
cert="$(setting DASHBOARD_CERT)"
key="$(setting DASHBOARD_KEY)"

if [[ "$cert" == "$config_dir/dashboard.crt" && ! -e "$cert" ]]; then
  san="DNS:$(hostname),DNS:localhost"
  [[ "$bind" =~ ^[0-9.]+$ ]] && san+=",IP:$bind"
  openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 825 \
    -subj "/CN=$name" -addext "subjectAltName=$san" -keyout "$key" -out "$cert" 2> /dev/null
fi

staging="$(mktemp -d "$HOME/.local/lib/.$name.XXXXXX")"
trap 'rm -rf "$staging"' EXIT
mkdir -p "$staging/netbotz_dashboard/static"
cp netbotz_dashboard/*.py "$staging/netbotz_dashboard/"
cp netbotz_dashboard/static/* "$staging/netbotz_dashboard/static/"
install -m 600 "$env_file" "$config_dir/config.env"
rm -rf "$config_dir/devices"
mkdir "$config_dir/devices"
for file in devices/*.env; do
  [[ ! -e "$file" ]] || install -m 600 "$file" "$config_dir/devices/"
done
[[ -e "$config_dir/dashboard.conf" ]] || install -m 600 dashboard.conf-example "$config_dir/dashboard.conf"
install -m 644 systemd/netbotz-dashboard.service "$unit_dir/$name.service"

systemctl --user stop "$name.service" 2> /dev/null || true
rm -rf "$app_dir"
mv "$staging" "$app_dir"
trap - EXIT
systemctl --user daemon-reload
systemctl --user enable --quiet "$name.service"
systemctl --user restart "$name.service"

if ! "$repo/healthcheck.sh" --wait 60; then
  die "installed, but not healthy. See: journalctl --user -u $name -n 50"
fi
echo
echo "Dashboard: https://$bind:$port"
echo "Display settings: $config_dir/dashboard.conf"
echo "Login:     DASHBOARD_USER and DASHBOARD_PASSWORD in $env_file"
if [[ "$(loginctl show-user "$USER" -p Linger --value 2> /dev/null)" != yes ]]; then
  echo "NOTE: to keep it running after you log out: sudo loginctl enable-linger $USER"
fi
