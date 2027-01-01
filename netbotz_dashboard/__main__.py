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
from .config import ConfigError, load
from .server import App, Server, tls_context
from .settings import Settings
from .snmp import NetworkMonitor, Snmp
from .store import Store


def now_ms() -> int:
    return time.time_ns() // 1_000_000


def main() -> int:
    parser = argparse.ArgumentParser(prog="netbotz_dashboard", description=__doc__)
    parser.add_argument("--config", type=Path, required=True, help="KEY=VALUE settings file")
    parser.add_argument("--check", action="store_true", help="validate the settings and exit")
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    try:
        config = load(args.config)
    except (ConfigError, OSError) as exc:
        logging.error("bad configuration: %s", exc)
        return 2
    if args.check:
        return 0

    os.umask(0o077)
    snapshots = config.data_dir / "snapshots"
    snapshots.mkdir(parents=True, exist_ok=True)
    client = Client(
        config.host, config.port, config.username, config.password,
        tls=config.tls, fingerprint=config.fingerprint,
    )  # fmt: skip
    store = Store(config.data_dir / "history.sqlite3")
    network = None
    if config.snmp_community:
        network = NetworkMonitor(
            Snmp(config.host, config.snmp_port, config.snmp_community, config.snmp_version)
        )
    settings = Settings(config.settings_file)
    alerter = Alerter(store, settings, now_ms(), bool(config.slack_webhook))
    collector = Collector(
        client, store, snapshots, poll_seconds=config.poll_seconds,
        sample_days=config.sample_days, snapshot_days=config.snapshot_days,
        snapshot_max=config.snapshot_max, network=network, alerter=alerter,
    )  # fmt: skip
    sender = None
    if config.slack_webhook:

        def title() -> str:
            chosen = settings.current()["display"]["title"]
            return chosen if chosen != "auto" else collector.product.get("model") or "NetBotz"

        sender = Sender(
            store,
            Slack(config.slack_webhook),
            title,
            now_ms,
            lambda: settings.current()["messages"],
        )
    try:
        app = App(config, client, store, collector, settings, sender)
        server = Server(app, tls_context(config))
    except OSError as exc:
        logging.error("cannot listen on %s:%s: %s", config.bind, config.listen_port, exc)
        return 1
    worker = threading.Thread(target=collector.run, name="collector", daemon=True)
    worker.start()
    if sender:
        threading.Thread(
            target=sender.run, args=(collector.stopping,), name="alerts", daemon=True
        ).start()
    if network:
        threading.Thread(target=collector.run_network, name="network", daemon=True).start()
    signal.signal(
        signal.SIGTERM, lambda *_: threading.Thread(target=server.shutdown, daemon=True).start()
    )
    logging.info("listening on https://%s:%s", config.bind, config.listen_port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    collector.stop()
    worker.join(timeout=20)
    return 0


if __name__ == "__main__":
    sys.exit(main())
