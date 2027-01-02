"""The alerting that the NetBotz does by itself: thresholds, what happens when
one is crossed, and the mail server.

The appliance publishes a description of every kind of threshold and action,
with labels, defaults, and limits. The forms and the checks here come from that,
so whatever it does not describe, or describes in an unknown way, is shown but
cannot be changed.
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import math
import re
import secrets
import threading
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .appliance_config import CONFIRM_SECONDS, ConfigRefused, Field, Stale, accepted, check
from .client import ApplianceError, Client, OutcomeUnknown
from .store import Store

log = logging.getLogger(__name__)

# The other kinds of threshold belong to rack locks.
THRESHOLDS = {
    f"nbPlcyCls_nb{name}Thresh"
    for name in (
        "Range", "Min", "Max", "MinForTime", "MaxForTime", "IncRate", "DecRate", "TempProximity",
        "StateMatch", "StateMismatch", "StateMatchForTime", "StateMismatchForTime",
    )
}  # fmt: skip
# Only these can be tested, because a test is carried out for real.
MESSAGES = {
    f"nbAlertActCls_nb{name}"
    for name in (
        "SendEmail", "SendSMSEmail", "SendSNMPV1Trap", "SendSNMPV3Inform", "SendHTTP",
        "SendHTTPGET", "CallWebServices", "SendFTPAlert", "SendCustomTextFTPAlert",
    )
}  # fmt: skip
# Not here: switching off rack PDUs and servers, locks, readers, and buttons.
ACTIONS = MESSAGES | {
    f"nbAlertActCls_nb{name}"
    for name in ("PlayAudioAlert", "PlayCustAudioAlert", "SetBeaconSwitch", "SetOutputSwitch1")
}
EXTRAS = {
    "sevlist": "For alerts of severity", "sched": "Schedule", "incpix": "Most pictures to include",
    "incgraph": "Include a graph", "incmap": "Include maps",
}  # fmt: skip
PICTURED = ("incpix", "incgraph", "incmap")
SEVERITIES = {
    "info": "Information", "warn": "Warning", "err": "Error", "crit": "Critical",
    "fail": "Failure",
}  # fmt: skip
CHOICES = (
    "nbCamera", "nbClipExportFormat", "nbAudioOut", "nbAudioClipFileObj", "nbBeacon",
    "nbRelayOutSwitch",
)  # fmt: skip
CLASSES = (
    "nbPolicyBlock", "nbSimpleThreshPolicyClass", "nbAlertAction", "nbAlertActionClass",
    "nbAlertProfile", "nbSMTPSettings", "nbSensor", "nbEnclosure", *CHOICES,
)  # fmt: skip
DEFAULT_PROFILE = "nbAlertProfile_default"
ALWAYS = "0 0 0 0 0 0 0"
FOREVER = 1_000_000  # what Advanced View stores for "until return to normal"
MAX_PAUSE_MINUTES = 7 * 24 * 60
MAX_SEQUENCES = 20
NO_PORT = "4294967295"
ENCRYPTION = (
    "None", "If available, no verification", "Required, no verification",
    "Required, verify certificate", "Required, verify certificate and host name",
)  # fmt: skip
ODD = "This NetBotz stores it in a way we do not know"
ADDRESS_RE = re.compile(r"[^\s,;<>\"']{1,120}")
HIDDEN = "password"
TAGS = {
    "bool": "bool-val", "double": "double-val", "i32": "i32-val", "string": "string-val",
    "stringlist": "string-list-val",
    HIDDEN: "password-val",
}  # fmt: skip


@dataclass
class Param:
    """One field of a kind of threshold or action, as the appliance describes it."""

    id: str
    type: str
    kind: str
    label: str
    default: Any
    low: float | None = None
    high: float | None = None
    options: list[str] = field(default_factory=list)
    choices: str = ""  # the class of the things to choose from
    unit: str = ""
    advanced: bool = False
    absolute: bool = False  # a value of the sensor, so within its range
    rate: bool = False  # a change of the sensor's value
    required: bool = False

    def shown(self) -> dict[str, Any]:
        keys = (
            "id", "type", "kind", "label", "low", "high", "options", "choices", "unit", "advanced",
            "absolute", "rate", "required",
        )  # fmt: skip
        found = {k: getattr(self, k) for k in keys}
        return {**found, "default": "" if self.kind == "secret" else self.default}


@dataclass
class Kind:
    id: str
    label: str
    needs: str  # the class of sensor it is for
    params: dict[str, Param]
    includes: dict[str, bool]
    usable: bool


def _text(element: ET.Element | None) -> str:
    return (element.text or "").strip() if element is not None else ""


def _fields(struct: ET.Element | None) -> dict[str, ET.Element]:
    """The values in a structure by name, or nothing if it is an odd one."""
    if struct is None or struct.tag != "struct-val":
        return {}
    return {e.get("fieldid", ""): e[0] for e in struct if len(e) == 1}


def _slot(variable: ET.Element, name: str) -> ET.Element | None:
    return variable.find(f"metadata[@slotid='{name}']/*")


def _label(variable: ET.Element) -> str:
    return " ".join(_text(_slot(variable, "nbLabel")).split()) or variable.get("varid", "")


def _class(variable: ET.Element) -> str:
    return variable.get("classpath", "").rsplit("/", 1)[-1]


def _number(text: str) -> float | None:
    try:
        number = float(text)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _value(element: ET.Element | None) -> Any:
    """A stored value in the form that the page uses. Passwords stay empty."""
    if element is None or element.tag == "password-val":
        return ""
    if element.tag == "bool-val":
        return element.get("val") == "true"
    if element.tag in ("double-val", "i32-val", "u32-val", "utc-val"):
        number = _number(_text(element))
        return number if element.tag == "double-val" or number is None else int(number)
    if element.tag.endswith("-list-val"):
        return [_text(e) for e in element]
    return _text(element)


def _element(tag: str, value: Any) -> ET.Element:
    element = ET.Element(tag)
    if tag == "bool-val":
        element.set("val", "true" if value else "false")
    elif tag.endswith("-list-val"):
        for item in value:
            ET.SubElement(element, tag.replace("-list", "")).text = item
    else:
        element.text = f"{value:.6f}" if tag == "double-val" else str(value)
        if tag == "nls-string-val":
            element.set("raw", str(value))
    return element


def _put(struct: ET.Element, name: str, value: ET.Element) -> None:
    ET.SubElement(struct, "struct-element", fieldid=name).append(value)


def _param(struct: ET.Element | None) -> Param | None:
    """None if the appliance describes it in a way that we do not know."""
    found = _fields(struct)
    values = {k: _value(v) for k, v in found.items()}
    type_, subtype = str(values.get("type", "")), str(values.get("subtype", ""))
    sub, _, of = subtype.partition(":")
    default = found.get("default")
    if type_ not in TAGS or not values.get("id") or default is None or default.tag != TAGS[type_]:
        return None
    from_input = "range_from_input" in values
    options = list(values.get("enum") or [])
    simple = {"bool": "bool", HIDDEN: "secret", "stringlist": "lines"}
    kind = simple.get(type_, "text")
    if values.get("invisible") is True or sub in ("locale", "localelist"):
        kind = "hidden"
    elif type_ in ("double", "i32"):
        state = type_ == "i32" and from_input
        kind = "state" if state else "option" if options else "number"
    elif type_ == "string":
        kind = {
            "timesched": "schedule", "notifytable": "addresses", "singlesel": "choice",
            "multisel": "choices", "multiline_macros": "lines", "hostname": "host",
        }.get(sub, "text")  # fmt: skip
    return Param(
        id=str(values["id"]), type=type_, kind=kind, label=str(values.get("label", values["id"])),
        default=_shown(kind, _value(default)), low=values.get("min_val"),
        high=values.get("max_val"), options=options, choices=of,
        unit=str(values.get("units", "")).removeprefix("nbUnits_"),
        advanced=values.get("advanced") is True, absolute=from_input and sub != "rate",
        rate=from_input and sub == "rate", required=str(values.get("skipifnull")) == "1",
    )  # fmt: skip


def _shown(kind: str, value: Any) -> Any:
    if kind == "choices":
        return value.split()
    if kind == "addresses":
        return [a.strip() for a in value.split(",") if a.strip()]
    if kind == "lines":
        return "\n".join(value) if isinstance(value, list) else value
    return value


def _stored(param: Param, value: Any) -> ET.Element:
    if param.kind == "choices":
        value = "".join(f"{v} " for v in value)  # each one is followed by a space
    elif param.kind == "addresses":
        value = ",".join(value)
    elif param.type == "stringlist":
        value = value.split("\n")
    return _element(TAGS[param.type], value)


def _kinds(variables: list[ET.Element], usable: set[str]) -> dict[str, Kind]:
    kinds = {}
    for variable in variables:
        found = _fields(variable.find("struct-val"))
        params = [_param(v) for k, v in sorted(found.items(), key=_order) if k.startswith("parm_")]
        known = {p.id: p for p in params if p}
        varid = variable.get("varid", "")
        kinds[varid] = Kind(
            varid, _label(variable), str(_value(_fields(found.get("inp_0")).get("class_req"))),
            known, {k: _value(v) is True for k, v in found.items() if k.startswith("caninc")},
            varid in usable and len(known) == len(params),
        )  # fmt: skip
    return kinds


def _order(item: tuple[str, Any]) -> tuple[str, int]:
    name, _, number = item[0].rpartition("_")
    return name, int(number) if number.isdigit() else 0


@dataclass
class Snapshot:
    """Everything about alerting in the appliance at one moment."""

    now: int  # of the appliance's clock, in milliseconds
    variables: dict[str, ET.Element]

    def of(self, name: str) -> list[ET.Element]:
        return [v for v in self.variables.values() if name in v.get("classpath", "").split("/")]

    def get(self, varid: Any, name: str) -> ET.Element:
        found = self.variables.get(varid) if isinstance(varid, str) else None
        if found is None or name not in found.get("classpath", "").split("/"):
            raise Stale("This no longer exists in the NetBotz. Reload and try again.")
        return found


def _version(variable: ET.Element) -> str:
    """Identifies everything in it, including what is not shown. Sensors and
    other things that change by themselves are never compared."""
    text = " ".join(ET.tostring(variable, encoding="unicode").split())
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _settings(variable: ET.Element) -> dict[str, tuple[str, ET.Element]]:
    """Parameter id -> (where it is stored, its value)."""
    found = {}
    for name, struct in _fields(variable.find("struct-val")).items():
        inner = _fields(struct)
        if name.startswith("parm_") and "setting" in inner:
            found[_text(inner.get("id"))] = (name, inner["setting"])
    return found


def check_label(value: Any) -> str:
    text = " ".join(value.split()) if isinstance(value, str) else ""
    if not text or len(text) > 64 or not text.isprintable() or "%{" in text:
        raise ConfigRefused("Enter a name of at most 64 characters")
    return text


def check_schedule(value: Any) -> str:
    """Seven days from Sunday. A day is 0, or 24 hexadecimal digits, one for each
    hour. Its bits are the quarter hours, the first one lowest, and mean off."""
    days = value.upper().split() if isinstance(value, str) else []
    if len(days) != 7 or any(d != "0" and not re.fullmatch(r"[0-9A-F]{24}", d) for d in days):
        raise ConfigRefused("The schedule is not valid")
    return " ".join("0" if set(d) == {"0"} else d for d in days)


def _whole(label: str, value: Any, low: float, high: float) -> int:
    if type(value) is not int or not low <= value <= high:
        raise ConfigRefused(f"{label}: must be a whole number from {low:g} to {high:g}")
    return value


def _check(param: Param, value: Any, snap: Snapshot, sensor: ET.Element | None, old: Any) -> Any:
    """A valid value for the parameter. Raises ConfigRefused."""
    name = param.label
    if param.kind == "bool":
        if not isinstance(value, bool):
            raise ConfigRefused(f"{name}: must be on or off")
        return value
    if param.kind == "state":
        enum = _slot(sensor, "nbEnum") if sensor is not None else None
        return _whole(name, value, 0, (len(enum) if enum is not None else 0) - 1)
    if param.kind == "option":
        return _whole(name, value, param.low or 0, len(param.options) - 1)
    if param.kind == "number":
        return _check_number(param, value, sensor)
    if param.kind == "schedule":
        return check_schedule(value)
    if param.kind in ("choices", "addresses"):
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise ConfigRefused(f"{name}: must be a list")
        value = list(dict.fromkeys(v.strip() for v in value if v.strip()))
        known = {v.get("varid") for v in snap.of(param.choices)} | set(old or [])
        for item in value:
            if param.kind == "addresses" and not ADDRESS_RE.fullmatch(item):
                raise ConfigRefused(f"{name}: {item[:60]} is not an address")
            if param.kind == "choices" and item not in known:
                raise ConfigRefused(f"{name}: {item[:60]} does not exist")
        if len(value) > 50:
            raise ConfigRefused(f"{name}: at most 50")
        return value
    if not isinstance(value, str):
        raise ConfigRefused(f"{name}: must be text")
    if param.kind == "lines":
        text = "\n".join(line.rstrip() for line in value.replace("\r", "").split("\n")).strip("\n")
        if len(text) > 2000 or not all(line.isprintable() for line in text.split("\n")):
            raise ConfigRefused(f"{name}: use at most 2000 characters")
        return text
    text = value if param.kind == "secret" else value.strip()
    if len(text) > 500 or not text.isprintable():
        raise ConfigRefused(f"{name}: use at most 500 characters on one line")
    if param.kind == "choice" and text and text != old:
        if text not in {v.get("varid") for v in snap.of(param.choices)}:
            raise ConfigRefused(f"{name}: {text[:60]} does not exist")
    if param.kind == "host":
        return check(Field(param.id, name, "host"), text)
    return text


def _check_number(param: Param, value: Any, sensor: ET.Element | None) -> float | int:
    # Python reads whole numbers of any length, and a huge one is no float.
    good = type(value) is float or (type(value) is int and abs(value) < 2**53)
    if not good or not math.isfinite(value):
        raise ConfigRefused(f"{param.label}: must be a number")
    if param.type == "i32" and value != int(value):
        raise ConfigRefused(f"{param.label}: must be a whole number")
    low, high = param.low, param.high
    if param.absolute or param.rate:
        slots = ("nbMinVal", "nbMaxVal") if sensor is not None else ()
        ends = [_value(_slot(sensor, s)) for s in slots]
        if ends and all(isinstance(e, (int, float)) for e in ends):
            # A change can be as big as the whole range, but not be negative.
            low, high = ends if param.absolute else (0.0, ends[1] - ends[0])
    slack = 1e-4 if param.type == "double" else 0  # from converting to °F and back
    low = -(2**31) if low is None else low
    high = 2**31 - 1 if high is None else high
    if not low - slack <= value <= high + slack:
        unit = f" {param.unit}" if param.unit else ""
        raise ConfigRefused(f"{param.label}: must be from {low:g} to {high:g}{unit}")
    return float(value) if param.type == "double" else int(value)


def _same(a: Any, b: Any) -> bool:
    if isinstance(a, float) or isinstance(b, float):
        number = isinstance(a, (int, float)) and isinstance(b, (int, float))
        return number and abs(a - b) < 1e-5
    return bool(a == b)


@dataclass
class Plan:
    """A change that was checked and is ready to be sent."""

    title: str
    varid: str
    request: ET.Element
    before: dict[str, Any]
    wanted: dict[str, Any]
    done: Callable[[Snapshot], bool]
    secret: bool = False  # sets a password, which cannot be read back


def _request(*parts: ET.Element) -> ET.Element:
    root = ET.Element("variable-write", {"rollback-on-error": "yes"})
    root.extend(parts)
    return root


def _variable(varid: str, class_name: str, struct: ET.Element) -> ET.Element:
    variable = ET.Element(
        "variable",
        {"varid": varid, "class": class_name, "classpath": f"/{class_name}", "persistent": "yes"},
    )
    variable.append(struct)
    return variable


def _merge(varid: str, class_name: str, struct: ET.Element) -> ET.Element:
    update = ET.Element("variable-update", mergestruct="yes")
    update.append(_variable(varid, class_name, struct))
    return update


def _metadata(name: str, value: ET.Element) -> ET.Element:
    detail = ET.Element("metadata", slotid=name)
    detail.append(value)
    return detail


def _rename(varid: str, label: str) -> ET.Element:
    add = ET.Element("meta-add", updateifexists="yes", varid=varid)
    add.append(_metadata("nbLabel", _element("nls-string-val", label)))
    return add


class ApplianceAlerting:
    """Reads and changes the alerting of one unit. `lock` is the one that other
    changes of the same unit use."""

    def __init__(
        self,
        client: Client,
        store: Store,
        lock: threading.Lock,
        now_ms: Callable[[], int] = lambda: time.time_ns() // 1_000_000,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._client, self._store, self._lock = client, store, lock
        self._now, self._sleep = now_ms, sleep

    # ---- Reading ----

    def _snapshot(self) -> Snapshot:
        now, variables = self._client.classes(CLASSES)
        return Snapshot(now, {v.get("varid", ""): v for v in variables})

    def read(self) -> dict[str, Any]:
        snap = self._snapshot()
        offset = snap.now - self._now()
        thresholds = _kinds(snap.of("nbSimpleThreshPolicyClass"), THRESHOLDS)
        actions = _kinds(snap.of("nbAlertActionClass"), ACTIONS)
        pods = {v.get("varid"): _label(v) for v in snap.of("nbEnclosure")}
        return {
            "sensors": [
                {
                    "id": v.get("varid"), "label": _label(v),
                    "pod": pods.get(_text(_slot(v, "nbEncID")), ""),
                    "classes": v.get("classpath", "").split("/"),
                    "unit": _text(_slot(v, "nbUnitsID")).removeprefix("nbUnits_"),
                    "states": _value(_slot(v, "nbEnum")) or [],
                    "low": _value(_slot(v, "nbMinVal")), "high": _value(_slot(v, "nbMaxVal")),
                    "connected": _value(_slot(v, "nbSensorIsUnplugged")) is not True,
                }
                for v in snap.of("nbSensor")
            ],
            "choices": {
                # Cameras and speakers often have no name, but their pod has.
                name: [
                    {
                        "id": v.get("varid"),
                        "label": _text(_slot(v, "nbLabel"))
                        or pods.get(_text(_slot(v, "nbEncID"))) or v.get("varid"),
                    }
                    for v in snap.of(name)
                ]
                for name in (*CHOICES, "nbAlertProfile")
            },
            "encryption": list(ENCRYPTION),
            "kinds": {
                "threshold": [self._kind(k) for k in thresholds.values() if k.usable],
                "action": [self._kind(k) for k in actions.values() if k.usable],
            },
            "threshold": [self._item(v, thresholds, "threshold") for v in snap.of("nbPolicyBlock")],
            "action": [self._item(v, actions, "action") for v in snap.of("nbAlertAction")],
            "profile": [self._profile(v, offset, snap.now) for v in snap.of("nbAlertProfile")],
            "mail": self._mail(snap),
        }  # fmt: skip

    @staticmethod
    def _kind(kind: Kind) -> dict[str, Any]:
        params = [p.shown() for p in kind.params.values() if p.kind != "hidden"]
        return {
            "id": kind.id, "label": kind.label, "needs": kind.needs, "params": params,
            "includes": kind.includes, "test": kind.id in MESSAGES,
        }  # fmt: skip

    @staticmethod
    def _problem(variable: ET.Element, kind: Kind | None) -> str:
        struct = variable.find("struct-val")
        if kind is None or not kind.usable:
            return "This kind can only be changed in Advanced View"
        settings = _settings(variable)
        inside = list(struct) if struct is not None else []
        count = sum(e.get("fieldid", "").startswith("parm_") for e in inside)
        fits = all(i not in settings or settings[i][1].tag == TAGS[p.type]
                   for i, p in kind.params.items())  # fmt: skip
        if count != len(settings) or not fits:
            return ODD
        return ""

    def _item(self, variable: ET.Element, kinds: dict[str, Kind], what: str) -> dict[str, Any]:
        found = _fields(variable.find("struct-val"))
        kind = kinds.get(_text(found.get("class")))
        settings = _settings(variable)
        item: dict[str, Any] = {
            "id": variable.get("varid"), "label": _label(variable), "version": _version(variable),
            "kind": kind.id if kind else "", "kind_label": kind.label if kind else "Unknown kind",
            "problem": self._problem(variable, kind),
            "values": {
                p.id: _shown(p.kind, _value(settings[p.id][1])) if p.id in settings else p.default
                for p in (kind.params.values() if kind else ())
                if p.kind not in ("hidden", "secret")
            },
        }  # fmt: skip
        if what == "threshold":
            item["sensor"] = _text(_fields(found.get("inp_0")).get("variable_id"))
        else:
            item.update(_extras(found))
        return item

    @staticmethod
    def _profile(variable: ET.Element, offset: int, now: int) -> dict[str, Any]:
        found = _fields(variable.find("struct-val"))
        until = _value(found.get("disableuntil")) or 0
        known = _sequences(found)
        problem = "" if _profile_known(variable) else ODD
        return {
            "id": variable.get("varid"), "label": _label(variable), "version": _version(variable),
            "default": variable.get("varid") == DEFAULT_PROFILE, "problem": problem,
            # In real time, whatever the appliance's clock says
            "paused_until": until * 1000 - offset if until * 1000 > now else None,
            "sequences": [{"key": k, **_sequence(_fields(s))} for k, s in known.items()],
        }  # fmt: skip

    @staticmethod
    def _mail(snap: Snapshot) -> dict[str, Any]:
        variable = snap.variables.get("nbSMTP")
        found = _fields(variable.find("struct-val")) if variable is not None else {}
        servers = [_fields(found.get(name)) for name in ("mail_0", "mail_1")]
        need = {"hostname": "string-val", "port": "u32-val", "user": "string-val",
                "usessl": "u32-val"}  # fmt: skip
        fits = all(s.get(k) is not None and s[k].tag == t for s in servers for k, t in need.items())
        if variable is None or not fits or found.get("from") is None:
            return {"problem": ODD}
        return {
            "version": _version(variable),
            "values": {
                "from": _text(found["from"]),
                "servers": [
                    {
                        "hostname": _text(s["hostname"]), "user": _text(s["user"]),
                        "port": None if _text(s["port"]) in (NO_PORT, "-1") else _value(s["port"]),
                        "usessl": _value(s["usessl"]),
                    }
                    for s in servers
                ],
            },
        }  # fmt: skip

    # ---- Changing ----

    def save(self, body: dict[str, Any]) -> dict[str, Any]:
        """Create or change a threshold, action, profile, or the mail server.
        With "preview", only check it and tell what would change."""
        plans = {
            "threshold": self._plan_item, "action": self._plan_item,
            "profile": self._plan_profile, "mail": self._plan_mail,
        }  # fmt: skip
        what = body.get("what")
        if not isinstance(what, str) or what not in plans:
            raise ConfigRefused("unknown setting")
        if body.get("preview") is True:
            plan = plans[what](self._snapshot(), what, body)
            return {"before": plan.before, "wanted": plan.wanted}
        return self._change(lambda snap: plans[what](snap, what, body))

    def delete(self, body: dict[str, Any]) -> dict[str, Any]:
        return self._change(lambda snap: self._plan_delete(snap, body))

    def pause(self, body: dict[str, Any]) -> dict[str, Any]:
        return self._change(lambda snap: self._plan_pause(snap, body))

    def test(self, body: dict[str, Any]) -> None:
        """Have the appliance carry out one action that sends a message, or send
        an e-mail. Whether it arrives, only the recipient can tell."""
        if body.get("what") == "mail":
            address = body.get("address")
            if not isinstance(address, str) or not re.fullmatch(
                r"[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9.\-]{1,190}", address.strip()
            ):
                raise ConfigRefused("Enter one e-mail address")
            return self._client.test_email(address.strip())
        # Checked right before: it can be edited in the appliance at any time.
        variable = self._snapshot().get(body.get("id"), "nbAlertAction")
        if _text(_fields(variable.find("struct-val")).get("class")) not in MESSAGES:
            raise ConfigRefused("Only actions that send a message can be tested here")
        return self._client.test_action(variable.get("varid", ""))

    def _current(self, snap: Snapshot, body: dict[str, Any], name: str) -> ET.Element:
        variable = snap.get(body.get("id"), name)
        if body.get("version") != _version(variable):
            raise Stale("This changed in the meantime. Reload and try again.")
        return variable

    def _plan_item(self, snap: Snapshot, what: str, body: dict[str, Any]) -> Plan:
        threshold = what == "threshold"
        class_name = "nbPolicyBlock" if threshold else "nbAlertAction"
        kinds = (
            _kinds(snap.of("nbSimpleThreshPolicyClass"), THRESHOLDS) if threshold
            else _kinds(snap.of("nbAlertActionClass"), ACTIONS)
        )  # fmt: skip
        label, values = check_label(body.get("label")), body.get("values")
        variable = None if body.get("id") is None else self._current(snap, body, class_name)
        found = _fields(variable.find("struct-val")) if variable is not None else {}
        wanted_kind = _text(found.get("class")) if variable is not None else body.get("kind")
        kind = kinds.get(wanted_kind) if isinstance(wanted_kind, str) else None
        if kind is None or not kind.usable:
            raise ConfigRefused("This kind can only be changed in Advanced View")
        if variable is not None and (problem := self._problem(variable, kind)):
            raise ConfigRefused(problem)
        if not isinstance(values, dict) or not values.keys() <= kind.params.keys():
            raise ConfigRefused("the page sent an unknown field")
        sensor = None
        if threshold:
            source = _text(_fields(found.get("inp_0")).get("variable_id"))
            sensor = snap.get(source or body.get("sensor"), "nbSensor")
            if kind.needs not in sensor.get("classpath", "").split("/"):
                raise ConfigRefused("This kind of threshold does not fit this sensor")

        settings = _settings(variable) if variable is not None else {}
        old = {
            p.id: _shown(p.kind, _value(settings[p.id][1])) if p.id in settings else p.default
            for p in kind.params.values()
        }  # fmt: skip
        new = {}
        if variable is None:  # the appliance's defaults must fit this sensor too
            visible = {p.id for p in kind.params.values() if p.kind != "hidden"}
            values = {**{k: v for k, v in old.items() if k in visible}, **values}
        for key, value in values.items():
            param = kind.params[key]
            if param.kind == "hidden":
                raise ConfigRefused("the page sent an unknown field")
            if param.kind == "secret" and value == "":
                continue  # keep the one it has
            value = _check(param, value, snap, sensor, old[key])
            if variable is None or param.kind == "secret" or not _same(value, old[key]):
                new[key] = value
        final = {**old, **new}
        if {"min", "max"} <= final.keys() and (variable is None or {"min", "max"} & new.keys()):
            if not final["min"] < final["max"]:
                raise ConfigRefused("The minimum must be lower than the maximum")
        if "notify" in new and "locale" in kind.params:
            # One language for each address. Ours are not shown, so keep them.
            had = [x.strip() for x in str(old["locale"]).split(",") if x.strip()] or ["en_US"]
            by = dict(zip(old["notify"], had))
            locales = ",".join(by.get(a, had[0]) for a in new["notify"])
            if locales != old["locale"]:
                new["locale"] = locales

        extras = {} if threshold else self._check_extras(body.get("extras"), kind, found, variable)
        varid = variable.get("varid", "") if variable is not None else _new_id(what, snap)
        struct = ET.Element("struct-val")
        if variable is None:
            _put(struct, "class", _element("varid-val", kind.id))
            if sensor is not None:
                source_struct = ET.Element("struct-val")
                _put(source_struct, "id", _element("string-val", "input"))
                _put(source_struct, "variable_id", _element("varid-val", sensor.get("varid")))
                _put(struct, "inp_0", source_struct)
            new = final  # written in full, as Advanced View does
        used = {name for name, _ in settings.values()}
        free = (f"parm_{n}" for n in range(1000) if f"parm_{n}" not in used)
        for key, value in new.items():
            inner = ET.Element("struct-val")
            _put(inner, "id", _element("string-val", key))
            _put(inner, "setting", _stored(kind.params[key], value))
            _put(struct, settings[key][0] if key in settings else next(free), inner)
        for key, element in extras.items():
            _put(struct, key, element)

        renamed = variable is not None and label != _label(variable)
        if variable is None:
            made = _variable(varid, class_name, struct)
            made.append(_metadata("nbLabel", _element("nls-string-val", label)))
            about = "nbPolicyBlockCls" if threshold else "nbAlertActionCls"
            made.append(_metadata(about, _element("varid-val", kind.id)))
            if sensor is not None:
                made.append(_metadata("nbSensorID", _element("varid-val", sensor.get("varid"))))
            add = ET.Element("variable-add")
            add.append(made)
            request = _request(add)
        else:
            parts = [_merge(varid, class_name, struct)] if len(struct) else []
            request = _request(*parts, *([_rename(varid, label)] if renamed else []))
            if not len(request):
                raise ConfigRefused("Nothing was changed")

        def done(after: Snapshot) -> bool:
            now = after.variables.get(varid)
            if now is None or _label(now) != label:
                return False
            have, top = _settings(now), _fields(now.find("struct-val"))
            return all(
                k in have and _same(_shown(kind.params[k].kind, _value(have[k][1])), v)
                for k, v in new.items() if kind.params[k].kind != "secret"
            ) and all(_value(top.get(k)) == _value(e) for k, e in extras.items())  # fmt: skip

        created = variable is None
        before, wanted = self._words(kind, old, new, created, snap, sensor)
        for key, name in EXTRAS.items():
            if key not in extras or (key in PICTURED and not kind.includes.get(f"can{key}")):
                continue
            tell = {"sched": _times, "sevlist": _severities}.get(key, _word)
            before[name] = "" if created else tell(_value(found.get(key)))
            wanted[name] = tell(_value(extras[key]))
        if renamed or variable is None:
            before["Name"], wanted["Name"] = _label(variable) if variable is not None else "", label
        secret = any(kind.params[k].kind == "secret" and v != "" for k, v in new.items())
        return Plan(f"{what.capitalize()}: {label}", varid, request, before, wanted, done, secret)

    @staticmethod
    def _words(
        kind: Kind,
        old: dict[str, Any],
        new: dict[str, Any],
        created: bool,
        snap: Snapshot,
        sensor: ET.Element | None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """The change in words for the log, without anything secret."""
        before, wanted = {}, {}
        for key, value in new.items():
            param = kind.params[key]
            if param.kind == "hidden" or (created and value in ("", [], param.default)):
                continue
            # A community is as good as a password, though shown in the form.
            if param.kind == "secret" or "communit" in key.lower():
                before[param.label], wanted[param.label] = "(hidden)", "(new, hidden)"
                continue
            before[param.label] = "" if created else _word(old[key], param, snap, sensor)
            wanted[param.label] = _word(value, param, snap, sensor)
        return before, wanted

    @staticmethod
    def _check_extras(
        extras: Any, kind: Kind, found: dict[str, ET.Element], variable: ET.Element | None
    ) -> dict[str, ET.Element]:
        """What every kind of action has, beside the fields of its own."""
        extras = {} if extras is None else extras
        if not isinstance(extras, dict):
            raise ConfigRefused("the page sent an unknown field")
        tags = {
            "sevlist": "string-list-val", "sched": "string-val", "incpix": "u32-val",
            "incgraph": "bool-val", "incmap": "bool-val",
        }  # fmt: skip
        new: dict[str, Any] = {}
        for key, value in extras.items():
            if key == "sevlist":
                if not isinstance(value, list) or not set(map(str, value)) <= SEVERITIES.keys():
                    raise ConfigRefused("Severities: unknown value")
                value = [s for s in SEVERITIES if s in value]
            elif key == "sched":
                value = check_schedule(value)
            elif key not in tags or not kind.includes.get(f"can{key}"):
                raise ConfigRefused("the page sent an unknown field")
            elif key == "incpix":
                value = _whole("Pictures", value, 0, 500)
            elif not isinstance(value, bool):
                raise ConfigRefused("Graphs and maps: must be on or off")
            new[key] = value
        if variable is None:
            base = {
                "sevlist": ["warn", "err", "crit", "fail"], "sched": ALWAYS, "incpix": 10,
                "incgraph": False, "incmap": False,
            }  # fmt: skip
            made = {k: _element(tags[k], v) for k, v in {**base, **new}.items()}
            return {
                **made, "errtypes": ET.Element("varid-list-val"),
                "incsnd": _element("bool-val", False),
                "indefaultsched": _element("bool-val", False),
            }  # fmt: skip
        if any(k in found and found[k].tag != tags[k] for k in new):
            raise ConfigRefused(ODD)
        return {
            k: _element(tags[k], v) for k, v in new.items()
            if k not in found or _value(found[k]) != v
        }  # fmt: skip

    def _plan_profile(self, snap: Snapshot, what: str, body: dict[str, Any]) -> Plan:
        label, wanted = check_label(body.get("label")), body.get("sequences")
        variable = None if body.get("id") is None else self._current(snap, body, "nbAlertProfile")
        if not isinstance(wanted, list) or len(wanted) > MAX_SEQUENCES:
            raise ConfigRefused(f"Use at most {MAX_SEQUENCES} steps")
        found = _fields(variable.find("struct-val")) if variable is not None else {}
        if variable is not None and not _profile_known(variable):
            raise ConfigRefused(ODD)
        have = _sequences(found)
        keys = [s.get("key") for s in wanted if isinstance(s, dict) and s.get("key") is not None]
        if not set(map(str, keys)) <= have.keys() or len(set(map(str, keys))) != len(keys):
            raise Stale("This changed in the meantime. Reload and try again.")
        actions = {v.get("varid", "") for v in snap.of("nbAlertAction")}
        checked = []
        for given in wanted:
            base = have.get(given.get("key")) if isinstance(given, dict) else None
            checked.append((base, _check_sequence(given, base, actions)))
        before = [_sequence(_fields(s)) for s in have.values()]
        after = [values for _, values in checked]
        if variable is not None and before == after and label == _label(variable):
            raise ConfigRefused("Nothing was changed")
        # The whole profile is replaced, as Advanced View does, because a step
        # cannot be taken out of one. What we do not know is sent back as it was.
        struct = ET.Element("struct-val")
        for element in variable.find("struct-val") if variable is not None else ():
            if element.get("fieldid") not in have:
                struct.append(copy.deepcopy(element))
        for number, (base, values) in enumerate(checked):
            _put(struct, f"sched_{number}", _sequence_struct(base, values))
        varid = variable.get("varid", "") if variable is not None else _new_id(what, snap)
        replaced = _variable(varid, "nbAlertProfile", struct)
        for detail in variable.findall("metadata") if variable is not None else ():
            if detail.get("slotid") != "nbLabel":
                replaced.append(copy.deepcopy(detail))
        replaced.append(_metadata("nbLabel", _element("nls-string-val", label)))
        add = ET.Element("variable-add", {} if variable is None else {"updateifexists": "yes"})
        add.append(replaced)

        def done(now: Snapshot) -> bool:
            seen = now.variables.get(varid)
            if seen is None or _label(seen) != label:
                return False
            steps = _sequences(_fields(seen.find("struct-val")))
            return [_sequence(_fields(s)) for s in steps.values()] == after

        names = {v.get("varid", ""): _label(v) for v in snap.of("nbAlertAction")}
        said = {"Name": label, "Steps": _steps(after, names)}
        was = {"Name": "", "Steps": ""}
        if variable is not None:
            was = {"Name": _label(variable), "Steps": _steps(before, names)}
            same = [k for k in was if was[k] == said[k] and was != said]
            was, said = ({k: v for k, v in x.items() if k not in same} for x in (was, said))
        return Plan(f"Alert profile: {label}", varid, _request(add), was, said, done)

    def _plan_mail(self, snap: Snapshot, what: str, body: dict[str, Any]) -> Plan:
        variable = self._current(snap, {**body, "id": "nbSMTP"}, "nbSMTPSettings")
        shown, values = self._mail(snap), body.get("values")
        if "problem" in shown:
            raise ConfigRefused(shown["problem"])
        servers = values.get("servers") if isinstance(values, dict) else None
        if not isinstance(servers, list) or len(servers) != 2:
            raise ConfigRefused("the page sent an incomplete form")
        sender = values.get("from")
        if not isinstance(sender, str) or (sender and not ADDRESS_RE.fullmatch(sender.strip())):
            raise ConfigRefused("From: enter an e-mail address")
        old = shown["values"]
        struct, before, wanted = ET.Element("struct-val"), {}, {}
        target = {"from": sender.strip(), "servers": []}
        if target["from"] != old["from"]:
            _put(struct, "from", _element("string-val", target["from"]))
            before["From"], wanted["From"] = old["from"], target["from"]
        secret = False
        for number, (was, given) in enumerate(zip(old["servers"], servers)):
            title = ("Mail server", "Backup mail server")[number]
            inner, server, password = ET.Element("struct-val"), *_check_server(title, given)
            target["servers"].append(server)
            for key, tag in (("hostname", "string-val"), ("user", "string-val"),
                             ("port", "u32-val"), ("usessl", "u32-val")):  # fmt: skip
                if server[key] == was[key]:
                    continue
                stored = NO_PORT if server[key] is None else server[key]
                _put(inner, key, _element(tag, stored))
                name = f"{title}, {'encryption' if key == 'usessl' else key}"
                before[name], wanted[name] = _word(was[key]), _word(server[key])
            if password or (was["user"] and not server["user"]):
                _put(inner, "password", _element("password-val", password))
                name = f"{title}, password"
                before[name], wanted[name] = "(hidden)", "(new, hidden)" if password else "(none)"
                secret = secret or bool(password)
            if len(inner):
                _put(struct, f"mail_{number}", inner)
        if not len(struct):
            raise ConfigRefused("Nothing was changed")
        varid = variable.get("varid", "")
        return Plan(
            "Mail server", varid, _request(_merge(varid, "nbSMTPSettings", struct)), before, wanted,
            lambda after: self._mail(after).get("values") == target, secret,
        )  # fmt: skip

    def _plan_pause(self, snap: Snapshot, body: dict[str, Any]) -> Plan:
        variable = self._current(snap, body, "nbAlertProfile")
        minutes = _whole("Minutes", body.get("minutes"), 0, MAX_PAUSE_MINUTES)
        if not _profile_known(variable):
            raise ConfigRefused(ODD)
        # By the appliance's own clock, which can be wrong
        until = snap.now // 1000 + minutes * 60 if minutes else 0
        old = _value(_fields(variable.find("struct-val")).get("disableuntil")) or 0
        if not until and not old:
            raise ConfigRefused("It is not paused")
        struct = ET.Element("struct-val")
        _put(struct, "disableuntil", _element("utc-val", until))
        varid = variable.get("varid", "")

        def done(after: Snapshot) -> bool:
            now = after.variables.get(varid)
            found = _fields(now.find("struct-val")) if now is not None else {}
            return (_value(found.get("disableuntil")) or 0) == until

        was = "yes" if old * 1000 > snap.now else "no"
        said = f"for {minutes} minutes" if minutes else "no"
        return Plan(
            f"Alert profile: {_label(variable)}", varid,
            _request(_merge(varid, "nbAlertProfile", struct)), {"Paused": was}, {"Paused": said},
            done,
        )  # fmt: skip

    def _plan_delete(self, snap: Snapshot, body: dict[str, Any]) -> Plan:
        names = {
            "threshold": "nbPolicyBlock", "action": "nbAlertAction", "profile": "nbAlertProfile",
        }  # fmt: skip
        what = body.get("what")
        if not isinstance(what, str) or what not in names:
            raise ConfigRefused("unknown setting")
        variable = self._current(snap, body, names[what])
        varid, label = variable.get("varid", ""), _label(variable)
        if varid == DEFAULT_PROFILE:
            raise ConfigRefused("The default profile is always needed. It can be changed instead")
        users = self._client.users_of(varid)
        if users:
            shown = ", ".join(users[:5]) + (", and others" if len(users) > 5 else "")
            raise ConfigRefused(f"{label} is still used by: {shown}")
        return Plan(
            f"{what.capitalize()}: {label}", varid,
            _request(ET.Element("variable-delete", varid=varid)),
            {"Deleted": ""}, {"Deleted": label}, lambda after: varid not in after.variables,
        )  # fmt: skip

    def _change(self, plan: Callable[[Snapshot], Plan]) -> dict[str, Any]:
        if not self._lock.acquire(blocking=False):
            raise Stale("Another change is still being saved. Try again in a moment.")
        try:
            return self._send(plan(self._snapshot()))
        finally:
            self._lock.release()

    def _send(self, plan: Plan) -> dict[str, Any]:
        # Logged first, like the other settings, so nothing is changed unlogged.
        number = self._store.begin_config_change(
            self._now(), plan.title, json.dumps(plan.before), json.dumps(plan.wanted)
        )
        outcome = "unknown"
        try:
            answer = self._client.write(ET.tostring(plan.request, encoding="unicode"))
            if not accepted(answer, plan.varid):
                outcome = "rejected"
            elif not self._confirmed(plan):
                outcome = "not confirmed"
            else:
                outcome = "password not checked" if plan.secret else "confirmed"
        except OutcomeUnknown as exc:
            log.warning("change of %s: %s", plan.varid, exc)
        except ApplianceError:
            outcome = "not sent"
            raise
        finally:
            try:
                self._store.end_config_change(number, outcome, None)
            except Exception:
                log.exception("could not log the outcome of change %d", number)
        log.info("NetBotz alerting %s changed: %s", plan.varid, outcome)
        return {"outcome": outcome, "id": plan.varid}

    def _confirmed(self, plan: Plan) -> bool:
        for _ in range(CONFIRM_SECONDS // 2):
            self._sleep(2)
            try:
                if plan.done(self._snapshot()):
                    return True
            except ApplianceError:
                continue  # it may be busy applying the change
        return False


def _new_id(what: str, snap: Snapshot) -> str:
    prefix = {"threshold": "nbPlcyBlk", "action": "nbAlertAct", "profile": "nbAlertProfile"}[what]
    while (varid := f"{prefix}_{secrets.token_hex(4).upper()}") in snap.variables:
        pass
    return varid


def _extras(found: dict[str, ET.Element]) -> dict[str, Any]:
    keys = ("sevlist", "sched", "incpix", "incgraph", "incmap")
    return {"extras": {k: _value(found[k]) for k in keys if k in found}}


# ---- Alert profiles: each has steps, called alert sequences in Advanced View ----

SEQUENCE = {
    "label": "nls-string-val", "start": "u32-val", "interval": "u32-val", "repeats": "u32-val",
    "actions": "varid-list-val", "schedule": "string-val", "pictures": "u32-val",
    "graphs": "u32-val", "maps": "u32-val",
}  # fmt: skip
STORED = {
    "label": "label", "start": "Tstart", "interval": "Tperiod", "repeats": "Nrepeats",
    "actions": "actlist", "schedule": "enab_sched", "pictures": "cappix", "graphs": "capgraph",
    "maps": "capmap",
}  # fmt: skip


def _sequences(found: dict[str, ET.Element]) -> dict[str, ET.Element]:
    return {k: v for k, v in sorted(found.items(), key=_order) if k.startswith("sched_")}


def _profile_known(variable: ET.Element) -> bool:
    struct = variable.find("struct-val")
    found = _fields(struct)
    if struct is None or len(found) != len(struct):
        return False
    if "disableuntil" in found and found["disableuntil"].tag != "utc-val":
        return False
    for sequence in _sequences(found).values():
        inner = _fields(sequence)
        for key, name in STORED.items():
            element = inner.get(name)
            if element is None and key in ("maps", "graphs", "pictures"):
                continue
            if element is None or element.tag != SEQUENCE[key] or len(inner) != len(sequence):
                return False
            if key in ("maps", "graphs", "pictures") and _value(element) not in (0, 1, 2):
                return False
    return True


def _sequence(inner: dict[str, ET.Element]) -> dict[str, Any]:
    """One step. What to include is 0 if the action asks for it, 1 always, 2 never."""
    found = {key: _value(inner.get(name)) for key, name in STORED.items()}
    return {**found, **{k: found[k] or 0 for k in ("pictures", "graphs", "maps")}}


def _check_sequence(given: Any, base: ET.Element | None, actions: set[str]) -> dict[str, Any]:
    if not isinstance(given, dict) or not SEQUENCE.keys() <= given.keys():
        raise ConfigRefused("the page sent an incomplete form")
    old = _sequence(_fields(base)) if base is not None else {}
    listed = given["actions"]
    known = actions | set(old.get("actions") or [])
    if not isinstance(listed, list) or not set(map(str, listed)) <= known:
        raise ConfigRefused("Actions: one of them no longer exists")

    def whole(key: str, label: str, low: int, high: int) -> int:
        kept = key in old and given[key] == old[key] and type(given[key]) is int
        return old[key] if kept else _whole(label, given[key], low, high)

    return {
        "label": check_label(given["label"]),
        "start": whole("start", "Start, in seconds", 0, 7 * 86400),
        "interval": whole("interval", "Time between repeats, in seconds", 60, 7 * 86400),
        "repeats": whole("repeats", "Repeats", 0, FOREVER),
        "actions": list(dict.fromkeys(listed)),
        "schedule": check_schedule(given["schedule"]),
        "pictures": whole("pictures", "Pictures", 0, 2),
        "graphs": whole("graphs", "Graphs", 0, 2),
        "maps": whole("maps", "Maps", 0, 2),
    }


def _sequence_struct(base: ET.Element | None, values: dict[str, Any]) -> ET.Element:
    struct, old = ET.Element("struct-val"), _fields(base)
    for name, element in old.items():
        if name not in STORED.values():
            _put(struct, name, copy.deepcopy(element))
    for key, name in STORED.items():
        if name in old and _value(old[name]) == values[key]:
            _put(struct, name, copy.deepcopy(old[name]))  # with its translations
        else:
            _put(struct, name, _element(SEQUENCE[key], values[key]))
    if "isdefault" not in old:
        _put(struct, "isdefault", _element("bool-val", False))
    return struct


def _steps(sequences: list[dict[str, Any]], names: dict[str, str]) -> str:
    said = []
    for s in sequences:
        does = ", ".join(names.get(a, a) for a in s["actions"]) or "nothing"
        again = "until it is over" if s["repeats"] >= FOREVER else f"{s['repeats']} more times"
        again = f", then every {s['interval']} s {again}" if s["repeats"] else ", once"
        said.append(
            f"{s['label']}: {does}, after {s['start']} s{again}"
            + ("" if s["schedule"] == ALWAYS else f", {_times(s['schedule'])}")
            + "".join(
                f", {name} {('if asked for', 'always', 'never')[s[name]]}"
                for name in ("pictures", "graphs", "maps")
            )
        )
    return "; ".join(said)


def _check_server(title: str, given: Any) -> tuple[dict[str, Any], str]:
    keys = {"hostname", "user", "port", "usessl", "password"}
    if not isinstance(given, dict) or given.keys() != keys:
        raise ConfigRefused("the page sent an incomplete form")
    host = str(check(Field("hostname", title, "host"), given["hostname"]))
    user = str(check(Field("user", f"{title}, user", "text"), given["user"]))
    port, password = given["port"], given["password"]
    if port is not None or host:
        port = _whole(f"{title}, port", port, 1, 65535)
    if not isinstance(password, str) or len(password) > 200 or not password.isprintable():
        raise ConfigRefused(f"{title}, password: use at most 200 characters on one line")
    if password and not user:
        raise ConfigRefused(f"{title}: a password needs a user name")
    usessl = _whole(f"{title}, encryption", given["usessl"], 0, len(ENCRYPTION) - 1)
    return {"hostname": host, "user": user, "port": port, "usessl": usessl}, password


def _word(
    value: Any,
    param: Param | None = None,
    snap: Snapshot | None = None,
    sensor: ET.Element | None = None,
) -> str:
    """A value in words, for the review and the log."""
    if isinstance(value, bool):
        return "On" if value else "Off"
    kind = param.kind if param else ""
    if kind == "schedule":
        return _times(value)
    if kind in ("choice", "choices") and snap:
        listed = value if isinstance(value, list) else [value]
        return ", ".join(_label(snap.variables[v]) if v in snap.variables else v for v in listed)
    if isinstance(value, list):
        return ", ".join(map(str, value))
    if param and kind in ("option", "state") and isinstance(value, int):
        names = param.options if kind == "option" else _value(_slot(sensor, "nbEnum"))
        return names[value] if names and 0 <= value < len(names) else str(value)
    if isinstance(value, (int, float)) and param and kind == "number":
        unit = param.unit
        if (param.absolute or param.rate) and sensor is not None:
            unit = _text(_slot(sensor, "nbUnitsID")).removeprefix("nbUnits_")
        # The page turns these two into °F for those who prefer it.
        change = param.rate or unit == "DiffDegC"
        known = {"DegC": " °C", "DiffDegC": " °C", "PctRH": " %", "sec": " s"}
        text = f"{value:.4f}".rstrip("0").rstrip(".") + known.get(unit, f" {unit}".rstrip())
        return text + (" difference" if change and "°C" in text else "")
    return "" if value is None else str(value)


def _times(schedule: Any) -> str:
    """Such as "off Sun 0:00 to 6:30, Mon 22:00 to 24:00"."""
    off = []
    for day, text in zip(("Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"), str(schedule).split()):
        hours = [int(x, 16) for x in text] if len(text) == 24 else [0] * 24
        quarters = [hours[q // 4] >> q % 4 & 1 for q in range(96)] + [0]
        start = None
        for q, is_off in enumerate(quarters):
            if is_off and start is None:
                start = q
            elif not is_off and start is not None:
                off.append(f"{day} {_clock(start)} to {_clock(q)}")
                start = None
    return f"off {', '.join(off)}" if off else "always"


def _clock(quarter: int) -> str:
    return f"{quarter // 4}:{quarter % 4 * 15:02d}"


def _severities(value: Any) -> str:
    return ", ".join(SEVERITIES.get(s, s) for s in value or ())
