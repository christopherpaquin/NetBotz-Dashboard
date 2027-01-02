"""HTTPS server. Every route except /healthz needs the dashboard login."""

from __future__ import annotations

import base64
import binascii
import contextlib
import csv
import hashlib
import hmac
import io
import json
import logging
import re
import sqlite3
import ssl
import sys
import threading
import time
import urllib.parse
from collections.abc import Callable
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .alerts import DeliveryError, Sender
from .appliance_alerting import ApplianceAlerting
from .appliance_alerts import ApplianceAlerts
from .appliance_config import ApplianceConfig, ConfigRefused, Stale
from .appliance_devices import ApplianceDevices
from .appliance_reports import ApplianceReports
from .client import ApplianceError, Client
from .collector import Collector
from .config import OVERVIEW, Config, Device
from .export import Series, table
from .live import Live, Viewer
from .settings import Conflict, PageSettings, Settings
from .snmp import UPTIME, NetworkMonitor, Snmp, SnmpChoice, SnmpError
from .store import Store

log = logging.getLogger(__name__)
STATIC = Path(__file__).parent / "static"
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/help.js": ("help.js", "text/javascript; charset=utf-8"),
    "/live.js": ("live.js", "text/javascript; charset=utf-8"),
    "/alerts.js": ("alerts.js", "text/javascript; charset=utf-8"),
    "/reports.js": ("reports.js", "text/javascript; charset=utf-8"),
    "/devices.js": ("devices.js", "text/javascript; charset=utf-8"),
    "/alerting.js": ("alerting.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/icon.svg": ("icon.svg", "image/svg+xml"),
}
# Phones fetch these without the login when the page is added to a home screen.
# They hold nothing private.
PUBLIC = {
    "manifest.webmanifest": "application/manifest+json",
    "icon-192.png": "image/png",
    "icon-512.png": "image/png",
}
PUBLIC_RE = re.compile(r"(?:/d/[a-z0-9-]{1,32})?/([a-z0-9-]+\.(?:webmanifest|png))")
SNAPSHOT_RE = re.compile(r"/snapshots/(\d+-[A-Za-z0-9_\-]+\.jpg)")
CAMERA_RE = re.compile(r"/(camera|live)/([A-Za-z0-9_.\-]+(?:@[a-z0-9-]+)?)\.jpg")
ALERT_FILE_RE = re.compile(r"/alert-file/([A-Za-z0-9_]{1,100})/([0-9]{1,5})")
UNIT_RE = re.compile(r"/d/([a-z0-9-]{1,32})(/.*)?")
MAX_RANGE_MS = 3660 * 86_400_000
MAX_BODY = 64 * 1024


class NotFound(Exception):
    """No such thing on this page."""


