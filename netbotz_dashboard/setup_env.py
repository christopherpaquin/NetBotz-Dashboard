"""Fill in the blank values of .env during installation."""

from __future__ import annotations

import argparse
import getpass
import hashlib
import os
import secrets
import socket
import ssl
import sys
from pathlib import Path

from .config import ConfigError, load, parse_env


def set_value(text: str, key: str, value: str) -> str:
    """Return `text` with KEY=value replaced in place, or appended."""
    if "\n" in value or "\r" in value:
        raise ConfigError(f"{key} cannot contain a line break")
    if value != value.strip() or value[:1] in ("'", '"'):
        value = f'"{value}"'
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.partition("=")[0].strip() == key:
            lines[i] = f"{key}={value}"
            break
    else:
        lines.append(f"{key}={value}")
    return "\n".join(lines) + "\n"


def fetch_fingerprint(host: str, port: int) -> str:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    context.minimum_version = ssl.TLSVersion.MINIMUM_SUPPORTED
    context.set_ciphers("DEFAULT:@SECLEVEL=0")
    with socket.create_connection((host, port), timeout=15) as raw:
        with context.wrap_socket(raw) as secure:
            return hashlib.sha256(secure.getpeercert(binary_form=True) or b"").hexdigest()


def lan_address(host: str, port: int) -> str:
    """This machine's address on the route to the appliance."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.connect((host, port))
        return str(probe.getsockname()[0])


def save(path: Path, text: str) -> None:
    temporary = path.with_name(path.name + ".tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.replace(temporary, path)


def complete(path: Path, config_dir: Path, *, ask: bool, trust_new: bool) -> None:
    text = path.read_text(encoding="utf-8")
    env = parse_env(text)

    def put(key: str, value: str) -> None:
        nonlocal text
        env[key] = value
        text = set_value(text, key, value)

    for key, prompt in (
        ("NETBOTZ_HOST", "NetBotz hostname or IP address"),
        ("NETBOTZ_USER", "NetBotz username"),
        ("NETBOTZ_PASSWORD", "NetBotz password"),
    ):
        if not env.get(key):
            if not ask:
                raise ConfigError(f"set {key} in {path}")
            reader = getpass.getpass if key.endswith("PASSWORD") else input
            put(key, reader(f"{prompt}: "))
    tls = (env.get("NETBOTZ_TLS") or "true").lower() == "true"
    port = int(env.get("NETBOTZ_PORT") or (443 if tls else 80))
    if tls and (trust_new or not env.get("NETBOTZ_FINGERPRINT")):
        put("NETBOTZ_FINGERPRINT", fetch_fingerprint(env["NETBOTZ_HOST"], port))
        print(f"Trusting appliance certificate SHA-256 {env['NETBOTZ_FINGERPRINT']}")
    if not env.get("DASHBOARD_BIND"):
        put("DASHBOARD_BIND", lan_address(env["NETBOTZ_HOST"], port))
    if not env.get("DASHBOARD_PASSWORD"):
        put("DASHBOARD_PASSWORD", secrets.token_urlsafe(15))
    if not env.get("DASHBOARD_CERT") and not env.get("DASHBOARD_KEY"):
        put("DASHBOARD_CERT", str(config_dir / "dashboard.crt"))
        put("DASHBOARD_KEY", str(config_dir / "dashboard.key"))
    save(path, text)
    load(path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("env", type=Path)
    parser.add_argument("config_dir", type=Path)
    parser.add_argument("--ask", action="store_true", help="prompt for missing values")
    parser.add_argument("--trust-new-certificate", action="store_true")
    args = parser.parse_args()
    try:
        complete(args.env, args.config_dir, ask=args.ask, trust_new=args.trust_new_certificate)
    except (ConfigError, OSError, ValueError, EOFError) as exc:
        print(f"Setup failed: {exc or 'no input'}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
