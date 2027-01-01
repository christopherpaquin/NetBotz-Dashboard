"""HTTPS server. Every route except /healthz needs the dashboard login."""

from __future__ import annotations

import base64
import binascii
import csv
import hmac
import io
import json
import logging
import re
import ssl
import time
import urllib.parse
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .client import ApplianceError, Client
from .collector import Collector
from .config import Config
from .settings import Conflict, Settings, SettingsError
from .store import Store

log = logging.getLogger(__name__)
STATIC = Path(__file__).parent / "static"
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}
SNAPSHOT_RE = re.compile(r"/snapshots/(\d+-[A-Za-z0-9_\-]+\.jpg)")
CAMERA_RE = re.compile(r"/camera/([A-Za-z0-9_.\-]+)\.jpg")
MAX_RANGE_MS = 3660 * 86_400_000
MAX_BODY = 64 * 1024


class App:
    def __init__(self, config: Config, client: Client, store: Store, collector: Collector):
        self.config, self.client = config, client
        self.store, self.collector = store, collector
        self.settings = Settings(config.settings_file)
        self.snapshot_dir = config.data_dir / "snapshots"

    def authorized(self, header: str | None) -> bool:
        scheme, _, token = (header or "").partition(" ")
        if scheme.lower() != "basic":
            return False
        try:
            given = base64.b64decode(token, validate=True)
        except (binascii.Error, ValueError):
            return False
        wanted = f"{self.config.dash_user}:{self.config.dash_password}".encode()
        return hmac.compare_digest(given, wanted)

    def status(self) -> dict[str, Any]:
        return {
            "settings": self.settings.current(),
            "now": time.time_ns() // 1_000_000,
            "appliance": self.collector.status(),
            "cameras": [
                {"id": c.id, "label": c.label, "resolutions": c.resolutions}
                for c in self.collector.cameras
            ],
            "sensors": self.store.sensors(),
        }


