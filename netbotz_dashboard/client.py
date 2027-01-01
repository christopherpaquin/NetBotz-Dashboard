"""Read-only client for the NetBotz appliance's XML query interface.

Only two kinds of request exist here, both GET: `variable-query` reads and
camera stills. Nothing in this module can change the appliance.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import http.client
import re
import ssl
import threading
import time
import urllib.parse
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass, field

MAX_RESPONSE = 8 * 1024 * 1024
AUTH_COOLDOWN = 300.0
ID_RE = re.compile(r"[A-Za-z0-9_.\-]{1,128}")
RES_RE = re.compile(r"\d{2,4}x\d{2,4}")


class ApplianceError(Exception):
    """The appliance could not be read."""


class AuthError(ApplianceError):
    """The appliance rejected the login, or we are waiting after a rejection."""


@dataclass
class Sensor:
    id: str
    label: str
    kind: str
    enclosure: str
    unit: str
    states: list[str]
    # Oldest first: (device milliseconds, value or None when unplugged)
    samples: list[tuple[int, float | None]] = field(default_factory=list)

    @property
    def is_motion(self) -> bool:
        return self.kind == "nbCamMotSnr"


@dataclass
class Camera:
    id: str
    label: str
    enclosure: str
    resolutions: list[str]


@dataclass
class Reading:
    device_now: int
    sensors: list[Sensor]
    alerting: set[str]


def _root(document: bytes) -> ET.Element:
    try:
        root = ET.fromstring(document)
    except ET.ParseError as exc:
        raise ApplianceError(f"appliance sent malformed XML: {exc}") from exc
    if root.tag != "variable-set" or not (root.get("now") or "").isdigit():
        raise ApplianceError("appliance sent an unexpected document")
    return root


def _slot(variable: ET.Element, name: str) -> ET.Element | None:
    found = variable.find(f"metadata[@slotid='{name}']")
    return found[0] if found is not None and len(found) else None


def _text(element: ET.Element | None) -> str:
    return (element.text or "").strip() if element is not None else ""


def _number(element: ET.Element) -> float | None:
    if element.get("isnull") == "yes":
        return None
    try:
        return float(element.text or "")
    except ValueError:
        return None


def parse_reading(document: bytes) -> Reading:
    root = _root(document)
    sensors: list[Sensor] = []
    alerting: set[str] = set()
    for variable in root.findall("variable"):
        varid = variable.get("varid", "")
        path = variable.get("classpath", "")
        if varid == "nbSensorSet_Alerting":
            alerting = {_text(v) for v in variable.iterfind("varid-list-val/varid-val")}
            continue
        if not path.startswith("/nbSensor/") or not len(variable):
            continue
        samples = sorted(
            (
                (int(e.get("utc-msec", "")), _number(e))
                for e in variable[0].iter()
                if (e.get("utc-msec") or "").isdigit()
            ),
            key=lambda s: s[0],
        )
        enum = _slot(variable, "nbEnum")
        sensors.append(
            Sensor(
                id=varid,
                label=_text(_slot(variable, "nbLabel")) or varid,
                kind=path.rsplit("/", 1)[-1],
                enclosure=_text(_slot(variable, "nbEncID")),
                unit=_text(_slot(variable, "nbUnitsID")).removeprefix("nbUnits_"),
                states=[_text(e) for e in enum] if enum is not None else [],
                samples=samples,
            )
        )
    return Reading(int(root.get("now", "0")), sensors, alerting)


def parse_cameras(document: bytes) -> list[Camera]:
    root = _root(document)
    labels = {
        v.get("varid", ""): _text(_slot(v, "nbLabel"))
        for v in root.findall("variable")
        if v.get("classpath", "").startswith("/nbEnclosure")
    }
    cameras = []
    for variable in root.findall("variable"):
        varid = variable.get("varid", "")
        if not variable.get("classpath", "").startswith("/nbCamera"):
            continue
        if not ID_RE.fullmatch(varid):
            continue
        modes = _slot(variable, "nbCameraModeRes")
        found = [_text(m) for m in modes] if modes is not None else []
        resolutions = [r for r in found if RES_RE.fullmatch(r)] or ["640x480"]
        enclosure = _text(_slot(variable, "nbEncID"))
        label = _text(_slot(variable, "nbLabel")) or labels.get(enclosure) or varid
        cameras.append(Camera(varid, label, enclosure, resolutions))
    return cameras


def reading_query(start_ms: int, end_ms: int) -> str:
    slots = "".join(
        f'<incmeta slotid="{s}"/>' for s in ("nbLabel", "nbUnitsID", "nbEnum", "nbEncID")
    )
    return (
        '<variable-query incnewlist="yes">'
        f'<result-filter inchistrange="{start_ms}:{end_ms}">{slots}</result-filter>'
        '<type-class-query class="nbSensor"/>'
        '<result-filter incguid="yes"/><id-query varid="nbSensorSet_Alerting"/>'
        "</variable-query>"
    )


CAMERA_QUERY = (
    '<variable-query><result-filter incguid="yes"><incmeta slotid="nbLabel"/>'
    '<incmeta slotid="nbEncID"/><incmeta slotid="nbCameraModeRes"/></result-filter>'
    '<type-class-query class="nbCamera"/><type-class-query class="nbEnclosure"/>'
    "</variable-query>"
)


class Client:
    """One request at a time, shared by polling, live view, and snapshots."""

    def __init__(
        self,
        host: str,
        port: int,
        username: str,
        password: str,
        *,
        tls: bool = True,
        fingerprint: str = "",
        timeout: float = 15.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._host, self._port, self._tls = host, port, tls
        self._fingerprint = fingerprint
        self._timeout = timeout
        self._clock = clock
        token = base64.b64encode(f"{username}:{password}".encode()).decode()
        self._headers = {"Authorization": f"Basic {token}", "Connection": "close"}
        self._lock = threading.Lock()
        self._blocked_until = 0.0
        self._frames: dict[tuple[str, str], tuple[float, bytes]] = {}

    def _connect(self) -> http.client.HTTPConnection:
        if not self._tls:
            return http.client.HTTPConnection(self._host, self._port, timeout=self._timeout)
        # These appliances have self-signed certificates and dated TLS, so the
        # certificate is pinned by fingerprint instead of verified by a CA.
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        context.minimum_version = ssl.TLSVersion.MINIMUM_SUPPORTED
        context.set_ciphers("DEFAULT:@SECLEVEL=0")
        connection = http.client.HTTPSConnection(
            self._host, self._port, timeout=self._timeout, context=context
        )
        connection.connect()
        certificate = connection.sock.getpeercert(binary_form=True) or b""
        seen = hashlib.sha256(certificate).hexdigest()
        if not hmac.compare_digest(seen, self._fingerprint):
            connection.close()
            raise ApplianceError(
                "appliance certificate changed; login not sent. If you replaced the "
                "certificate, run install.sh --trust-new-certificate"
            )
        return connection

    def _get_locked(self, path: str) -> bytes:
        if self._clock() < self._blocked_until:
            raise AuthError("appliance rejected the login; waiting before trying again")
        connection = None
        try:
            connection = self._connect()
            connection.request("GET", path, headers=self._headers)
            response = connection.getresponse()
            body = response.read(MAX_RESPONSE + 1)
        except (OSError, http.client.HTTPException) as exc:
            raise ApplianceError(f"cannot reach the appliance: {exc}") from exc
        finally:
            if connection is not None:
                connection.close()
        if response.status in (401, 403):
            self._blocked_until = self._clock() + AUTH_COOLDOWN
            raise AuthError("appliance rejected the login")
        if response.status != 200:
            raise ApplianceError(f"appliance answered HTTP {response.status}")
        if len(body) > MAX_RESPONSE:
            raise ApplianceError("appliance response was too large")
        return body

    def _acquire(self) -> None:
        if not self._lock.acquire(timeout=self._timeout):
            raise ApplianceError("appliance is busy")

    def _query(self, query: str) -> bytes:
        self._acquire()
        try:
            return self._get_locked("/xmlQuery.priv?QUERY=" + urllib.parse.quote(query))
        finally:
            self._lock.release()

    def read(self, start_ms: int, end_ms: int) -> Reading:
        return parse_reading(self._query(reading_query(start_ms, end_ms)))

    def cameras(self) -> list[Camera]:
        return parse_cameras(self._query(CAMERA_QUERY))

    def frame(self, camera: str, resolution: str, max_age: float = 1.0) -> bytes:
        """Return a JPEG; simultaneous viewers share one appliance request."""
        if not ID_RE.fullmatch(camera) or not RES_RE.fullmatch(resolution):
            raise ValueError("bad camera or resolution")
        key = (camera, resolution)
        self._acquire()
        try:
            cached = self._frames.get(key)
            if cached and self._clock() - cached[0] < max_age:
                return cached[1]
            image = self._get_locked(f"/images/{camera}/{resolution}/campic.jpg")
            if not image.startswith(b"\xff\xd8"):
                raise ApplianceError("appliance did not return a JPEG")
            self._frames[key] = (self._clock(), image)
            return image
        finally:
            self._lock.release()
