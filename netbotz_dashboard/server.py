"""HTTPS server. Every route except /healthz needs the dashboard login."""

from __future__ import annotations

import base64
import binascii
import csv
import hashlib
import hmac
import io
import json
import logging
import re
import ssl
import threading
import time
import urllib.parse
from collections.abc import Callable
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .alerts import DeliveryError, Sender
from .client import ApplianceError, Client
from .collector import Collector
from .config import Config
from .settings import Conflict, Settings
from .store import Store

log = logging.getLogger(__name__)
STATIC = Path(__file__).parent / "static"
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/icon.svg": ("icon.svg", "image/svg+xml"),
}
SNAPSHOT_RE = re.compile(r"/snapshots/(\d+-[A-Za-z0-9_\-]+\.jpg)")
CAMERA_RE = re.compile(r"/camera/([A-Za-z0-9_.\-]+)\.jpg")
MAX_RANGE_MS = 3660 * 86_400_000
MAX_BODY = 64 * 1024


class App:
    def __init__(
        self,
        config: Config,
        client: Client,
        store: Store,
        collector: Collector,
        settings: Settings,
        sender: Sender | None = None,
    ) -> None:
        self.config, self.client = config, client
        self.store, self.collector = store, collector
        self.settings, self.sender = settings, sender
        self._test_lock = threading.Lock()
        self._tested = 0.0
        # Lets open pages notice an update and reload themselves.
        files = b"".join((STATIC / name).read_bytes() for name, _ in ASSETS.values())
        self.build = hashlib.sha256(files).hexdigest()[:12]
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

    def test_alert(self) -> None:
        if self.sender is None:
            raise ValueError("SLACK_WEBHOOK_URL is not set in .env")
        with self._test_lock:
            if time.monotonic() - self._tested < 10 and self._tested:
                raise ValueError("wait a few seconds between tests")
            self._tested = time.monotonic()
        self.sender.test()

    def status(self) -> dict[str, Any]:
        return {
            "build": self.build,
            "settings": self.settings.current(),
            "now": time.time_ns() // 1_000_000,
            "appliance": self.collector.status(),
            "cameras": [
                {"id": c.id, "label": c.label, "resolutions": c.resolutions}
                for c in self.collector.cameras
            ],
            "sensors": self.store.sensors(),
            "product": self.collector.product,
            "network": self.collector.network.status if self.collector.network else None,
            "alerts": {
                "levels": self.store.alert_levels(),
                "recent": self.store.recent_alerts(),
                "slack": self.sender is not None,
                "error": self.sender.error if self.sender else None,
            },
            "speaker": {
                "sounds": [{"id": s.id, "label": s.label} for s in self.collector.sounds]
                if self.config.speaker_test
                else [],
                "tests": self.store.sound_tests(),
            },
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
        self._change({"/api/settings": self._save})

    def do_POST(self) -> None:
        self._change({"/api/speaker-test": self._play, "/api/alert-test": self._test_alert})

    def _change(self, actions: dict[str, Callable[[dict[str, Any]], None]]) -> None:
        try:
            action = actions.get(urllib.parse.urlsplit(self.path).path)
            body = self._body(action is not None)
            if action and body is not None:
                action(body)
        except (ConnectionError, TimeoutError, ssl.SSLError):
            self.close_connection = True
        except ApplianceError as exc:
            self._json({"error": str(exc)}, 502)

    def _body(self, known: bool) -> dict[str, Any] | None:
        """The checked JSON body of a request that changes something, or None
        if it was refused and answered."""
        self.close_connection = True
        length = self.headers.get("Content-Length", "")
        if not re.fullmatch(r"[0-9]{1,8}", length) or int(length) > MAX_BODY:
            self._json({"error": "request is too large"}, 413)
            return None
        # Read it even if it is refused below: closing with unread data would
        # reset the connection and hide the answer.
        raw = self.rfile.read(int(length))
        if not self._login():
            return None
        if not known:
            self._json({"error": "not found"}, 404)
            return None
        # A page on another site cannot send JSON here without a CORS preflight,
        # which this server never answers.
        if self.headers.get_content_type() != "application/json":
            self._json({"error": "expected JSON"}, 415)
            return None
        try:
            body = json.loads(raw)
        except ValueError:
            body = None
        if not isinstance(body, dict):
            self._json({"error": "expected a JSON object"}, 400)
            return None
        return body

    def _play(self, body: dict[str, Any]) -> None:
        if not self.app.config.speaker_test:
            return self._json({"error": "speaker tests are turned off"}, 403)
        try:
            self.app.collector.play(str(body.get("sound")))
        except ValueError as exc:
            return self._json({"error": str(exc)}, 409)
        self._json({"tests": self.app.store.sound_tests()})

    def _test_alert(self, body: dict[str, Any]) -> None:
        try:
            self.app.test_alert()
        except ValueError as exc:
            return self._json({"error": str(exc)}, 409)
        except DeliveryError as exc:
            return self._json({"error": str(exc)}, 502)
        self._json({"ok": True})

    def _save(self, body: dict[str, Any]) -> None:
        try:
            self.app.settings.save(body.get("settings"), str(body.get("version")))
        except Conflict as exc:
            return self._json({"error": str(exc)}, 409)
        except ValueError as exc:  # includes SettingsError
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
