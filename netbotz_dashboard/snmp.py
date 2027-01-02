"""A very small SNMP v1/v2c reader: enough for network counters, GET only."""

from __future__ import annotations

import hashlib
import json
import secrets
import socket
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any

from .client import Sensor

IF_DESCR, IF_SPEED, IF_OPER = "1.3.6.1.2.1.2.2.1.2", "1.3.6.1.2.1.2.2.1.5", "1.3.6.1.2.1.2.2.1.8"
IF_IN, IF_IN_ERR = "1.3.6.1.2.1.2.2.1.10", "1.3.6.1.2.1.2.2.1.14"
IF_OUT, IF_OUT_ERR = "1.3.6.1.2.1.2.2.1.16", "1.3.6.1.2.1.2.2.1.20"
UPTIME, DESCR = "1.3.6.1.2.1.1.3.0", "1.3.6.1.2.1.1.1.0"
GET, GET_NEXT, RESPONSE = 0xA0, 0xA1, 0xA2
COLUMNS = (IF_SPEED, IF_OPER, IF_IN, IF_OUT, IF_IN_ERR, IF_OUT_ERR)
RATE_KIND = "snmpRate"
MIN_SECONDS = 25
QUIET_SECONDS = 60


class SnmpError(Exception):
    """No usable SNMP answer."""


