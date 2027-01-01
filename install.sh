#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat << 'EOF'
Usage: ./install.sh [--trust-new-certificate] [--help]

Installs or updates the NetBotz dashboard as a systemd user service. Needs no
root. Safe to run again: it redeploys with the current .env.

  --trust-new-certificate  Accept the appliance's current certificate. Use this
                           only if you changed the certificate yourself.
EOF
}

die() {
  echo "ERROR: $1" >&2
  exit "${2:-1}"
}

trust=()
for arg in "$@"; do
  case "$arg" in
    --trust-new-certificate) trust=(--trust-new-certificate) ;;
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
python3 -m netbotz_dashboard.setup_env "$env_file" "$config_dir" "${ask[@]}" "${trust[@]}"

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
