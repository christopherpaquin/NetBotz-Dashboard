"""Changing settings in the NetBotz itself.

Only the fields listed here can change. A setting is always replaced as a whole
by the appliance, so every other field is sent back exactly as it was read, and
a section with a field of an unexpected kind is refused rather than guessed at.
"""

from __future__ import annotations

import copy
import hashlib
import hmac
import ipaddress
import json
import logging
import re
import threading
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .client import ApplianceError, Client, OutcomeUnknown
from .store import Store

log = logging.getLogger(__name__)
CONFIRM_SECONDS = 10
HOST_RE = re.compile(
    r"(?=.{1,253}$)[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*"
)
DOMAIN_RE = re.compile(r"\.?[A-Za-z0-9-]{1,63}(\.[A-Za-z0-9-]{1,63})*")


class ConfigRefused(ValueError):
    """The change was not made; the text says why."""


class Stale(ConfigRefused):
    """The appliance's settings are not what the page showed."""


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    kind: str  # bool, host, address, domain, or text


@dataclass(frozen=True)
class Section:
    title: str
    varid: str
    fields: tuple[Field, ...]
    class_name: str = ""
    slot: str = ""  # a detail of varid instead of a setting of its own


# The location keys are the ones seen on a real unit.
SECTIONS = {
    "ntp": Section(
        "Time servers",
        "nbNTP",
        (
            Field("enable", "Set the clock from time servers", "bool"),
            Field("ntp1", "First time server", "host"),
            Field("ntp2", "Second time server", "host"),
            Field("ntp3", "Third time server", "host"),
        ),
        class_name="nbNTPSettings",
    ),
    "dns": Section(
        "DNS",
        "nbDNS",
        (
            Field("dns1", "First DNS server", "address"),
            Field("dns2", "Second DNS server", "address"),
            Field("dns3", "Third DNS server", "address"),
            Field("domain", "Domain", "domain"),
        ),
        class_name="nbDNSSettings",
    ),
    "location": Section(
        "Location and contact",
        "nbBaseEnclosure",
        (
            Field("LOCATION", "Location", "text"),
            Field("CONTACT", "Contact", "text"),
            Field("ROOM", "Room", "text"),
            Field("ROOMROW", "Row in room", "text"),
            Field("ADDRESS1", "Address", "text"),
            Field("CITY", "City", "text"),
            Field("STATE", "State or province", "text"),
            Field("COUNTRY", "Country", "text"),
            Field("LATITUDE", "Latitude", "text"),
            Field("LONGITUDE", "Longitude", "text"),
            Field("NOTES", "Notes", "text"),
        ),
        slot="nbLocationData",
    ),
}
NETWORK = (
    ("hostname", "Host name"), ("ip", "Address"), ("subnet", "Subnet mask"),
    ("gateway", "Gateway"), ("usedhcp", "Uses DHCP"),
)  # fmt: skip


def check(field: Field, value: Any) -> str | bool:
    """A valid value, tidied. Raises ConfigRefused."""
    if field.kind == "bool":
        if not isinstance(value, bool):
            raise ConfigRefused(f"{field.label}: must be on or off")
        return value
    if not isinstance(value, str):
        raise ConfigRefused(f"{field.label}: must be text")
    text = value.strip()
    if not text:
        return ""
    if len(text) > 200 or not text.isprintable():
        raise ConfigRefused(f"{field.label}: use at most 200 characters on one line")
    if field.kind in ("address", "host"):
        try:
            return str(ipaddress.ip_address(text))
        except ValueError:
            if field.kind == "address" or re.fullmatch(r"[0-9.]+", text):
                raise ConfigRefused(f"{field.label}: {text[:60]} is not an IP address") from None
        if not HOST_RE.fullmatch(text):
            raise ConfigRefused(f"{field.label}: {text[:60]} is not a host name or IP address")
    elif field.kind == "domain" and not DOMAIN_RE.fullmatch(text):
        raise ConfigRefused(f"{field.label}: {text[:60]} is not a domain")
    return text


