"""Client for the NetBotz appliance's web interface.

Four kinds of request exist here: `variable-query` reads, camera stills, tests of
an alert or of the mail server, which really play a sound or send a message, and
`write`, which changes settings. Only appliance_config and appliance_alerting use
the last one.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import http.client
import re
import socket
import ssl
import threading
import time
import urllib.parse
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field

MAX_RESPONSE = 8 * 1024 * 1024
AUTH_COOLDOWN = 300.0
STREAM_PATIENCE = 15.0  # seconds for one complete picture
ID_RE = re.compile(r"[A-Za-z0-9_.\-]{1,128}")
RES_RE = re.compile(r"\d{2,4}x\d{2,4}")


class ApplianceError(Exception):
    """The appliance could not be read."""


class OutcomeUnknown(ApplianceError):
    """A change was sent, but whether it was made is not known. It must not be
    sent again blindly."""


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
class Sound:
    """An audio alert action configured on the appliance."""

    id: str
    label: str


@dataclass
class Reading:
    device_now: int
    sensors: list[Sensor]
    alerting: set[str]
    # Enclosure id -> (label, state): 0 disconnected, 1 error, 2 normal, None unknown
    pods: dict[str, tuple[str, int | None]] = field(default_factory=dict)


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
    pods: dict[str, tuple[str, int | None]] = {}
    for variable in root.findall("variable"):
        varid = variable.get("varid", "")
        path = variable.get("classpath", "")
        if varid == "nbSensorSet_Alerting":
            alerting = {_text(v) for v in variable.iterfind("varid-list-val/varid-val")}
            continue
        if path.startswith("/nbEnclosure") and len(variable):
            state = _number(variable[0])
            label = " ".join((_text(_slot(variable, "nbLabel")) or varid).split())
            pods[varid] = (label, int(state) if state in (0, 1, 2) else None)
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
    return Reading(int(root.get("now", "0")), sensors, alerting, pods)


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


AUDIO_ACTIONS = {"nbAlertActCls_nbPlayAudioAlert", "nbAlertActCls_nbPlayCustAudioAlert"}


def parse_sounds(document: bytes) -> list[Sound]:
    """Only actions that play audio: others would send e-mail, SMS, and so on."""
    return [
        Sound(v.get("varid", ""), _text(_slot(v, "nbLabel")) or v.get("varid", ""))
        for v in _root(document).findall("variable")
        if v.get("classpath", "").startswith("/nbAlertAction")
        and _text(_slot(v, "nbAlertActionCls")) in AUDIO_ACTIONS
        and ID_RE.fullmatch(v.get("varid", ""))
    ]


def reading_query(start_ms: int, end_ms: int) -> str:
    slots = "".join(
        f'<incmeta slotid="{s}"/>' for s in ("nbLabel", "nbUnitsID", "nbEnum", "nbEncID")
    )
    return (
        '<variable-query incnewlist="yes">'
        f'<result-filter inchistrange="{start_ms}:{end_ms}">{slots}</result-filter>'
        '<type-class-query class="nbSensor"/>'
        '<result-filter><incmeta slotid="nbLabel"/></result-filter>'
        '<type-class-query class="nbEnclosure"/><id-query varid="nbSensorSet_Alerting"/>'
        "</variable-query>"
    )


CAMERA_QUERY = (
    '<variable-query><result-filter incguid="yes"><incmeta slotid="nbLabel"/>'
    '<incmeta slotid="nbEncID"/><incmeta slotid="nbCameraModeRes"/></result-filter>'
    '<type-class-query class="nbCamera"/><type-class-query class="nbEnclosure"/>'
    "</variable-query>"
)


# incvalue="no" leaves out the actions' own settings, which hold addresses and
# passwords that this program has no use for.
SOUND_QUERY = (
    '<variable-query><result-filter incvalue="no"><incmeta slotid="nbLabel"/>'
    '<incmeta slotid="nbAlertActionCls"/></result-filter>'
    '<type-class-query class="nbAlertAction"/></variable-query>'
)


PRODUCT_QUERY = (
    '<variable-query><result-filter incvalue="no"><incmeta slotid="nbProductData"/>'
    '</result-filter><id-query varid="nbBaseEnclosure"/></variable-query>'
)


def parse_product(document: bytes) -> dict[str, str]:
    """Model details; whatever the appliance leaves out is an empty string."""
    fields = {
        e.get("fieldid"): _text(e[0])
        for e in _root(document).iterfind(".//struct-element")
        if len(e)
    }
    firmware = re.match(r"V?(\d+(?:_\d+)*?)(?:_\d{8}.*)?$", fields.get("appversion", ""))
    return {
        "model": fields.get("model", ""),
        "name": fields.get("fullmodel", ""),
        "firmware": firmware[1].replace("_", ".") if firmware else fields.get("appversion", ""),
    }


class Stream:
    """Pictures from an answer that never ends. Each is a part of its own, and is
    complete once the next boundary arrives. `cancel` ends it from another thread: at
    once, or while still connecting, after the timeout of the client at the latest."""

    def __init__(self, client: Client, path: str) -> None:
        self._client, self._path = client, path
        self._socket: socket.socket | None = None
        self._lock = threading.Lock()
        self._cancelled = False

    def __iter__(self) -> Iterator[bytes]:
        connection = None
        try:
            connection = self._client.open_stream(self._path)
            with self._lock:
                # Kept here, because the connection lets go of it once the answer starts
                self._socket = connection.sock
                if self._cancelled:
                    return
            response = connection.getresponse()
            self._client.check_stream(response.status)
            yield from self._frames(response)
        except (OSError, ValueError, AttributeError, http.client.HTTPException) as exc:
            # Cutting a connection off while it is being read can look like any of these.
            if not self._cancelled:
                raise ApplianceError(f"cannot reach the appliance: {exc}") from exc
        finally:
            with self._lock:
                self._socket = None
            if connection is not None:
                connection.close()

    def cancel(self) -> None:
        with self._lock:
            self._cancelled = True
            if self._socket is not None:
                with contextlib.suppress(OSError, ValueError):
                    self._socket.shutdown(socket.SHUT_RDWR)

    def _frames(self, response: http.client.HTTPResponse) -> Iterator[bytes]:
        match = re.search(r'boundary="?([^";]{1,70})"?', response.getheader("Content-Type") or "")
        if match is None:
            raise ApplianceError("appliance did not return a live view")
        boundary, buffer, since = b"--" + match[1].encode(), b"", time.monotonic()
        while (data := response.read1(65536)) and not self._cancelled:
            buffer += data
            *parts, buffer = buffer.split(boundary)
            for part in parts:
                start = part.find(b"\xff\xd8")
                if start >= 0:
                    yield part[start:].rstrip(b"\r\n")
                    since = time.monotonic()
            if len(buffer) > MAX_RESPONSE:
                raise ApplianceError("appliance response was too large")
            if time.monotonic() - since > STREAM_PATIENCE:
                raise ApplianceError("the camera sends no pictures")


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

    def product(self) -> dict[str, str]:
        return parse_product(self._query(PRODUCT_QUERY))

    def variable(self, varid: str) -> ET.Element:
        """One variable with all its details."""
        if not ID_RE.fullmatch(varid):
            raise ValueError("bad variable id")
        root = _root(
            self._query(
                "<variable-query><result-filter><incmeta/></result-filter>"
                f'<id-query varid="{varid}"/></variable-query>'
            )
        )
        found = root.find(f"variable[@varid='{varid}']")
        return found if found is not None else ET.Element("variable")

    def everything(self) -> bytes:
        """All variables with all details: about 1 MB. Only for a survey."""
        return self._query(
            "<variable-query><result-filter><incmeta/></result-filter>"
            '<type-class-query class=""/></variable-query>'
        )

    def classes(self, names: Iterable[str]) -> tuple[int, list[ET.Element]]:
        """The appliance's clock, and all variables of these classes with details."""
        asked = "".join(f'<type-class-query class="{n}"/>' for n in names)
        root = _root(
            self._query(
                f"<variable-query><result-filter><incmeta/></result-filter>{asked}</variable-query>"
            )
        )
        return int(root.get("now", "0")), root.findall("variable")

    def users_of(self, varid: str) -> list[str]:
        """What else in the whole appliance mentions this id. Alerts that are over do
        so for another day, but need nothing any more."""
        users = []
        for variable in _root(self.everything()).findall("variable"):
            over = _slot(variable, "nbErrorResolved")
            if over is not None and over.get("val") == "true":
                continue
            words = {w for e in variable.iter() for w in re.split(r"[\s,;]+", e.text or "")}
            if varid in words and variable.get("varid") != varid:
                label = " ".join(_text(_slot(variable, "nbLabel")).split())
                users.append(label or variable.get("varid", ""))
        return sorted(users)

    def write(self, change: str) -> bytes:
        """Send a change once and return the appliance's answer."""
        self._acquire()
        connection = None
        try:
            if self._clock() < self._blocked_until:
                raise AuthError("appliance rejected the login; waiting before trying again")
            try:
                connection = self._connect()
            except OSError as exc:
                raise ApplianceError(f"cannot reach the appliance: {exc}") from exc
            form = {"Content-Type": "application/x-www-form-urlencoded"}
            body = urllib.parse.urlencode({"WRITE": change})
            try:
                connection.request(
                    "POST", "/xmlWrite", body=body, headers={**self._headers, **form}
                )
                response = connection.getresponse()
                answer = response.read(MAX_RESPONSE)
            except (OSError, http.client.HTTPException) as exc:
                raise OutcomeUnknown("the connection broke after the change was sent") from exc
            if response.status in (401, 403):
                self._blocked_until = self._clock() + AUTH_COOLDOWN
                raise AuthError("appliance rejected the login")
            if response.status != 200:
                raise OutcomeUnknown(f"the appliance answered HTTP {response.status}")
            return answer
        finally:
            if connection is not None:
                connection.close()
            self._lock.release()

    def sounds(self) -> list[Sound]:
        return parse_sounds(self._query(SOUND_QUERY))

    def play(self, sound: str) -> None:
        """Play an audio alert. Checks with the appliance first that the action
        still is one, because it can be edited there at any time."""
        if sound not in {s.id for s in self.sounds()}:
            raise ApplianceError("that audio alert no longer exists on the appliance")
        self.test_action(sound)

    def test_action(self, action: str) -> None:
        """Carry out an alert action now. The caller checks what it does."""
        if not ID_RE.fullmatch(action):
            raise ValueError("bad action id")
        self._test(f"/testalertact?ACT_ID={action}")

    def test_email(self, address: str) -> None:
        """Send a test e-mail through the mail server set in the appliance."""
        self._test(f"/test-email?TARGET={urllib.parse.quote(address, safe='@')}")

    def test_report(self, report: str) -> None:
        """Send a periodic report now. The caller checks that it is one."""
        if not ID_RE.fullmatch(report):
            raise ValueError("bad report id")
        self._test(f"/testperiodic?ACT_ID={report}")

    def capture(self, file_set: str, number: int) -> bytes:
        """A picture or graph that belongs to an alert of the appliance."""
        if not ID_RE.fullmatch(file_set) or number < 0:
            raise ValueError("bad picture")
        self._acquire()
        try:
            return self._get_locked(f"/capture/{file_set}/file{number:d}.jpg")
        finally:
            self._lock.release()

    def stream(self, camera: str, resolution: str) -> Stream:
        """Pictures as fast as the camera sends them. This has a connection of its own,
        so readings go on meanwhile."""
        if not ID_RE.fullmatch(camera) or not RES_RE.fullmatch(resolution):
            raise ValueError("bad camera or resolution")
        return Stream(self, f"/imgstreams/{camera}/{resolution}/campic.jpg?interval=100")

    def open_stream(self, path: str) -> http.client.HTTPConnection:
        if self._clock() < self._blocked_until:
            raise AuthError("appliance rejected the login; waiting before trying again")
        connection = self._connect()
        connection.request("GET", path, headers=self._headers)
        return connection

    def check_stream(self, status: int) -> None:
        if status in (401, 403):
            self._blocked_until = self._clock() + AUTH_COOLDOWN
            raise AuthError("appliance rejected the login")
        if status != 200:
            raise ApplianceError(f"appliance answered HTTP {status}")

    def _test(self, path: str) -> None:
        self._acquire()
        try:
            self._get_locked(path)
        finally:
            self._lock.release()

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
