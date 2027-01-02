"""The periodic reports of the NetBotz: every so often it can send all readings by
e-mail, to an FTP server, or to a web address."""

from __future__ import annotations

import hashlib
import xml.etree.ElementTree as ET
from typing import Any

from .appliance_alerting import ADDRESS_RE
from .appliance_change import (
    ODD,
    Changes,
    Plan,
    Snapshot,
    check_schedule,
    fields_of,
    label_of,
    make,
    put,
    request_of,
    text_of,
    times_in_words,
    value_of,
    whole_number,
)
from .appliance_config import ConfigRefused, Field, Stale, check

PRIORITIES = {10: "Only sensors connected here", 20: "Also those of shared pods", 30: "All"}
GRAPH_HOURS = (1, 2, 3, 4, 6, 8, 10, 12, 18, 24)
SECURITY = (
    "Encrypted, without checking", "Encrypted, check the certificate",
    "Encrypted, check certificate and host name",
)  # fmt: skip
HIDDEN_TAG = "password-val"
MAX_MINUTES = 30 * 24 * 60
# Our name -> (stored name, type, kind)
COMMON = {
    "enable": ("enable", "bool-val", "bool"),
    "minutes": ("interval", "u32-val", "minutes"),
    "schedule": ("schedule", "string-val", "schedule"),
    "sensors": ("sensorprio", "i32-val", "priority"),
    "pictures": ("incpix", "bool-val", "bool"),
}
DRAWN = {
    "maps": ("incmaps", "bool-val", "bool"),
    "graphs": ("graphprio", "i32-val", "graphs"),
    "graph_hours": ("graphtime", "u32-val", "hours"),
}


def _server(*names: tuple[str, str]) -> dict[str, tuple[str, str, str]]:
    """The fields of the first server, and of the one to use if that fails."""
    return {
        f"{name}_{n}": (f"{name}_{n}", HIDDEN_TAG if kind == "secret" else "string-val", kind)
        for n in (0, 1)
        for name, kind in names
    }


FTP = _server(("hostname", "host"), ("userid", "text"), ("password", "secret"),
              ("path", "text"), ("fname", "text"))  # fmt: skip
WEB = _server(("url", "url"), ("userid", "text"), ("password", "secret"))
REPORTS = {
    "nbPeriodicEmail": {
        **COMMON,
        **DRAWN,
        "addresses": ("targets", "string-list-val", "addresses"),
    },
    "nbPeriodicFTP": {**COMMON, **DRAWN, **FTP},
    "nbPeriodicHTTP": {**COMMON, "security": ("secopt", "u32-val", "security"), **WEB},
}
WORDS = {
    "enable": "Send this report", "minutes": "Every", "schedule": "Schedule",
    "sensors": "Sensors", "pictures": "Camera pictures", "maps": "Maps", "graphs": "Graphs",
    "graph_hours": "Graphs show the last", "addresses": "E-mail addresses",
    "security": "Encryption",
    **{
        f"{name}_{n}": f"{title}{' (backup)' if n else ''}"
        for n in (0, 1)
        for name, title in (
            ("hostname", "FTP server"), ("userid", "User"), ("password", "Password"),
            ("path", "Folder"), ("fname", "File name"), ("url", "Web address"),
        )
    },
}  # fmt: skip


