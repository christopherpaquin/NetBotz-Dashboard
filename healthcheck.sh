#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat << 'EOF'
Usage: ./healthcheck.sh [--wait SECONDS] [--help]

Succeeds only if the dashboard answers and has fresh data from every NetBotz.
EOF
}

wait_seconds=0
case "${1:-}" in
  "") ;;
  -h | --help)
    usage
    exit 0
    ;;
  --wait)
    [[ "${2:-}" =~ ^[0-9]+$ ]] || {
      usage >&2
      exit 2
    }
    wait_seconds="$2"
    ;;
  *)
    usage >&2
    exit 2
    ;;
esac

config="${XDG_CONFIG_HOME:-$HOME/.config}/netbotz-dashboard/config.env"
[[ -r "$config" ]] || {
  echo "ERROR: not installed ($config is missing)" >&2
  exit 1
}

# shellcheck source=lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
python="$(find_python)" || {
  echo "ERROR: Python 3.9 or newer is required" >&2
  exit 3
}
"$python" - "$config" "$wait_seconds" << 'EOF'
import json, ssl, sys, time, urllib.error, urllib.request
env = dict(l.strip().split("=", 1) for l in open(sys.argv[1]) if "=" in l and l[0] != "#")
host = {"0.0.0.0": "127.0.0.1"}.get(env["DASHBOARD_BIND"], env["DASHBOARD_BIND"])
context = ssl._create_unverified_context()  # our own self-signed certificate; no login is sent
deadline = time.monotonic() + int(sys.argv[2])
while True:
    try:
        url = f"https://{host}:{env['DASHBOARD_PORT']}/healthz"
        with urllib.request.urlopen(url, context=context, timeout=10) as r:
            if json.load(r).get("ok"):
                print("OK: dashboard is up and receiving data")
                sys.exit(0)
            problem = "unexpected answer"
    except urllib.error.HTTPError as e:
        problem = str(e)
        if e.code == 503:
            health = json.load(e)
            problem = f"dashboard is up, but only {health['answering']} of {health['units']} NetBotz units give fresh data"
    except OSError as e:
        problem = f"dashboard is not answering: {e}"
    if time.monotonic() >= deadline:
        print(f"ERROR: {problem}", file=sys.stderr)
        sys.exit(1)
    time.sleep(1)
EOF