class App:
    """One unit and its page."""

    def __init__(
        self,
        device: Device,
        client: Client,
        store: Store,
        collector: Collector,
        settings: Settings | PageSettings,
        sender: Sender | None = None,
    ) -> None:
        self.device, self.client = device, client
        self.store, self.collector = store, collector
        self.settings, self.sender = settings, sender
        self.snmp = SnmpChoice(store, device.snmp_community, device.snmp_port, self._snmp_works)
        collector.settle_network = self._settle_snmp
        self.appliance = ApplianceConfig(
            client, store, self._snmp_works, self.snmp.expect, self._snmp_done
        )
        self.alerting = ApplianceAlerting(client, store, self.appliance.lock)
        self.devices = ApplianceDevices(client, store, self.appliance.lock)
        self.live = Live(client.stream)
        self.native_alerts = ApplianceAlerts(client, store, self.appliance.lock)
        self.reports = ApplianceReports(client, store, self.appliance.lock)
        if self.snmp.community:
            collector.use_network(self._network())
        self._test_lock = threading.Lock()
        self._tested = 0.0
        self.snapshot_dir = device.data_dir / "snapshots"

    @property
    def name(self) -> str:
        return self.device.name or self.collector.product.get("model") or "NetBotz"

    def _snmp(self, community: str, port: int) -> Snmp:
        return Snmp(self.device.host, port, community, self.device.snmp_version)

    def _network(self) -> NetworkMonitor:
        return NetworkMonitor(self._snmp(self.snmp.community, self.snmp.port))

    def _snmp_works(self, community: str, port: int) -> bool:
        try:
            return UPTIME in self._snmp(community, port).get(UPTIME)
        except SnmpError:
            return False

    def _snmp_done(self, maybe_applied: bool) -> None:
        if not maybe_applied:
            return self.snmp.forget()
        self.collector.expect_restart()
        self._settle_snmp()

    def _settle_snmp(self) -> None:
        """Also called now and then while SNMP does not answer."""
        if self.snmp.settle():
            self.collector.use_network(self._network())

    def locate(self, reference: str) -> tuple[App, str]:
        """The unit that a sensor or camera id belongs to, and its id there."""
        return self, reference

    def summary(self) -> dict[str, Any]:
        levels = self.store.alert_levels()
        return {
            "id": self.device.id,
            "name": self.name,
            "model": self.collector.product.get("model", ""),
            "ok": self.collector.status()["ok"],
            "level": max(levels.values(), default=0),
        }

    def test_alert(self) -> None:
        if self.sender is None:
            raise ValueError("SLACK_WEBHOOK_URL is not set in .env")
        with self._test_lock:
            if time.monotonic() - self._tested < 10 and self._tested:
                raise ValueError("wait a few seconds between tests")
            self._tested = time.monotonic()
        self.sender.test()

    def status(self) -> dict[str, Any]:
        collector = self.collector
        return {
            "page": self.device.id,
            "name": self.device.name,
            "settings": self.settings.current(),
            "now": time.time_ns() // 1_000_000,
            "appliance": collector.status(),
            "cameras": [
                {
                    "id": c.id,
                    "label": c.label,
                    "resolutions": c.resolutions,
                    "connected": collector.connected(c),
                }
                for c in collector.cameras
            ],
            "pods": {k: {"label": v[0], "state": v[1]} for k, v in collector.pods.items()},
            "sensors": self.store.sensors(),
            "product": collector.product,
            "network": collector.network.status if collector.network else None,
            "alerts": {
                "levels": self.store.alert_levels(),
                "active": self.store.active_alerts(),
                "recent": self.store.recent_alerts(),
                "slack": self.sender is not None,
                "error": self.sender.error if self.sender else None,
            },
            "speaker": {
                "sounds": [{"id": s.id, "label": s.label} for s in collector.sounds]
                if self.device.speaker_test
                else [],
                "tests": self.store.sound_tests(),
            },
        }


class Overview:
    """The page about all units. Ids on it end in @ and the unit's id."""

    def __init__(self, apps: dict[str, App], settings: PageSettings) -> None:
        self._apps, self.settings = apps, settings

    def locate(self, reference: str) -> tuple[App, str]:
        local, _, unit = reference.rpartition("@")
        if unit not in self._apps or not local:
            raise NotFound
        return self._apps[unit], local

    def status(self) -> dict[str, Any]:
        settings = {**self.settings.current(), "levels": {}}
        cameras, sensors, pods, levels, recent, errors = [], [], {}, {}, [], []
        active: dict[str, Any] = {}
        offline = []
        for unit, app in self._apps.items():
            one = app.status()
            if not one["appliance"]["ok"]:
                offline.append(app.name)
            look = one["settings"]["camera"]
            for c in one["cameras"]:
                label = f"{app.name}: {c['label']}"
                turn = {k: look[k] for k in ("rotate", "flip", "size")}
                cameras.append({**c, **turn, "id": f"{c['id']}@{unit}", "label": label})
            for s in one["sensors"]:
                sensors.append(
                    {**s, "id": f"{s['id']}@{unit}", "label": f"{app.name}: {s['label']}"}
                )
            pods.update({f"{k}@{unit}": p for k, p in one["pods"].items()})
            levels.update({f"{k}@{unit}": v for k, v in one["alerts"]["levels"].items()})
            active.update({f"{k}@{unit}": v for k, v in one["alerts"]["active"].items()})
            settings["levels"].update(
                {f"{k}@{unit}": v for k, v in one["settings"]["levels"].items()}
            )
            for a in one["alerts"]["recent"]:
                recent.append({**a, "label": f"{app.name}: {a['label']}", "unit": unit})
            if one["alerts"]["error"]:
                errors.append(one["alerts"]["error"])
        now = time.time_ns() // 1_000_000
        problem = f"no answer from {', '.join(offline)}" if offline else None
        return {
            "page": OVERVIEW,
            "name": "Overview",
            "settings": settings,
            "now": now,
            "appliance": {
                "ok": not offline, "error": problem, "last_ok": now, "clock_offset_ms": None,
            },
            "cameras": cameras,
            "pods": pods,
            "sensors": sensors,
            "product": {},
            "network": None,
            "alerts": {
                "levels": levels,
                "active": active,
                "recent": sorted(recent, key=lambda a: a["ms"], reverse=True)[:50],
                "slack": any(a.sender for a in self._apps.values()),
                "error": errors[0] if errors else None,
            },
            "speaker": {"sounds": [], "tests": []},
        }  # fmt: skip