def _struct(section: Section, client: Client) -> ET.Element:
    """The setting as the appliance has it now, checked to be of a known kind."""
    variable = client.variable(section.varid)
    struct = variable.find("struct-val")
    if section.slot:
        detail = variable.find(f"metadata[@slotid='{section.slot}']")
        if detail is not None and [e.tag for e in detail] != ["struct-val"]:
            raise ConfigRefused("this NetBotz stores this setting in a way we do not know")
        if detail is not None:
            struct = detail[0]
        elif len(variable):  # it exists, but this detail was never filled in
            struct = ET.Element("struct-val")
    if struct is None or struct.get("isnull") == "yes":
        raise ConfigRefused("this NetBotz does not have this setting")
    seen = set()
    for element in struct:
        plain = len(element) == 1 and element[0].tag in ("string-val", "bool-val")
        if element.tag != "struct-element" or not plain or len(element[0]):
            raise ConfigRefused("this NetBotz stores this setting in a way we do not know")
        seen.add(element.get("fieldid"))
    if len(seen) != len(struct) or (
        not section.slot and not {f.key for f in section.fields} <= seen
    ):
        raise ConfigRefused("this NetBotz stores this setting in a way we do not know")
    return struct


def _values(section: Section, struct: ET.Element) -> dict[str, str | bool]:
    found = {e.get("fieldid"): e[0] for e in struct}
    values: dict[str, str | bool] = {}
    for field in section.fields:
        element = found.get(field.key)
        if field.kind == "bool":
            if element is None or element.tag != "bool-val":
                raise ConfigRefused("this NetBotz stores this setting in a way we do not know")
            values[field.key] = element.get("val") == "true"
        else:
            if element is not None and element.tag != "string-val":
                raise ConfigRefused("this NetBotz stores this setting in a way we do not know")
            values[field.key] = (element.text or "").strip() if element is not None else ""
    return values


def _version(struct: ET.Element) -> str:
    """Identifies everything in the setting, including fields we do not show."""
    parts = sorted(
        (e.get("fieldid") or "", e[0].tag, e[0].get("val") or "", e[0].text or "") for e in struct
    )
    return hashlib.sha256(repr(parts).encode()).hexdigest()[:16]


def _request(section: Section, struct: ET.Element, values: dict[str, str | bool]) -> str:
    new = ET.Element("struct-val")
    known = {f.key: f for f in section.fields}
    present = set()
    for element in struct:
        key = element.get("fieldid") or ""
        present.add(key)
        if key not in known:
            new.append(copy.deepcopy(element))
        elif not section.slot or values[key] != "":
            _add(new, known[key], values[key])
    for key, field in known.items():
        if key not in present and values[key] != "":
            _add(new, field, values[key])
    root = ET.Element("variable-write")
    if section.slot:
        add = ET.SubElement(root, "meta-add", updateifexists="yes", varid=section.varid)
        ET.SubElement(add, "metadata", slotid=section.slot).append(new)
    else:
        add = ET.SubElement(root, "variable-add", updateifexists="yes")
        attributes = {
            "varid": section.varid, "class": section.class_name,
            "classpath": f"/{section.class_name}", "persistent": "yes",
        }  # fmt: skip
        ET.SubElement(add, "variable", attributes).append(new)
    return ET.tostring(root, encoding="unicode")


def _add(struct: ET.Element, field: Field, value: str | bool) -> None:
    element = ET.SubElement(struct, "struct-element", fieldid=field.key)
    if field.kind == "bool":
        ET.SubElement(element, "bool-val", val="true" if value else "false")
    else:
        ET.SubElement(element, "string-val").text = str(value)


def _accepted(document: bytes, varid: str) -> bool:
    """Whether the appliance says that it made the change. Failures come back
    as results too, with status 200."""
    try:
        root = ET.fromstring(document)
    except ET.ParseError as exc:
        raise OutcomeUnknown("the NetBotz gave an unclear answer") from exc
    results = root.findall("variable-write-result")
    if root.tag != "variable-write-results" or not results:
        raise OutcomeUnknown("the NetBotz gave an unclear answer")
    if any(r.get("result") for r in results):
        return False
    done = {r.get("op") for r in results}
    if "transaction" not in done or not any(r.get("varid") == varid for r in results):
        raise OutcomeUnknown("the NetBotz gave an unclear answer")
    return True