class Handler(BaseHTTPRequestHandler):
    app: App
    timeout = 30
    server_version = "netbotz-dashboard"
    sys_version = ""

    def log_message(self, format: str, *args: Any) -> None:
        log.debug("%s %s", self.address_string(), format % args)

    def _send(self, status: int, body: bytes, kind: str, **extra: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' blob:; "
            "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
        )
        for name, value in extra.items():
            self.send_header(name.replace("_", "-"), value)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data: Any, status: int = 200) -> None:
        self._send(status, json.dumps(data).encode(), "application/json")

    def do_GET(self) -> None:
        try:
            self._route()
        except (ConnectionError, TimeoutError, ssl.SSLError):
            self.close_connection = True
        except ApplianceError as exc:
            self._json({"error": str(exc)}, 502)
        except ValueError as exc:
            self._json({"error": str(exc)}, 400)

    def do_PUT(self) -> None:
        try:
            self._save()
        except (ConnectionError, TimeoutError, ssl.SSLError):
            self.close_connection = True

    def _save(self) -> None:
        """Save display settings. The only thing this server can change."""
        self.close_connection = True
        length = self.headers.get("Content-Length", "")
        if not re.fullmatch(r"[0-9]{1,8}", length) or int(length) > MAX_BODY:
            return self._json({"error": "request is too large"}, 413)
        # Read it even if it is refused below: closing with unread data would
        # reset the connection and hide the answer.
        raw = self.rfile.read(int(length))
        if not self._login():
            return
        if urllib.parse.urlsplit(self.path).path != "/api/settings":
            return self._json({"error": "not found"}, 404)
        # A page on another site cannot send JSON here without a CORS preflight,
        # which this server never answers.
        if self.headers.get_content_type() != "application/json":
            return self._json({"error": "expected JSON"}, 415)
        try:
            body = json.loads(raw)
            if not isinstance(body, dict):
                raise SettingsError("expected an object")
            self.app.settings.save(body.get("settings"), str(body.get("version")))
        except Conflict as exc:
            return self._json({"error": str(exc)}, 409)
        except ValueError as exc:  # includes SettingsError and bad JSON
            return self._json({"error": str(exc)}, 400)
        except OSError as exc:
            log.error("cannot save settings: %s", exc)
            return self._json({"error": "could not write dashboard.conf"}, 500)
        self._json(self.app.settings.current())

    def _login(self) -> bool:
        if self.app.authorized(self.headers.get("Authorization")):
            return True
        if self.headers.get("Authorization"):
            time.sleep(1)
        self._send(
            401, b"login required", "text/plain",
            WWW_Authenticate='Basic realm="NetBotz dashboard", charset="UTF-8"',
        )  # fmt: skip
        return False

    @staticmethod
    def _range(query: dict[str, str]) -> tuple[int, int]:
        now = time.time_ns() // 1_000_000
        raw = (query.get("start", str(now - 86_400_000)), query.get("end", str(now)))
        if not all(re.fullmatch(r"[0-9]{1,14}", r) for r in raw):
            raise ValueError("start and end must be milliseconds")
        start, end = int(raw[0]), min(int(raw[1]), now)
        if not 1000 <= end - start <= MAX_RANGE_MS:
            raise ValueError("time range is too short or too long")
        return start, end

    def _export(self, sensor: str, start: int, end: int) -> None:
        text = io.StringIO()
        writer = csv.writer(text)
        writer.writerow(["time_utc", "value"])
        for ms, value in self.app.store.raw(sensor, start, end):
            stamp = datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat(timespec="seconds")
            writer.writerow([stamp, "" if value is None else value])
        self._send(
            200, text.getvalue().encode(), "text/csv; charset=utf-8",
            Content_Disposition='attachment; filename="netbotz-history.csv"',
        )  # fmt: skip

    def _route(self) -> None:
        url = urllib.parse.urlsplit(self.path)
        if url.path == "/healthz":
            healthy = self.app.collector.status()["ok"]
            return self._json({"ok": healthy}, 200 if healthy else 503)
        if not self._login():
            return None
        query = dict(urllib.parse.parse_qsl(url.query))
        if url.path in ASSETS:
            name, kind = ASSETS[url.path]
            return self._send(200, (STATIC / name).read_bytes(), kind)
        if url.path == "/api/status":
            return self._json(self.app.status())
        if url.path in ("/api/history", "/api/motion", "/api/export.csv"):
            start, end = self._range(query)
            sensor = query.get("sensor", "")
            if url.path == "/api/motion":
                events = self.app.store.motion(start, end)
                return self._json({"start": start, "end": end, "events": events})
            if url.path == "/api/export.csv":
                return self._export(sensor, start, end)
            if self.app.store.has_states(sensor):
                points, truncated = self.app.store.changes(sensor, start, end)
                return self._json(
                    {"start": start, "end": end, "points": points, "truncated": truncated}
                )
            return self._json(
                {
                    "start": start,
                    "end": end,
                    "points": self.app.store.history(sensor, start, end),
                    "stats": self.app.store.stats(sensor, start, end),
                }
            )
        if match := CAMERA_RE.fullmatch(url.path):
            camera = next((c for c in self.app.collector.cameras if c.id == match[1]), None)
            if camera is None:
                return self._json({"error": "no such camera"}, 404)
            resolution = query.get("res", camera.resolutions[0])
            if resolution not in camera.resolutions:
                raise ValueError("unsupported resolution")
            return self._send(200, self.app.client.frame(camera.id, resolution), "image/jpeg")
        if match := SNAPSHOT_RE.fullmatch(url.path):
            try:
                image = (self.app.snapshot_dir / match[1]).read_bytes()
            except FileNotFoundError:
                return self._json({"error": "no such snapshot"}, 404)
            return self._send(200, image, "image/jpeg")
        return self._json({"error": "not found"}, 404)


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, app: App, context: ssl.SSLContext) -> None:
        self._context = context
        handler = type("BoundHandler", (Handler,), {"app": app})
        super().__init__((app.config.bind, app.config.listen_port), handler)

    def finish_request(self, request: Any, client_address: Any) -> None:
        # Runs in the per-connection thread, so a slow handshake blocks nobody.
        request.settimeout(Handler.timeout)
        try:
            secure = self._context.wrap_socket(request, server_side=True)
        except (OSError, ssl.SSLError) as exc:
            log.debug("TLS handshake failed: %s", exc)
            return
        try:
            super().finish_request(secure, client_address)
        finally:
            secure.close()


def tls_context(config: Config) -> ssl.SSLContext:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(config.cert_file, config.key_file)
    return context
