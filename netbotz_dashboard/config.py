"""Configuration loaded from a KEY=VALUE file (never evaluated by a shell)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path


class ConfigError(ValueError):
    """The configuration file is missing something or has a bad value."""


MAIN = "main"
OVERVIEW = "overview"
DEVICE_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")


@dataclass(frozen=True)
class Device:
    """One NetBotz unit."""

    id: str
    name: str
    host: str
    port: int
    tls: bool
    fingerprint: str
    username: str
    password: str
    snmp_community: str
    snmp_version: int
    snmp_port: int
    speaker_test: bool
    data_dir: Path
    settings_file: Path


@dataclass(frozen=True)
class Config:
    bind: str
    listen_port: int
    dash_user: str
    dash_password: str
    admin_password: str
    cert_file: Path
    key_file: Path
    data_dir: Path
    slack_webhook: str
    poll_seconds: int
    settings_file: Path
    overview_file: Path
    sample_days: int
    snapshot_days: int
    snapshot_max: int
    devices: tuple[Device, ...]


def parse_env(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        if not sep:
            raise ConfigError(f"line {number}: expected KEY=VALUE")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values[key.strip()] = value
    return values


class _Reader:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.env = parse_env(path.read_text(encoding="utf-8"))

    def need(self, key: str) -> str:
        if not self.env.get(key):
            raise ConfigError(f"{key} must be set in {self.path}")
        return self.env[key]

    def number(self, key: str, default: int, low: int, high: int) -> int:
        raw = self.env.get(key) or str(default)
        if not raw.isdigit() or not low <= int(raw) <= high:
            raise ConfigError(f"{key} must be a whole number from {low} to {high} in {self.path}")
        return int(raw)

    def flag(self, key: str, default: bool) -> bool:
        raw = (self.env.get(key) or str(default)).lower()
        if raw not in ("true", "false"):
            raise ConfigError(f"{key} must be true or false in {self.path}")
        return raw == "true"


def check_new_id(device: str) -> None:
    if not DEVICE_ID.fullmatch(device):
        raise ConfigError("a device id has 1 to 32 lower-case letters, digits, and dashes")
    if device in (MAIN, OVERVIEW):
        raise ConfigError(f"{device} is a reserved device id")


def load_device(path: Path, device: str, data_dir: Path, settings_file: Path) -> Device:
    read = _Reader(path)
    tls = read.flag("NETBOTZ_TLS", True)
    fingerprint = (read.env.get("NETBOTZ_FINGERPRINT") or "").replace(":", "").lower()
    if tls and not re.fullmatch(r"[0-9a-f]{64}", fingerprint):
        raise ConfigError(f"NETBOTZ_FINGERPRINT must be a SHA-256 fingerprint in {path}")
    name = read.env.get("DEVICE_NAME", "")
    if not name.isprintable() or len(name) > 60:
        raise ConfigError(f"DEVICE_NAME must have at most 60 characters in {path}")
    return Device(
        id=device,
        name=name,
        host=read.need("NETBOTZ_HOST"),
        port=read.number("NETBOTZ_PORT", 443 if tls else 80, 1, 65535),
        tls=tls,
        fingerprint=fingerprint,
        username=read.need("NETBOTZ_USER"),
        password=read.need("NETBOTZ_PASSWORD"),
        snmp_community=read.env.get("SNMP_COMMUNITY", ""),
        snmp_version=read.number("SNMP_VERSION", 1, 1, 2),
        snmp_port=read.number("SNMP_PORT", 161, 1, 65535),
        speaker_test=read.flag("SPEAKER_TEST", True),
        data_dir=data_dir,
        settings_file=settings_file,
    )


def load(path: Path) -> Config:
    """The dashboard and its first unit from `path`; further units from the
    `devices` folder beside it, one file each, named after the unit's id."""
    read = _Reader(path)
    webhook = read.env.get("SLACK_WEBHOOK_URL", "")
    if webhook and not re.fullmatch(r"https://[A-Za-z0-9.\-]+(:[0-9]+)?/\S+", webhook):
        raise ConfigError("SLACK_WEBHOOK_URL must be an https address")
    admin = read.env.get("ADMIN_PASSWORD", "")
    if admin and (len(admin) < 8 or admin == read.env.get("DASHBOARD_PASSWORD")):
        raise ConfigError("ADMIN_PASSWORD needs 8 characters and must not be DASHBOARD_PASSWORD")
    data_dir = Path(read.need("DATA_DIR")).expanduser()
    settings_file = path.with_name("dashboard.conf")
    devices = [load_device(path, MAIN, data_dir, settings_file)]
    for extra in sorted((path.parent / "devices").glob("*.env")):
        check_new_id(extra.stem)
        devices.append(
            load_device(
                extra,
                extra.stem,
                data_dir / "devices" / extra.stem,
                path.with_name(f"dashboard-{extra.stem}.conf"),
            )
        )
    return Config(
        bind=read.need("DASHBOARD_BIND"),
        listen_port=read.number("DASHBOARD_PORT", 8450, 1024, 65535),
        dash_user=read.need("DASHBOARD_USER"),
        dash_password=read.need("DASHBOARD_PASSWORD"),
        admin_password=admin,
        cert_file=Path(read.need("DASHBOARD_CERT")).expanduser(),
        key_file=Path(read.need("DASHBOARD_KEY")).expanduser(),
        slack_webhook=webhook,
        data_dir=data_dir,
        poll_seconds=read.number("POLL_SECONDS", 5, 2, 300),
        settings_file=settings_file,
        overview_file=path.with_name(f"dashboard-{OVERVIEW}.conf"),
        sample_days=read.number("SAMPLE_DAYS", 365, 1, 3650),
        snapshot_days=read.number("SNAPSHOT_DAYS", 30, 1, 3650),
        snapshot_max=read.number("SNAPSHOT_MAX", 1000, 1, 100000),
        devices=tuple(devices),
    )