class Site:
    """All pages, and the login that they share."""

    def __init__(self, config: Config, apps: list[App], overview: PageSettings) -> None:
        self.config = config
        self.apps = {a.device.id: a for a in apps}
        self.overview = Overview(self.apps, overview) if len(apps) > 1 else None
        # Lets open pages notice an update and reload themselves.
        files = b"".join((STATIC / name).read_bytes() for name, _ in ASSETS.values())
        self.build = hashlib.sha256(files + repr(sorted(self.apps)).encode()).hexdigest()[:12]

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

    def find(self, path: str) -> tuple[App | Overview, str]:
        """The page for a path, and the rest of the path within that page."""
        if match := UNIT_RE.fullmatch(path):
            if match[1] not in self.apps:
                raise NotFound
            return self.apps[match[1]], match[2] or ""
        return self.overview or next(iter(self.apps.values())), path

    def status(self, page: App | Overview) -> dict[str, Any]:
        units = [a.summary() for a in self.apps.values()] if self.overview else []
        return {
            **page.status(),
            "build": self.build,
            "units": units,
            "config": self.config.allow_config,
        }

    def health(self) -> dict[str, Any]:
        answering = sum(a.collector.status()["ok"] for a in self.apps.values())
        return {"ok": answering == len(self.apps), "answering": answering, "units": len(self.apps)}


