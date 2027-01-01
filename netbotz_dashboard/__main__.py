"""Command line entry point."""

from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import threading
import time
from pathlib import Path

from . import __version__
from .alerts import Alerter, Sender, Slack
from .client import Client
from .collector import Collector
from .config import MAIN, Config, ConfigError, Device, load
from .server import App, Server, Site, tls_context
from .settings import PageSettings, Settings
from .snmp import NetworkMonitor, Snmp
from .store import Store


def now_ms() -> int:
    return time.time_ns() // 1_000_000


class Unit:
    """Everything that belongs to one NetBotz. Nothing in it is shared with
    another unit except the Slack address and the display settings."""

    def __init__(self, config: Config, device: Device, shared: Settings) -> None:
        snapshots = device.data_dir / "snapshots"
        snapshots.mkdir(parents=True, exist_ok=True)
        client = Client(
            device.host, device.port, device.username, device.password,
            tls=device.tls, fingerprint=device.fingerprint,
        )  # fmt: skip
        store = Store(device.data_dir / "history.sqlite3")
        settings: Settings | PageSettings = shared
        if device.id != MAIN:
            settings = PageSettings(shared, device.settings_file)
        network = None
        if device.snmp_community:
            network = NetworkMonitor(
                Snmp(device.host, device.snmp_port, device.snmp_community, device.snmp_version)
            )
        alerter = Alerter(store, settings, now_ms(), bool(config.slack_webhook))
        collector = Collector(
            client, store, snapshots, poll_seconds=config.poll_seconds,
            sample_days=config.sample_days, snapshot_days=config.snapshot_days,
            snapshot_max=config.snapshot_max, network=network, alerter=alerter,
        )  # fmt: skip
        sender = None
        if config.slack_webhook:
            sender = Sender(
                store,
                Slack(config.slack_webhook),
                self.title,
                now_ms,
                lambda: settings.current()["messages"],
            )
        self.app = App(device, client, store, collector, settings, sender)
        self.worker = threading.Thread(
            target=collector.run, name=f"{device.id}-collector", daemon=True
        )

    def title(self) -> str:
        chosen = str(self.app.settings.current()["display"]["title"])
        return chosen if chosen != "auto" else self.app.name

    def start(self) -> None:
        collector, sender, unit = self.app.collector, self.app.sender, self.app.device.id
        self.worker.start()
        if sender:
            threading.Thread(
                target=sender.run, args=(collector.stopping,), name=f"{unit}-alerts", daemon=True
            ).start()
        if collector.network:
            threading.Thread(
                target=collector.run_network, name=f"{unit}-network", daemon=True
            ).start()


def main() -> int:
    parser = argparse.ArgumentParser(prog="netbotz_dashboard", description=__doc__)
    parser.add_argument("--config", type=Path, required=True, help="KEY=VALUE settings file")
    parser.add_argument("--check", action="store_true", help="validate the settings and exit")
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(threadName)s: %(message)s")
    try:
        config = load(args.config)
    except (ConfigError, OSError) as exc:
        logging.error("bad configuration: %s", exc)
        return 2
    if args.check:
        return 0

    os.umask(0o077)
    shared = Settings(config.settings_file)
    units = [Unit(config, device, shared) for device in config.devices]
    try:
        overview = PageSettings(shared, config.overview_file)
        server = Server(Site(config, [u.app for u in units], overview), tls_context(config))
    except OSError as exc:
        logging.error("cannot listen on %s:%s: %s", config.bind, config.listen_port, exc)
        return 1
    for unit in units:
        unit.start()
    signal.signal(
        signal.SIGTERM, lambda *_: threading.Thread(target=server.shutdown, daemon=True).start()
    )
    logging.info(
        "listening on https://%s:%s for %d unit(s)", config.bind, config.listen_port, len(units)
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    for unit in units:
        unit.app.collector.stop()
    for unit in units:
        unit.worker.join(timeout=20 / len(units))
    return 0


if __name__ == "__main__":
    sys.exit(main())