class ApplianceReports(Changes):
    CLASSES = ("nbPeriodicReport", "nbSMTPSettings")

    def read(self) -> dict[str, Any]:
        snap = self._snapshot()
        return {
            "reports": [
                self._describe(snap, varid) for varid in REPORTS if varid in snap.variables
            ],
            "priorities": [[k, v] for k, v in PRIORITIES.items()],
            "graph_hours": list(GRAPH_HOURS),
            "security": list(SECURITY),
            "mail": self._has_mail_server(snap),
        }

    @staticmethod
    def _has_mail_server(snap: Snapshot) -> bool:
        mail = snap.variables.get("nbSMTP")
        found = fields_of(mail.find("struct-val")) if mail is not None else {}
        return any(
            text_of(fields_of(found.get(name)).get("hostname")) for name in ("mail_0", "mail_1")
        )

    @staticmethod
    def _describe(snap: Snapshot, varid: str) -> dict[str, Any]:
        variable = snap.variables[varid]
        struct = variable.find("struct-val")
        found, shown = fields_of(struct), {"id": varid, "label": label_of(variable)}
        values = {}
        for key, (name, tag, kind) in REPORTS[varid].items():
            element = found.get(name)
            if element is None and key != "maps":  # the only one that can be missing
                return {**shown, "problem": ODD}
            if element is not None and element.tag != tag:
                return {**shown, "problem": ODD}
            value = value_of(element)
            if kind in ("minutes", "hours"):
                if not isinstance(value, int):
                    return {**shown, "problem": ODD}
                value = value / (60 if kind == "minutes" else 3600)
                value = int(value) if value == int(value) else value
            values[key] = bool(value) if kind == "bool" else value
        raw = " ".join(ET.tostring(variable, encoding="unicode").split())
        secrets = [k for k, v in REPORTS[varid].items() if v[2] == "secret"]
        return {
            **shown, "version": hashlib.sha256(raw.encode()).hexdigest()[:16], "values": values,
            "secrets": secrets,
        }  # fmt: skip

    def save(self, body: dict[str, Any]) -> dict[str, Any]:
        if body.get("preview") is True:
            plan = self._plan(self._snapshot(), body)
            return {"before": plan.before, "wanted": plan.wanted}
        return self._change(lambda snap: self._plan(snap, body))

    def _current(self, snap: Snapshot, body: dict[str, Any]) -> dict[str, Any]:
        varid = body.get("id")
        if not isinstance(varid, str) or varid not in REPORTS:
            raise ConfigRefused("unknown setting")
        snap.get(varid, "nbPeriodicReport")
        shown = self._describe(snap, varid)
        if "problem" in shown:
            raise ConfigRefused(ODD)
        return shown

    def _plan(self, snap: Snapshot, body: dict[str, Any]) -> Plan:
        shown, given = self._current(snap, body), body.get("values")
        if body.get("version") != shown["version"]:
            raise Stale("This changed in the meantime. Reload and try again.")
        varid, old = shown["id"], shown["values"]
        known = REPORTS[varid]
        if not isinstance(given, dict) or not given.keys() <= known.keys():
            raise ConfigRefused("the page sent an unknown field")
        new = {}
        for key, value in given.items():
            kind = known[key][2]
            if kind == "secret" and value == "":
                continue  # keep the one it has
            value = _check(WORDS[key], kind, value, old[key])
            if kind == "secret" or value != old[key]:
                new[key] = value
        if not new:
            raise ConfigRefused("Nothing was changed")
        final = {**old, **new}
        if final["enable"]:
            self._check_ready(snap, varid, final)
        struct = ET.Element("struct-val")
        for key, value in new.items():
            name, tag, kind = known[key]
            factor = {"minutes": 60, "hours": 3600}.get(kind, 1)
            put(struct, name, make(tag, value * factor if factor > 1 else value))
        if "addresses" in new:
            variable = snap.variables[varid]
            locale = fields_of(variable.find("struct-val")).get("locale")
            languages = value_of(locale) if locale is not None else []
            by = dict(zip(old["addresses"], languages if isinstance(languages, list) else []))
            put(struct, "locale", make("string-list-val",
                                       [by.get(a, "en_US") for a in new["addresses"]]))  # fmt: skip
        update = ET.Element("variable-update", mergestruct="yes")
        path = snap.variables[varid].get("classpath", "")
        attributes = {"varid": varid, "class": path.rsplit("/", 1)[-1], "classpath": path,
                      "persistent": "yes"}  # fmt: skip
        ET.SubElement(update, "variable", attributes).append(struct)
        hidden = {k for k in new if known[k][2] == "secret"}

        def done(after: Snapshot) -> bool:
            if varid not in after.variables:
                return False
            values = self._describe(after, varid).get("values", {})
            return all(values.get(k) == v for k, v in new.items() if k not in hidden)

        before = {WORDS[k]: "(hidden)" if k in hidden else _word(known[k][2], old[k]) for k in new}
        wanted = {
            WORDS[k]: "(new, hidden)" if k in hidden else _word(known[k][2], v)
            for k, v in new.items()
        }
        title = f"Report: {shown['label']}"
        return Plan(title, varid, request_of(update), before, wanted, done, bool(hidden))

    def _check_ready(self, snap: Snapshot, varid: str, final: dict[str, Any]) -> None:
        """A report that is on needs somewhere to go."""
        if varid == "nbPeriodicEmail":
            if not final["addresses"]:
                raise ConfigRefused("Enter at least one e-mail address, or turn the report off")
            if not self._has_mail_server(snap):
                raise ConfigRefused("Set a mail server first, under Alerting")
        elif not final["hostname_0" if varid == "nbPeriodicFTP" else "url_0"]:
            raise ConfigRefused("Enter where to send the report, or turn it off")

    def test(self, body: dict[str, Any]) -> None:
        """Have the NetBotz send a report now. Only the recipient can tell whether it
        arrives."""
        with self._alone():
            shown = self._current(self._snapshot(), body)
            # It must go where the page said that it would
            if body.get("version") != shown["version"]:
                raise Stale("This changed in the meantime. Reload and try again.")
            if not shown["values"]["enable"]:
                raise ConfigRefused("Turn the report on and save it first")
            self._client.test_report(shown["id"])


