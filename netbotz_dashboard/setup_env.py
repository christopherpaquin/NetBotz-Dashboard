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

from .config import ConfigError, check_new_id, load, load_device, parse_env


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


class _Env:
    """An env file being filled in."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.text = path.read_text(encoding="utf-8")
        self.values = parse_env(self.text)

    def put(self, key: str, value: str) -> None:
        self.values[key] = value
        self.text = set_value(self.text, key, value)

    def save(self) -> None:
        save(self.path, self.text)


def _complete_unit(env: _Env, *, ask: bool, trust_new: bool) -> int:
    """Fill in what every unit needs; returns its port."""
    for key, prompt in (
        ("NETBOTZ_HOST", "NetBotz hostname or IP address"),
        ("NETBOTZ_USER", "NetBotz username"),
        ("NETBOTZ_PASSWORD", "NetBotz password"),
    ):
        if not env.values.get(key):
            if not ask:
                raise ConfigError(f"set {key} in {env.path}")
            reader = getpass.getpass if key.endswith("PASSWORD") else input
            env.put(key, reader(f"{prompt}: "))
    tls = (env.values.get("NETBOTZ_TLS") or "true").lower() == "true"
    port = int(env.values.get("NETBOTZ_PORT") or (443 if tls else 80))
    if tls and (trust_new or not env.values.get("NETBOTZ_FINGERPRINT")):
        env.put("NETBOTZ_FINGERPRINT", fetch_fingerprint(env.values["NETBOTZ_HOST"], port))
        print(f"Trusting certificate SHA-256 {env.values['NETBOTZ_FINGERPRINT']}")
    return port


def complete(path: Path, config_dir: Path, *, ask: bool, trust_new: bool) -> None:
    """Complete .env: the dashboard itself and its first unit."""
    env = _Env(path)
    port = _complete_unit(env, ask=ask, trust_new=trust_new)
    if not env.values.get("DASHBOARD_BIND"):
        env.put("DASHBOARD_BIND", lan_address(env.values["NETBOTZ_HOST"], port))
    if not env.values.get("DASHBOARD_PASSWORD"):
        env.put("DASHBOARD_PASSWORD", secrets.token_urlsafe(15))
    if not env.values.get("DASHBOARD_CERT") and not env.values.get("DASHBOARD_KEY"):
        env.put("DASHBOARD_CERT", str(config_dir / "dashboard.crt"))
        env.put("DASHBOARD_KEY", str(config_dir / "dashboard.key"))
    env.save()
    load(path)


def complete_device(path: Path, *, ask: bool, trust_new: bool) -> None:
    """Complete devices/ID.env."""
    check_new_id(path.stem)
    env = _Env(path)
    if not env.values.get("DEVICE_NAME"):
        env.put("DEVICE_NAME", (input("Name to show: ").strip() if ask else "") or path.stem)
    new = not env.values.get("NETBOTZ_HOST")
    _complete_unit(env, ask=ask, trust_new=trust_new)
    if new and ask and not env.values.get("SNMP_COMMUNITY"):
        env.put("SNMP_COMMUNITY", getpass.getpass("SNMP community (Enter for none): "))
    env.save()
    load_device(path, path.stem, path.parent, path)


def set_password(path: Path, key: str = "DASHBOARD_PASSWORD") -> None:
    """Ask for a new dashboard or administrator password. Without a terminal it is one line of
    input, so that it never has to be on a command line."""
    name = "administrator" if key == "ADMIN_PASSWORD" else "dashboard"
    if sys.stdin.isatty():
        password = getpass.getpass(f"New {name} password (Enter to generate one): ")
        if password and getpass.getpass("Again: ") != password:
            raise ConfigError("the two passwords differ")
    else:
        password = sys.stdin.readline().rstrip("\r\n")
    if password and len(password) < 8:
        raise ConfigError("use at least 8 characters")
    env = _Env(path)
    env.put(key, password or secrets.token_urlsafe(15))
    if env.values.get("ADMIN_PASSWORD") == env.values.get("DASHBOARD_PASSWORD"):
        raise ConfigError("the dashboard and administrator passwords must differ")
    if parse_env(env.text)[key] != env.values[key]:
        raise ConfigError("that password cannot be stored; avoid quotes at both ends")
    env.save()
    if not password:
        print(f"Generated a password. It is {key} in {path}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("env", type=Path)
    parser.add_argument("config_dir", type=Path, nargs="?")
    parser.add_argument("--device", action="store_true", help="env is a further unit's file")
    parser.add_argument("--set-password", action="store_true")
    parser.add_argument("--set-admin-password", action="store_true")
    parser.add_argument("--ask", action="store_true", help="prompt for missing values")
    parser.add_argument("--trust-new-certificate", action="store_true")
    args = parser.parse_args()
    try:
        if args.set_password:
            set_password(args.env)
        elif args.set_admin_password:
            set_password(args.env, "ADMIN_PASSWORD")
        elif args.device:
            complete_device(args.env, ask=args.ask, trust_new=args.trust_new_certificate)
        elif args.config_dir is None:
            parser.error("config_dir is required")
        else:
            complete(args.env, args.config_dir, ask=args.ask, trust_new=args.trust_new_certificate)
    except (ConfigError, OSError, ValueError, EOFError) as exc:
        print(f"Setup failed: {exc or 'no input'}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