def _tlv(tag: int, body: bytes) -> bytes:
    size = len(body)
    if size < 128:
        return bytes([tag, size]) + body
    length = size.to_bytes((size.bit_length() + 7) // 8, "big")
    return bytes([tag, 0x80 | len(length)]) + length + body


def _integer(value: int) -> bytes:
    return _tlv(2, value.to_bytes(value.bit_length() // 8 + 1, "big", signed=True))


def _encode_oid(oid: str) -> bytes:
    first, second, *rest = (int(p) for p in oid.split("."))
    out = bytearray([first * 40 + second])
    for part in rest:
        chunk = [part & 0x7F]
        while part := part >> 7:
            chunk.append(0x80 | (part & 0x7F))
        out += bytes(reversed(chunk))
    return _tlv(6, bytes(out))


def _decode_oid(body: bytes) -> str:
    parts, value = [body[0] // 40, body[0] % 40], 0
    for byte in body[1:]:
        value = value << 7 | (byte & 0x7F)
        if not byte & 0x80:
            parts.append(value)
            value = 0
    return ".".join(map(str, parts))


def _take(data: bytes) -> tuple[int, bytes, bytes]:
    """Split off one element: (tag, body, remainder)."""
    size, start = data[1], 2
    if size & 0x80:
        start = 2 + (size & 0x7F)
        size = int.from_bytes(data[2:start], "big")
    if len(data) < start + size:
        raise IndexError("truncated")
    return data[0], data[start : start + size], data[start + size :]


def request(version: int, community: str, kind: int, number: int, oids: list[str]) -> bytes:
    binds = b"".join(_tlv(0x30, _encode_oid(o) + _tlv(5, b"")) for o in oids)
    pdu = _tlv(kind, _integer(number) + _integer(0) + _integer(0) + _tlv(0x30, binds))
    return _tlv(0x30, _integer(version) + _tlv(4, community.encode()) + pdu)


def parse(data: bytes, number: int) -> dict[str, int | bytes | None]:
    """Values by OID. Raises SnmpError on anything unexpected."""
    try:
        _, message, _ = _take(data)
        _, _, rest = _take(message)
        _, _, rest = _take(rest)
        tag, pdu, _ = _take(rest)
        _, answered, pdu = _take(pdu)
        _, status, pdu = _take(pdu)
        _, _, pdu = _take(pdu)
        _, binds, _ = _take(pdu)
        if tag != RESPONSE or int.from_bytes(answered, "big", signed=True) != number:
            raise SnmpError("unexpected answer")
        if int.from_bytes(status, "big"):
            raise SnmpError("the appliance does not have that value")
        values: dict[str, int | bytes | None] = {}
        while binds:
            _, bind, binds = _take(binds)
            _, name, bind = _take(bind)
            kind, body, _ = _take(bind)
            value: int | bytes | None = None
            if kind == 2:
                value = int.from_bytes(body, "big", signed=True)
            elif kind in (0x41, 0x42, 0x43, 0x46):
                value = int.from_bytes(body, "big")
            elif kind == 4:
                value = body
            values[_decode_oid(name)] = value
        return values
    except (IndexError, ValueError) as exc:
        raise SnmpError("malformed answer") from exc


class Snmp:
    def __init__(self, host: str, port: int, community: str, version: int, timeout: float = 4.0):
        self._address, self._community = (host, port), community
        self._version, self._timeout = version - 1, timeout

    def _ask(self, kind: int, oids: list[str]) -> dict[str, int | bytes | None]:
        number = secrets.randbelow(2**31 - 1) + 1
        packet = request(self._version, self._community, kind, number, oids)
        try:
            family, _, _, _, address = socket.getaddrinfo(*self._address, type=socket.SOCK_DGRAM)[0]
            with socket.socket(family, socket.SOCK_DGRAM) as link:
                link.settimeout(self._timeout)
                link.connect(address)
                link.send(packet)
                return parse(link.recv(65535), number)
        except OSError as exc:
            raise SnmpError(f"no SNMP answer: {exc}") from exc

    def get(self, *oids: str) -> dict[str, int | bytes | None]:
        return self._ask(GET, list(oids))

    def column(self, oid: str, limit: int = 64) -> dict[str, int | bytes | None]:
        found: dict[str, int | bytes | None] = {}
        at = oid
        for _ in range(limit):
            ((name, value),) = self._ask(GET_NEXT, [at]).items()
            if not name.startswith(oid + ".") or name == at:
                break
            found[name[len(oid) + 1 :]], at = value, name
        return found


@dataclass
class Interface:
    name: str
    speed: int
    up: bool
    received: int
    sent: int
    errors: int


class NetworkMonitor:
    """Turns interface counters into rates."""

    def __init__(self, snmp: Snmp, clock: Callable[[], float] = time.monotonic) -> None:
        self._snmp, self._clock = snmp, clock
        self._index: str | None = None
        self._name = ""
        # (local clock, uptime, received, sent)
        self._seen: tuple[float, int, int, int] | None = None
        self._anchor: tuple[float, int, int, int] | None = None
        self._changed = 0.0
        self._quiet = False
        self.status: dict[str, Any] = {"ok": False, "error": "starting"}

    def _find(self) -> str:
        names = {
            i: v.decode("ascii", "replace")
            for i, v in self._snmp.column(IF_DESCR).items()
            if isinstance(v, bytes)
        }
        for index, name in names.items():
            if name.startswith(("eth", "en")):
                self._name = name
                return index
        raise SnmpError("no Ethernet interface found")

    def poll(self, now_ms: int) -> list[Sensor]:
        """New rates for the store, or nothing if there are none yet.

        The appliance refreshes its counters only about every 15 seconds, so a
        rate is measured from one refresh to another, at least MIN_SECONDS
        apart. Polling often keeps the time of each refresh accurate.
        """
        try:
            if self._index is None:
                self._index = self._find()
            names = [f"{o}.{self._index}" for o in COLUMNS]
            values = self._snmp.get(UPTIME, *names)
            numbers = [values.get(o) for o in (UPTIME, *names)]
            if not all(isinstance(n, int) for n in numbers):
                raise SnmpError("incomplete answer")
        except SnmpError as exc:
            self._index = self._anchor = self._seen = None
            self._quiet = False
            lost = self.status["ok"]
            self.status = {"ok": False, "error": str(exc)}
            return self._sensors(now_ms, None, None) if lost else []
        uptime, speed, oper, received, sent, in_err, out_err = (int(n or 0) for n in numbers)
        link = Interface(self._name, speed, oper == 1, received, sent, in_err + out_err)
        self.status = {
            "ok": True, "error": None, "started_ms": now_ms - uptime * 10, **asdict(link),
        }  # fmt: skip
        now = (self._clock(), uptime, received, sent)
        before, self._seen = self._seen, now
        if before and uptime < before[1]:  # restarted: the counters began again
            self._anchor, self._changed, self._quiet = None, now[0], False
            return self._sensors(now_ms, None, None)
        if before is None:
            self._changed = now[0]
            return []
        if now[2:] == before[2:]:
            # Unchanged for several refreshes means no traffic, not a late one.
            if self._quiet or now[0] - self._changed < QUIET_SECONDS:
                return []
            self._quiet, self._anchor = True, now
            return self._sensors(now_ms, 0.0, 0.0)
        self._changed, self._quiet = now[0], False
        if self._anchor is None:
            self._anchor = now
            return []
        seconds = now[0] - self._anchor[0]
        if seconds < MIN_SECONDS:
            return []
        # Counters are 32 bits wide and wrap around.
        rates = [(now[i] - self._anchor[i]) % 2**32 * 8 / seconds for i in (2, 3)]
        self._anchor = now
        if speed and max(rates) > speed * 1.5:
            return []
        return self._sensors(now_ms, *rates)

    @staticmethod
    def _sensors(now_ms: int, received: float | None, sent: float | None) -> list[Sensor]:
        return [
            Sensor(f"snmp.{key}", label, RATE_KIND, "snmp", "bit/s", [], [(now_ms, value)])
            for key, label, value in (
                ("received", "Network received", received),
                ("sent", "Network sent", sent),
            )
        ]


class SnmpChoice:
    """Which community and port to use for a unit: those of .env, or those set
    later from the dashboard. Editing .env makes it count again.

    New ones are used only once they are seen to work. Until then they are
    pending, because the unit may be restarting, or its answer was lost.
    """

    KEY = "snmp"

    def __init__(
        self, store: Any, community: str, port: int, probe: Callable[[str, int], bool]
    ) -> None:
        self._store, self._probe = store, probe
        self._env = hashlib.sha256(f"{community} {port}".encode()).hexdigest()
        self._lock = threading.Lock()
        self.community, self.port = community, port
        self.pending: tuple[str, int] | None = None
        self._before: tuple[str, int] | None = None
        saved = json.loads(store.get(self.KEY) or "{}")
        if saved.get("env") == self._env:
            self.community, self.port = str(saved["community"]), int(saved["port"])
            if saved.get("pending"):
                self.pending = (str(saved["pending"][0]), int(saved["pending"][1]))

    def expect(self, community: str | None, port: int) -> None:
        """Take note of settings before they are sent to the unit, so that they
        are not lost if this program stops. None means the same community as
        before, which can itself still be pending."""
        with self._lock:
            self._before = self.pending
            latest = self.pending[0] if self.pending else self.community
            new = (latest if community is None else community, port)
            self.pending = None if new == (self.community, self.port) else new
            self._save()

    def forget(self) -> None:
        """The unit did not take the settings of the last `expect`."""
        with self._lock:
            self.pending = self._before
            self._save()

    def settle(self) -> bool:
        """Use the pending settings if they work now."""
        with self._lock:
            if not self.pending or not self.pending[0] or not self._probe(*self.pending):
                return False
            (self.community, self.port), self.pending = self.pending, None
            self._save()
            return True

    def _save(self) -> None:
        value = {
            "env": self._env, "community": self.community, "port": self.port,
            "pending": self.pending,
        }  # fmt: skip
        self._store.put(self.KEY, json.dumps(value))