class ApplianceConfig:
    """Reads and changes the settings of one unit."""

    def __init__(
        self,
        client: Client,
        store: Store,
        now_ms: Callable[[], int] = lambda: time.time_ns() // 1_000_000,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._client, self._store, self._now, self._sleep = client, store, now_ms, sleep
        self._lock = threading.Lock()

    def read(self) -> dict[str, Any]:
        sections = {}
        for name, section in SECTIONS.items():
            shown: dict[str, Any] = {
                "title": section.title,
                "fields": [
                    {"key": f.key, "label": f.label, "kind": f.kind} for f in section.fields
                ],
            }
            try:
                struct = _struct(section, self._client)
                shown.update(values=_values(section, struct), version=_version(struct))
            except ConfigRefused as exc:
                shown["problem"] = str(exc)
            sections[name] = shown
        return {
            "sections": sections,
            "network": self._network(),
            "changes": self._store.config_changes(),
        }

    def _network(self) -> list[dict[str, str]]:
        try:
            struct = self._client.variable("nbIPInterface_eth0").find("struct-val")
        except ConfigRefused:
            return []
        found = {e.get("fieldid"): e[0] for e in (struct if struct is not None else ()) if len(e)}
        facts = []
        for key, label in NETWORK:
            if (element := found.get(key)) is not None:
                value = {"true": "Yes", "false": "No"}.get(element.get("val") or "")
                facts.append({"label": label, "value": value or (element.text or "").strip()})
        return facts

    def save(self, name: Any, version: Any, values: Any) -> dict[str, Any]:
        section = SECTIONS.get(name) if isinstance(name, str) else None
        if section is None or not isinstance(values, dict):
            raise ConfigRefused("unknown setting")
        if set(values) != {f.key for f in section.fields}:
            raise ConfigRefused("the page sent an incomplete form")
        wanted = {f.key: check(f, values[f.key]) for f in section.fields}
        if name == "ntp" and wanted["enable"] and not (
            wanted["ntp1"] or wanted["ntp2"] or wanted["ntp3"]
        ):  # fmt: skip
            raise ConfigRefused("Enter at least one time server, or turn time servers off")
        if not self._lock.acquire(blocking=False):
            raise Stale("Another change is still being saved. Try again in a moment.")
        try:
            return self._save(name, section, version, wanted)
        finally:
            self._lock.release()

    def _save(
        self, name: str, section: Section, version: Any, wanted: dict[str, str | bool]
    ) -> dict[str, Any]:
        struct = _struct(section, self._client)
        before = _values(section, struct)
        if version != _version(struct):
            raise Stale("The settings changed in the meantime. Reload them and try again.")
        if wanted == before:
            raise ConfigRefused("Nothing was changed")
        request = _request(section, struct, wanted)
        # Logged before it is sent: if that fails, so does the change, and a
        # crash in between leaves a record that says the outcome is unknown.
        number = self._store.begin_config_change(
            self._now(), name, json.dumps(before), json.dumps(wanted)
        )
        outcome, after = "unknown", None
        try:
            if _accepted(self._client.write(request), section.varid):
                outcome = "not confirmed"
                after = self._read_back(section, wanted)
                if after == wanted:
                    outcome = "confirmed"
            else:
                outcome = "rejected"
        except OutcomeUnknown as exc:
            log.warning("change of %s: %s", name, exc)
        except ApplianceError:
            outcome = "not sent"
            raise
        finally:
            try:
                self._store.end_config_change(
                    number, outcome, None if after is None else json.dumps(after)
                )
            except Exception:
                log.exception("could not log the outcome of change %d", number)
        log.info("NetBotz setting %s changed: %s", name, outcome)
        return {"outcome": outcome}

    def _read_back(
        self, section: Section, wanted: dict[str, str | bool]
    ) -> dict[str, str | bool] | None:
        after = None
        for _ in range(CONFIRM_SECONDS // 2):
            self._sleep(2)
            try:
                after = _values(section, _struct(section, self._client))
            except (ApplianceError, ConfigRefused):
                continue  # it may be busy applying the change
            if after == wanted:
                break
        return after


class AdminDenied(Exception):
    def __init__(self, message: str, status: int = 403) -> None:
        super().__init__(message)
        self.status = status


class AdminGate:
    """Checks the separate administrator password, for all units together."""

    LIMIT, WINDOW = 5, 300.0

    def __init__(self, password: str, clock: Callable[[], float] = time.monotonic) -> None:
        self._password, self._clock = password.encode(), clock
        self._lock = threading.Lock()
        self._failures: list[float] = []

    @property
    def enabled(self) -> bool:
        return bool(self._password)

    def check(self, given: Any) -> None:
        if not self.enabled:
            raise AdminDenied("Configuration is turned off. Run ./install.sh --set-admin-password")
        with self._lock:
            now = self._clock()
            self._failures = [t for t in self._failures if now - t < self.WINDOW]
            if len(self._failures) >= self.LIMIT:
                raise AdminDenied("Too many wrong passwords. Wait five minutes.", 429)
            correct = isinstance(given, str) and hmac.compare_digest(
                given.encode("utf-8", "replace"), self._password
            )
            if not correct:
                self._failures.append(now)
        if not correct:
            raise AdminDenied("Wrong administrator password")
