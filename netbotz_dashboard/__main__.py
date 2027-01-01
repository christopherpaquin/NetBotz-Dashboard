"""Command line entry point."""

from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import threading
from pathlib import Path

from . import __version__
from .client import Client
from .collector import Collector
from .config import ConfigError, load
from .server import App, Server, tls_context
from .store import Store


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
    collector = Collector(
        client, store, snapshots, poll_seconds=config.poll_seconds,
        sample_days=config.sample_days, snapshot_days=config.snapshot_days,
        snapshot_max=config.snapshot_max,
    )  # fmt: skip
    try:
        server = Server(App(config, client, store, collector), tls_context(config))
    except OSError as exc:
        logging.error("cannot listen on %s:%s: %s", config.bind, config.listen_port, exc)
        return 1
    worker = threading.Thread(target=collector.run, name="collector", daemon=True)
    worker.start()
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
