"""Changing settings in the NetBotz itself.

Only the fields listed here can change. Most settings are updated by sending the
changed fields alone, and the appliance keeps the rest, including passwords that
it never shows. A detail such as the location is replaced as a whole, so there
every other field is sent back exactly as it was read.
"""

from __future__ import annotations

import copy
import hashlib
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
PROBE_SECONDS = 25
HOST_RE = re.compile(
    r"(?=.{1,253}$)[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*"
)
DOMAIN_RE = re.compile(r"\.?[A-Za-z0-9-]{1,63}(\.[A-Za-z0-9-]{1,63})*")


class ConfigRefused(ValueError):
    """The change was not made; the text says why."""


class Stale(ConfigRefused):
    """The appliance's settings are not what the page showed."""


# How the appliance stores each kind of field
TAGS = {
    "bool": "bool-val", "host": "string-val", "address": "string-val", "domain": "string-val",
    "text": "string-val", "port": "u32-val", "community": "password-val",
}  # fmt: skip


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    kind: str  # a key of TAGS


@dataclass(frozen=True)
class Section:
    title: str
    varid: str
    fields: tuple[Field, ...]
    class_name: str = ""
    slot: str = ""  # a detail of varid instead of a setting of its own
    restarts: bool = False  # the unit restarts itself after a change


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
    "snmp": Section(
        "SNMP",
        "nbSNMPAgent",
        (
            Field("enabled", "Answer SNMP requests", "bool"),
            Field("read_community", "Read community", "community"),
            Field("read_write_community", "Read/write community", "community"),
            Field("port", "Port", "port"),
        ),
        class_name="nbSNMPSettings",
        restarts=True,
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
    if field.kind == "port":
        if not re.fullmatch(r"[0-9]{1,5}", text) or not 1 <= int(text) <= 65535:
            raise ConfigRefused(f"{field.label}: must be a number from 1 to 65535")
        return str(int(text))
    if field.kind == "community" and not re.fullmatch(r"[!-~]{0,64}", text):
        raise ConfigRefused(f"{field.label}: use at most 64 letters, digits, and symbols")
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
    found = {e.get("fieldid"): e for e in struct}
    odd = len(found) != len(struct) or any(e.tag != "struct-element" or len(e) != 1 for e in struct)
    for field in section.fields:
        element = found.get(field.key)
        # Location fields that were never filled in do not exist yet.
        odd = odd or (element is None and not section.slot)
        odd = odd or (element is not None and element[0].tag != TAGS[field.kind])
    if section.slot:  # replaced as a whole, so everything in it must be understood
        odd = odd or any(e[0].tag not in ("string-val", "bool-val") for e in struct if len(e))
    if odd:
        raise ConfigRefused("this NetBotz stores this setting in a way we do not know")
    return struct


def _values(section: Section, struct: ET.Element) -> dict[str, str | bool]:
    """The values to show. Secrets are always empty: the appliance hides them."""
    found = {e.get("fieldid"): e[0] for e in struct}
    values: dict[str, str | bool] = {}
    for field in section.fields:
        element = found.get(field.key)
        if field.kind == "bool":
            values[field.key] = element is not None and element.get("val") == "true"
        elif field.kind == "community" or element is None:
            values[field.key] = ""
        else:
            values[field.key] = (element.text or "").strip()
    return values


def _version(struct: ET.Element) -> str:
    """Identifies everything in the setting, including fields we do not show."""
    parts = sorted(" ".join(ET.tostring(e, encoding="unicode").split()) for e in struct)
    return hashlib.sha256(repr(parts).encode()).hexdigest()[:16]


def _changes(
    section: Section, before: dict[str, str | bool], wanted: dict[str, str | bool]
) -> dict[str, str | bool]:
    """The fields to change. An empty secret means to keep the one it has."""
    return {
        f.key: wanted[f.key]
        for f in section.fields
        if wanted[f.key] != before[f.key]
    }  # fmt: skip


def _request(section: Section, struct: ET.Element, changes: dict[str, str | bool]) -> str:
    new = ET.Element("struct-val")
    root = ET.Element("variable-write")
    known = {f.key: f for f in section.fields}
    if section.slot:
        for element in struct:
            if element.get("fieldid") not in changes:
                new.append(copy.deepcopy(element))
        for key, value in changes.items():
            if value != "":  # an empty one is left out, which clears it
                _add(new, known[key], value)
        add = ET.SubElement(root, "meta-add", updateifexists="yes", varid=section.varid)
        ET.SubElement(add, "metadata", slotid=section.slot).append(new)
    else:
        for key, value in changes.items():
            _add(new, known[key], value)
        add = ET.SubElement(root, "variable-update", mergestruct="yes")
        attributes = {
            "varid": section.varid, "class": section.class_name,
            "classpath": f"/{section.class_name}", "persistent": "yes",
        }  # fmt: skip
        ET.SubElement(add, "variable", attributes).append(new)
    return ET.tostring(root, encoding="unicode")


def _add(struct: ET.Element, field: Field, value: str | bool) -> None:
    element = ET.SubElement(struct, "struct-element", fieldid=field.key)
    if field.kind == "bool":
        ET.SubElement(element, TAGS["bool"], val="true" if value else "false")
    else:
        ET.SubElement(element, TAGS[field.kind]).text = str(value)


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
    if any(r.get("result", "success") != "success" for r in results):
        return False
    done = {r.get("op") for r in results}
    if "transaction" not in done or not any(r.get("varid") == varid for r in results):
        raise OutcomeUnknown("the NetBotz gave an unclear answer")
    return True


class ApplianceConfig:
    """Reads and changes the settings of one unit.

    `probe` tells whether the unit answers SNMP with a community and port.
    Around a change of SNMP, `snmp_expected` is called before it is sent, with the
    new read community, or None for the same one, and the port. `snmp_done` is
    called afterwards and tells whether the unit may have made the change.
    """

    def __init__(
        self,
        client: Client,
        store: Store,
        probe: Callable[[str, int], bool],
        snmp_expected: Callable[[str | None, int], None],
        snmp_done: Callable[[bool], None],
        now_ms: Callable[[], int] = lambda: time.time_ns() // 1_000_000,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._client, self._store, self._now, self._sleep = client, store, now_ms, sleep
        self._probe = probe
        self._snmp_expected, self._snmp_done = snmp_expected, snmp_done
        self._lock = threading.Lock()

    def read(self) -> dict[str, Any]:
        sections = {}
        for name, section in SECTIONS.items():
            shown: dict[str, Any] = {
                "title": section.title,
                "restarts": section.restarts,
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
        secrets = [f.key for f in section.fields if f.kind == "community" and wanted[f.key]]
        if name == "snmp" and secrets and not wanted["enabled"]:
            raise ConfigRefused(
                "A new community can only be checked while SNMP is on. Change it first, then turn"
                " SNMP off"
            )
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
        changes = _changes(section, before, wanted)
        if not changes:
            raise ConfigRefused("Nothing was changed")
        request = _request(section, struct, changes)
        # Logged before it is sent: if that fails, so does the change, and a
        # crash in between leaves a record that says the outcome is unknown.
        number = self._store.begin_config_change(
            self._now(), name, json.dumps(before), json.dumps({**before, **changes})
        )
        outcome, after = "unknown", None
        secrets = [f.key for f in section.fields if f.kind == "community" and f.key in changes]
        worked: list[str] = []
        if name == "snmp":
            self._snmp_expected(str(wanted["read_community"]) or None, int(wanted["port"]))
        try:
            if _accepted(self._client.write(request), section.varid):
                outcome = "not confirmed"
                # Secrets cannot be read back, so they are tried out instead.
                plain = {k: "" if k in secrets else v for k, v in wanted.items()}
                after = self._read_back(section, plain)
                worked = [k for k in secrets if self._works(str(wanted[k]), wanted["port"])]
                if after == plain and worked == secrets:
                    outcome = "confirmed"
            else:
                outcome = "rejected"
        except OutcomeUnknown as exc:
            log.warning("change of %s: %s", name, exc)
        except ApplianceError:
            outcome = "not sent"
            raise
        finally:
            if name == "snmp":
                self._snmp_done(outcome not in ("rejected", "not sent"))
            try:
                self._store.end_config_change(
                    number, outcome, None if after is None else json.dumps(after)
                )
            except Exception:
                log.exception("could not log the outcome of change %d", number)
        log.info("NetBotz setting %s changed: %s", name, outcome)
        return {"outcome": outcome}

    def _works(self, community: str, port: str | bool) -> bool:
        for _ in range(PROBE_SECONDS // 5):
            if self._probe(community, int(port)):
                return True
            self._sleep(5)
        return False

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
