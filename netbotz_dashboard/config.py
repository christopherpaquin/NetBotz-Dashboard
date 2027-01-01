"""Configuration loaded from a KEY=VALUE file (never evaluated by a shell)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path


class ConfigError(ValueError):
    """The configuration file is missing something or has a bad value."""


@dataclass(frozen=True)
class Config:
    host: str
    port: int
    tls: bool
    fingerprint: str
    username: str
    password: str
    bind: str
    listen_port: int
    dash_user: str
    dash_password: str
    cert_file: Path
    key_file: Path
    data_dir: Path
    snmp_community: str
    snmp_version: int
    snmp_port: int
    speaker_test: bool
    slack_webhook: str
    poll_seconds: int
    settings_file: Path
    sample_days: int
    snapshot_days: int
    snapshot_max: int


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


def load(path: Path) -> Config:
    env = parse_env(path.read_text(encoding="utf-8"))

    def need(key: str) -> str:
        if not env.get(key):
            raise ConfigError(f"{key} must be set in {path}")
        return env[key]

    def number(key: str, default: int, low: int, high: int) -> int:
        raw = env.get(key) or str(default)
        if not raw.isdigit() or not low <= int(raw) <= high:
            raise ConfigError(f"{key} must be a whole number from {low} to {high}")
        return int(raw)

    def flag(key: str, default: bool) -> bool:
        raw = (env.get(key) or str(default)).lower()
        if raw not in ("true", "false"):
            raise ConfigError(f"{key} must be true or false")
        return raw == "true"

    tls = flag("NETBOTZ_TLS", True)
    fingerprint = (env.get("NETBOTZ_FINGERPRINT") or "").replace(":", "").lower()
    if tls and not re.fullmatch(r"[0-9a-f]{64}", fingerprint):
        raise ConfigError("NETBOTZ_FINGERPRINT must be a SHA-256 fingerprint")
    webhook = env.get("SLACK_WEBHOOK_URL", "")
    if webhook and not re.fullmatch(r"https://[A-Za-z0-9.\-]+(:[0-9]+)?/\S+", webhook):
        raise ConfigError("SLACK_WEBHOOK_URL must be an https address")
    return Config(
        host=need("NETBOTZ_HOST"),
        port=number("NETBOTZ_PORT", 443 if tls else 80, 1, 65535),
        tls=tls,
        fingerprint=fingerprint,
        username=need("NETBOTZ_USER"),
        password=need("NETBOTZ_PASSWORD"),
        bind=need("DASHBOARD_BIND"),
        listen_port=number("DASHBOARD_PORT", 8450, 1024, 65535),
        dash_user=need("DASHBOARD_USER"),
        dash_password=need("DASHBOARD_PASSWORD"),
        cert_file=Path(need("DASHBOARD_CERT")).expanduser(),
        key_file=Path(need("DASHBOARD_KEY")).expanduser(),
        snmp_community=env.get("SNMP_COMMUNITY", ""),
        snmp_version=number("SNMP_VERSION", 1, 1, 2),
        snmp_port=number("SNMP_PORT", 161, 1, 65535),
        speaker_test=flag("SPEAKER_TEST", True),
        slack_webhook=webhook,
        data_dir=Path(need("DATA_DIR")).expanduser(),
        poll_seconds=number("POLL_SECONDS", 5, 2, 300),
        settings_file=path.with_name("dashboard.conf"),
        sample_days=number("SAMPLE_DAYS", 365, 1, 3650),
        snapshot_days=number("SNAPSHOT_DAYS", 30, 1, 3650),
        snapshot_max=number("SNAPSHOT_MAX", 1000, 1, 100000),
    )