class Handler(BaseHTTPRequestHandler):
    site: Site
    timeout = 30
    server_version = "netbotz-dashboard"
    sys_version = ""

    def log_message(self, format: str, *args: Any) -> None:
        log.debug("%s %s", self.address_string(), format % args)

    def _send(self, status: int, body: bytes, kind: str, **extra: str) -> None:
        self._head(status, kind, Content_Length=str(len(body)), **extra)
        self.wfile.write(body)

    def _head(self, status: int, kind: str, **extra: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' blob:; "
            "connect-src 'self'; manifest-src 'self'; frame-ancestors 'none'; "
            "base-uri 'none'; form-action 'none'",
        )
        for name, value in extra.items():
            self.send_header(name.replace("_", "-"), value)
        self.end_headers()

    def _json(self, data: Any, status: int = 200) -> None:
        self._send(status, json.dumps(data).encode(), "application/json")

    def do_GET(self) -> None:
        try:
            self._route()
        except NotFound:
            self._json({"error": "not found"}, 404)
        except (ConnectionError, TimeoutError, ssl.SSLError):
            self.close_connection = True
        except ApplianceError as exc:
            self._json({"error": str(exc)}, 502)
        except ValueError as exc:
            self._json({"error": str(exc)}, 400)

    def do_PUT(self) -> None:
        self._change({"/api/settings": self._save})

    def do_POST(self) -> None:
        self._change(
            {
                "/api/speaker-test": self._play,
                "/api/alert-test": self._test_alert,
                "/api/alert-seen": self._mark_seen,
                "/api/alert-clear": self._clear_alerts,
                "/api/netbotz-alerts/clear": self._clear_native,
                "/api/config/read": self._read_config,
                "/api/config/save": self._save_config,
                "/api/alerting/read": self._read_alerting,
                "/api/alerting/save": self._alerting("save"),
                "/api/alerting/delete": self._alerting("delete"),
                "/api/alerting/pause": self._alerting("pause"),
                "/api/alerting/test": self._alerting("test"),
                "/api/devices/read": self._read_devices,
                "/api/devices/save": self._devices("save"),
                "/api/devices/test": self._devices("test_alarm"),
                "/api/reports/read": self._read_reports,
                "/api/reports/save": self._reports("save"),
                "/api/reports/test": self._reports("test"),
                "/api/netbotz-alerts/resolve": self._resolve,
            }
        )

    def _change(self, actions: dict[str, Callable[[Any, dict[str, Any]], None]]) -> None:
        try:
            try:
                page, path = self.site.find(urllib.parse.urlsplit(self.path).path)
                action = actions.get(path)
            except NotFound:
                page = action = None
            # Only settings can be changed on the overview. The other actions
            # belong to one unit, so they are on that unit's page.
            if isinstance(page, Overview) and action != self._save:
                action = None
            body = self._body(action is not None)
            if action and body is not None:
                action(page, body)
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

    def _play(self, app: App, body: dict[str, Any]) -> None:
        if not app.device.speaker_test:
            return self._json({"error": "speaker tests are turned off"}, 403)
        try:
            app.collector.play(str(body.get("sound")))
        except ValueError as exc:
            return self._json({"error": str(exc)}, 409)
        self._json({"tests": app.store.sound_tests()})

    def _test_alert(self, app: App, body: dict[str, Any]) -> None:
        try:
            app.test_alert()
        except ValueError as exc:
            return self._json({"error": str(exc)}, 409)
        except DeliveryError as exc:
            return self._json({"error": str(exc)}, 502)
        self._json({"ok": True})

    def _mark_seen(self, app: App, body: dict[str, Any]) -> None:
        sensor, number = body.get("sensor"), body.get("alert")
        if not isinstance(sensor, str) or type(number) is not int:
            return self._json({"error": "which alert?"}, 400)
        if not app.store.mark_seen(sensor, number, time.time_ns() // 1_000_000):
            return self._json({"error": "this alert has changed or is over"}, 409)
        self._json({"active": app.store.active_alerts()})

    def _clear_alerts(self, app: App, body: dict[str, Any]) -> None:
        numbers = body.get("alerts")
        good = isinstance(numbers, list) and 0 < len(numbers) <= 500
        if not good or not all(type(n) is int and 0 < n < 2**53 for n in numbers or ()):
            return self._json({"error": "which alerts?"}, 400)
        app.store.clear_alerts(numbers or [], time.time_ns() // 1_000_000)
        self._json({"ok": True})

    def _clear_native(self, app: App, body: dict[str, Any]) -> None:
        """Changes only what this dashboard shows, so the login is enough."""
        try:
            self._json(app.native_alerts.clear(body))
        except Stale as exc:
            self._json({"error": str(exc)}, 409)
        except ConfigRefused as exc:
            self._json({"error": str(exc)}, 400)

    def _config_allowed(self) -> bool:
        if not self.site.config.allow_config:
            self._json({"error": "changing the NetBotz is turned off in .env"}, 403)
        return self.site.config.allow_config

    def _read_config(self, app: App, body: dict[str, Any]) -> None:
        if self._config_allowed():
            known = {"read_community": app.snmp.community}
            self._json({**app.appliance.read(), "known": known})

    def _read_alerting(self, app: App, body: dict[str, Any]) -> None:
        if self._config_allowed():
            self._json(app.alerting.read())

    def _alerting(self, action: str) -> Callable[[Any, dict[str, Any]], None]:
        return lambda app, body: self._configure(
            lambda: getattr(app.alerting, action)(body) or {"ok": True}
        )

    def _read_devices(self, app: App, body: dict[str, Any]) -> None:
        if self._config_allowed():
            self._json(app.devices.read())

    def _devices(self, action: str) -> Callable[[Any, dict[str, Any]], None]:
        return lambda app, body: self._configure(lambda: getattr(app.devices, action)(body))

    def _read_reports(self, app: App, body: dict[str, Any]) -> None:
        if self._config_allowed():
            self._json(app.reports.read())

    def _reports(self, action: str) -> Callable[[Any, dict[str, Any]], None]:
        return lambda app, body: self._configure(
            lambda: getattr(app.reports, action)(body) or {"ok": True}
        )

    def _resolve(self, app: App, body: dict[str, Any]) -> None:
        who = self.site.config.dash_user
        self._configure(lambda: app.native_alerts.resolve(body, who))

    def _save_config(self, app: App, body: dict[str, Any]) -> None:
        self._configure(
            lambda: app.appliance.save(body.get("section"), body.get("version"), body.get("values"))
        )

    def _configure(self, change: Callable[[], dict[str, Any]]) -> None:
        if not self._config_allowed():
            return
        try:
            result = change()
        except Stale as exc:
            return self._json({"error": str(exc)}, 409)
        except ConfigRefused as exc:
            return self._json({"error": str(exc)}, 400)
        except sqlite3.Error:
            log.exception("could not log a configuration change")
            return self._json({"error": "Not sent: the change could not be logged"}, 500)
        self._json(result)

    def _save(self, app: App | Overview, body: dict[str, Any]) -> None:
        try:
            app.settings.save(body.get("settings"), str(body.get("version")))
        except Conflict as exc:
            return self._json({"error": str(exc)}, 409)
        except ValueError as exc:  # includes SettingsError
            return self._json({"error": str(exc)}, 400)
        except OSError as exc:
            log.error("cannot save settings: %s", exc)
            return self._json({"error": "could not write the settings file"}, 500)
        self._json(app.settings.current())

    def _login(self) -> bool:
        if self.site.authorized(self.headers.get("Authorization")):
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

    def _export(self, app: App, sensor: str, start: int, end: int) -> None:
        text = io.StringIO()
        writer = csv.writer(text)
        writer.writerow(["time_utc", "value"])
        for ms, value in app.store.raw(sensor, start, end):
            stamp = datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat(timespec="seconds")
            writer.writerow([stamp, "" if value is None else value])
        self._send(
            200, text.getvalue().encode(), "text/csv; charset=utf-8",
            Content_Disposition='attachment; filename="netbotz-history.csv"',
        )  # fmt: skip

    def _live(self, pictures: Viewer) -> None:
        """Pictures one after the other, each with its length in front of it, because not
        every browser can show the format that the appliance itself uses."""
        started = False
        try:
            first = next(pictures)  # so that an early problem gets a proper answer
            started = True
            self._head(200, "application/octet-stream", Connection="close")
            picture: bytes | None = first
            while picture is not None:
                self.wfile.write(len(picture).to_bytes(4, "big") + picture)
                picture = next(pictures, None)
            self.wfile.write(bytes(4))  # no length: paused, as opposed to cut off
            self._goodbye()
        except ApplianceError:
            if not started:
                raise
        finally:
            pictures.close()

    def _export_many(self, page: App | Overview, query: dict[str, str], wanted: list[str]) -> None:
        """One row for each reading of any number of sensors."""
        start, end = self._range(query)
        series = []
        for reference in dict.fromkeys(wanted):
            app, sensor = page.locate(reference)
            known = next((s for s in app.store.sensors() if s["id"] == sensor), None)
            if known is None:
                raise NotFound
            series.append(Series(app.name, app.store, known))
        parts = table(
            series, start, end, query.get("separator", "comma"), query.get("zone", "utc"),
            query.get("temperature") == "F",
        )  # fmt: skip
        # The length is not known in advance, so the end of the connection marks the end
        # of the file. It has to be a proper TLS goodbye: without one, browsers treat the
        # download as cut off, which is also right if anything fails on the way.
        self.close_connection = True
        self._head(
            200, "text/csv; charset=utf-8", Connection="close",
            Content_Disposition='attachment; filename="netbotz-history.csv"',
        )  # fmt: skip
        for part in parts:
            self.wfile.write(part)
        self._goodbye()

    def _goodbye(self) -> None:
        """Tell the browser that this answer ended as it should."""
        if isinstance(self.connection, ssl.SSLSocket):
            self.connection.settimeout(5)
            with contextlib.suppress(OSError, ValueError):  # the browser may be gone already
                self.connection.unwrap()

    def _route(self) -> None:
        url = urllib.parse.urlsplit(self.path)
        if url.path == "/healthz":
            health = self.site.health()
            return self._json(health, 200 if health["ok"] else 503)
        if (match := PUBLIC_RE.fullmatch(url.path)) and match[1] in PUBLIC:
            return self._send(200, (STATIC / match[1]).read_bytes(), PUBLIC[match[1]])
        if not self._login():
            return None
        query = dict(urllib.parse.parse_qsl(url.query))
        page, path = self.site.find(url.path)
        if not path:  # the page's own links need the final slash
            return self._send(302, b"", "text/plain", Location=url.path + "/")
        if path in ASSETS:
            name, kind = ASSETS[path]
            return self._send(200, (STATIC / name).read_bytes(), kind)
        if path == "/api/status":
            return self._json(self.site.status(page))
        if path == "/api/export-all.csv":
            wanted = urllib.parse.parse_qs(url.query, max_num_fields=500).get("sensor", [])
            return self._export_many(page, query, wanted)
        if path == "/api/netbotz-alerts" and isinstance(page, App):
            return self._json(page.native_alerts.read())
        if (match := ALERT_FILE_RE.fullmatch(path)) and isinstance(page, App):
            try:
                data, kind = page.native_alerts.picture(match[1], int(match[2]))
            except LookupError:
                raise NotFound from None
            return self._send(200, data, kind)
        if path in ("/api/history", "/api/motion", "/api/export.csv"):
            start, end = self._range(query)
            if path == "/api/motion":
                if isinstance(page, Overview):
                    raise NotFound
                events = page.store.motion(start, end)
                return self._json({"start": start, "end": end, "events": events})
            app, sensor = page.locate(query.get("sensor", ""))
            if path == "/api/export.csv":
                return self._export(app, sensor, start, end)
            if app.store.has_states(sensor):
                points, truncated = app.store.changes(sensor, start, end)
                return self._json(
                    {"start": start, "end": end, "points": points, "truncated": truncated}
                )
            return self._json(
                {
                    "start": start,
                    "end": end,
                    "points": app.store.history(sensor, start, end),
                    "stats": app.store.stats(sensor, start, end),
                }
            )
        if match := CAMERA_RE.fullmatch(path):
            app, wanted = page.locate(match[2])
            camera = next((c for c in app.collector.cameras if c.id == wanted), None)
            if camera is None:
                raise NotFound
            if not app.collector.connected(camera):
                return self._json({"error": "the camera pod is disconnected"}, 409)
            resolution = query.get("res", camera.resolutions[0])
            if resolution not in camera.resolutions:
                raise ValueError("unsupported resolution")
            if match[1] == "live":
                return self._live(app.live.watch(camera.id, resolution))
            return self._send(200, app.client.frame(camera.id, resolution), "image/jpeg")
        if (match := SNAPSHOT_RE.fullmatch(path)) and isinstance(page, App):
            try:
                image = (page.snapshot_dir / match[1]).read_bytes()
            except FileNotFoundError:
                raise NotFound from None
            return self._send(200, image, "image/jpeg")
        raise NotFound


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, site: Site, context: ssl.SSLContext) -> None:
        self._context = context
        handler = type("BoundHandler", (Handler,), {"site": site})
        super().__init__((site.config.bind, site.config.listen_port), handler)

    def handle_error(self, request: Any, client_address: Any) -> None:
        # Browsers often close connections early; that is not worth a traceback.
        if isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError, ssl.SSLError)):
            return log.debug("%s closed the connection", client_address[0])
        log.exception("request from %s failed", client_address[0])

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