def _check(name: str, kind: str, value: Any, old: Any) -> Any:
    if kind == "bool":
        if not isinstance(value, bool):
            raise ConfigRefused(f"{name}: must be on or off")
        return value
    if kind == "minutes":
        return whole_number(f"{name}, in minutes", value, 1, MAX_MINUTES)
    if kind == "schedule":
        return check_schedule(value)
    if kind in ("priority", "graphs", "hours"):
        listed = {"priority": tuple(PRIORITIES), "graphs": (-1, *PRIORITIES), "hours": GRAPH_HOURS}
        if value != old and (type(value) is not int or value not in listed[kind]):
            raise ConfigRefused(f"{name}: choose one of the listed values")
        return value
    if kind == "security":
        return whole_number(name, value, 0, len(SECURITY) - 1)
    if kind == "addresses":
        if not isinstance(value, list) or len(value) > 50:
            raise ConfigRefused(f"{name}: at most 50")
        found = [a.strip() if isinstance(a, str) else "" for a in value]
        for address in found:
            if not ADDRESS_RE.fullmatch(address) or "@" not in address:
                raise ConfigRefused(f"{name}: {address[:60]} is not an address")
        return list(dict.fromkeys(found))
    if kind == "host":
        return check(Field("host", name, "host"), value)
    if not isinstance(value, str):
        raise ConfigRefused(f"{name}: must be text")
    text = value if kind == "secret" else value.strip()
    if len(text) > 500 or not text.isprintable():
        raise ConfigRefused(f"{name}: use at most 500 characters on one line")
    if kind == "url" and text and not text.lower().startswith(("http://", "https://")):
        raise ConfigRefused(f"{name}: must start with http:// or https://")
    return text


def _word(kind: str, value: Any) -> str:
    if kind == "bool":
        return "On" if value else "Off"
    if kind == "minutes":
        return f"{value:g} minutes"
    if kind == "hours":
        return f"{value:g} hours"
    if kind == "schedule":
        return times_in_words(value)
    if kind in ("priority", "graphs"):
        return "None" if value == -1 else PRIORITIES.get(value, str(value))
    if kind == "security":
        known = isinstance(value, int) and 0 <= value < len(SECURITY)
        return SECURITY[value] if known else str(value)
    return ", ".join(value) if isinstance(value, list) else str(value)
