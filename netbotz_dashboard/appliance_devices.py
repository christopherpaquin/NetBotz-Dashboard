"""The pods, sensors, cameras, and ports of the NetBotz: names, how a camera takes
pictures, what it ignores as motion, and which sensor is in which port.

Each setting is a detail of its own, so only the ones that changed are sent. A few
are structures that can only be replaced as a whole; what we do not know in them is
sent back as it was.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import xml.etree.ElementTree as ET
from collections.abc import Callable
from typing import Any

from .appliance_change import (
    ODD,
    Changes,
    Plan,
    Snapshot,
    check_label,
    check_schedule,
    detail_of,
    fields_of,
    label_of,
    make,
    number_of,
    put,
    request_of,
    slot_of,
    text_of,
    times_in_words,
    value_of,
    whole_number,
)
from .appliance_config import ConfigRefused, Stale
from .client import ApplianceError

SEVERITIES = ("Information", "Warning", "Error", "Critical", "Failure")
LIGHTS = ("Automatic", "Own values")  # then the presets that the camera describes
HISTORY = tuple(h * 3600 for h in (1, 2, 3, 4, 6, 8, 12, 18, 24))
# Milliseconds from one picture to the next
INTERVALS = (60000, 30000, 10000, 5000, 2000, 1000, 500, 333, 250, 200, 125, 100, 66, 50, 33)
PAN_STEP = 16
CAPTURE = "nbCameraCaptureDef"
MOTION = "nbCameraMotionCfg"
ALARMS = "nbErrorStatusAlarmCfg"

# What can be changed: our name -> (where it is stored, its type)
POD = {
    "label": ("nbLabel", "nls-string-val"),
    "severity": ("nbEncUnplugSev", "i32-val"),
    "profile": ("nbEncUnplugProfile", "varid-val"),
}
SENSOR = {
    "label": ("nbLabel", "nls-string-val"),
    "history": ("nbHistoryTime", "u32-val"),
    "unplugged": ("nbSensorPlugged", "bool-val"),
}
CAMERA = {
    "label": ("nbLabel", "nls-string-val"),
    "disabled": ("nbCameraDisable", "bool-val"),
    "schedule": ("nbCameraDisableSched", "string-val"),
    "max_percent": ("nbCameraMaxIntPct", "u32-val"),
    "max_mode": ("nbCameraMaxIntMode", "u32-val"),
    "brightness": ("nbCameraBrightness", "u32-val"),
    "gamma": ("nbGammaCorrection", "u32-val"),
    "flip": ("nbCameraFlip", "bool-val"),
    "light": ("nbCameraBalancePresetIndex", "u32-val"),
    "red": ("nbCameraRedBalance", "u32-val"),
    "blue": ("nbCameraBlueBalance", "u32-val"),
    "stamp": ("nbCameraTimePlacement", "u32-val"),
    "quality": ("nbCameraQuality", "u32-val"),
    "wide": ("nbCameraFullView", "bool-val"),
}
CAPTURED = {
    "mode": "mode", "after": "duration", "before": "pre_event_duration", "delay": "delay",
    "interval": "interval", "pan_x": "pan_x", "pan_y": "pan_y",
}  # fmt: skip
COUNTED = ("num_pix", "num_pre_pix")
MOVED = {
    "watch": ("enabled", "bool-val"), "outline": ("showoutline", "bool-val"),
    "sensitivity": ("sensitivity", "u32-val"), "area": ("motionsize", "u32-val"),
    "mask": ("motionmask", "octet-val"),
}  # fmt: skip
# Words for the review and the change log
WORDS = {
    "label": "Name", "severity": "Severity when disconnected",
    "profile": "Alert profile when disconnected", "history": "History kept in the NetBotz",
    "unplugged": "Report when unplugged", "disabled": "Camera turned off",
    "schedule": "Camera schedule", "max_percent": "Live view, share of the frame rate",
    "max_mode": "Live view, largest picture", "brightness": "Brightness", "gamma": "Gamma",
    "flip": "Turned upside down", "light": "Lighting", "red": "Red", "blue": "Blue",
    "stamp": "Date and time in the picture", "quality": "Picture quality",
    "wide": "Whole view", "mode": "Alert pictures, size",
    "after": "Alert pictures, seconds after", "before": "Alert pictures, seconds before",
    "delay": "Alert pictures, delay", "interval": "Alert pictures, time between two",
    "pan_x": "View, sideways", "pan_y": "View, up and down", "watch": "Watch for motion",
    "outline": "Outline around motion", "sensitivity": "Motion sensitivity",
    "area": "Motion area", "mask": "Ignored squares", "type": "Connected device",
}  # fmt: skip


def _device_type(class_name: str) -> str:
    return "nbDINSensorType" if class_name == "nbDINPort" else "nbRelayOutType"


def _definition(port: ET.Element) -> str:
    """The detail that says what is connected to this port."""
    return "nbDINSensorDef" if _is(port, "nbDINPort") else "nbRelayOutDef"


def _is(variable: ET.Element, name: str) -> bool:
    return name in variable.get("classpath", "").split("/")


def _hash(*parts: Any) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:16]


def _raw(element: ET.Element | None) -> str:
    return " ".join(ET.tostring(element, encoding="unicode").split()) if element is not None else ""


def _simple(variable: ET.Element, known: dict[str, tuple[str, str]]) -> dict[str, Any]:
    """The simple settings that this one has. An unknown type raises ValueError."""
    values = {}
    for key, (slot, tag) in known.items():
        element = slot_of(variable, slot)
        if element is None and key != "label":
            continue
        if element is not None and element.tag != tag:
            raise ValueError(slot)
        # Names can have double spaces in them, which nobody sees
        value = value_of(element)
        values[key] = " ".join(value.split()) if key == "label" else value
    return values


def _structure(variable: ET.Element, slot: str, need: dict[str, tuple[str, ...]]) -> dict[str, Any]:
    """A structure whose fields must all be of the types we know."""
    struct = slot_of(variable, slot)
    found = fields_of(struct)
    if struct is None or len(found) != len(struct):
        raise ValueError(slot)
    if any(k not in found or found[k].tag not in tags for k, tags in need.items()):
        raise ValueError(slot)
    return {k: value_of(v) for k, v in found.items()}


WHOLE = ("u32-val", "i32-val")


def read_camera(camera: ET.Element, limits: dict[str, Any]) -> dict[str, Any]:
    """A camera's settings, and what it can do. Raises ValueError if it stores any
    of them in a way that we do not know."""
    values = _simple(camera, CAMERA)
    if not CAMERA.keys() <= values.keys():
        raise ValueError("missing")
    need = {k: WHOLE for k in (*CAPTURED.values(), *COUNTED)}
    capture = _structure(camera, CAPTURE, need)
    motion = _structure(camera, MOTION, {n: (tag,) for n, tag in MOVED.values()})
    cap = _structure(
        camera, "nbCameraMotionCap",
        {k: WHOLE for k in ("motion_xres", "motion_yres", "patch_xres", "patch_yres")},
    )  # fmt: skip
    if not cap["patch_xres"] or not cap["patch_yres"]:
        raise ValueError("mask")
    columns = cap["motion_xres"] // cap["patch_xres"]
    rows = cap["motion_yres"] // cap["patch_yres"]
    if len(motion["motionmask"]) != (columns * rows + 7) // 8 * 2:
        raise ValueError("mask")
    values.update({k: capture[name] for k, name in CAPTURED.items()})
    values.update({k: motion[name] for k, (name, _) in MOVED.items()})
    values["mask"] = unpack_mask(motion["motionmask"], columns, rows)
    modes = [str(m).split("x") for m in value_of(slot_of(camera, "nbCameraModeRes")) or []]
    info = fields_of(slot_of(camera, "nbCameraQualModeInfo"))
    qualities = value_of(slot_of(camera, "nbCameraQualityModeLabels")) or []
    sizes = [_numbers(info.get(f"typsize_{q}")) for q in range(len(qualities))]
    rates = [_numbers(info.get(f"maxrate_{q}")) for q in range(len(qualities))]
    if not qualities or not modes or any(len(x) != len(modes) for x in (*sizes, *rates)):
        raise ValueError("modes")
    presets = fields_of(slot_of(camera, "nbCameraBalancePresets"))
    count = sum(k.startswith("label_") for k in presets)
    lights = [
        {"label": name, "red": None, "blue": None} for name in LIGHTS
    ] + [
        {k: value_of(presets.get(f"{k}_{n}")) for k in ("label", "red", "blue")}
        for n in range(count)
    ]  # fmt: skip
    stamps = value_of(slot_of(camera, "nbCameraOverlayZones")) or []
    for key, listed in (
        ("light", lights), ("stamp", stamps), ("quality", qualities), ("mode", modes),
        ("max_mode", modes),
    ):  # fmt: skip
        if not 0 <= values[key] < len(listed):
            raise ValueError(key)
    if not all(isinstance(x[k], int) for x in lights[len(LIGHTS) :] for k in ("red", "blue")):
        raise ValueError("lights")
    widest = [int(max(m[i] for m in ([int(x) for x in r] for r in modes))) for i in (0, 1)]
    return {
        "values": values,
        "can": {
            "modes": ["x".join(m) for m in modes], "qualities": qualities, "sizes": sizes,
            "rates": rates, "lights": lights, "columns": columns, "rows": rows,
            "stamps": stamps,
            "pan_x": (widest[0] - 640) // 2, "pan_y": (widest[1] - 480) // 2,
            "total": limits.get("totalsizelimit"), "early": limits.get("preeventpixsizelimit"),
            "longest": limits.get("maxduration"),
        },
    }  # fmt: skip


def _numbers(element: ET.Element | None) -> list[float]:
    """A list of numbers, which the camera stores as text."""
    found = [number_of(text_of(e)) for e in element] if element is not None else []
    if None in found:
        raise ValueError("numbers")
    return [n for n in found if n is not None]


def unpack_mask(text: str, columns: int, rows: int) -> list[int]:
    """The ignored squares, numbered row by row. The camera counts down each column
    and puts the first square in the lowest bit."""
    data = bytes.fromhex(text)
    return sorted(
        row * columns + column
        for column in range(columns)
        for row in range(rows)
        if data[(column * rows + row) // 8] >> (column * rows + row) % 8 & 1
    )


def pack_mask(squares: list[int], columns: int, rows: int) -> str:
    data = bytearray((columns * rows + 7) // 8)
    for square in squares:
        row, column = divmod(square, columns)
        data[(column * rows + row) // 8] |= 1 << (column * rows + row) % 8
    return data.hex()


def pictures(seconds: int, interval: int) -> int:
    return round(seconds * 1000 / interval)


class ApplianceDevices(Changes):
    """Reads and changes the pods, sensors, cameras, and ports of one unit."""

    CLASSES = (
        "nbEnclosure", "nbSensor", "nbCamera", "nbDINPort", "nbRelayOutPort", "nbDINSensorType",
        "nbRelayOutType", "nbAlertProfile", "nbPolicyBlock", "nbCaptureLimit",
    )  # fmt: skip

    # ---- Reading ----

    def read(self) -> dict[str, Any]:
        snap = self._snapshot()
        pods = {v.get("varid", ""): label_of(v) for v in snap.of("nbEnclosure")}
        shown: dict[str, Any] = {
            "profiles": [
                {"id": v.get("varid"), "label": label_of(v)} for v in snap.of("nbAlertProfile")
            ],
            "severities": list(SEVERITIES),
            "intervals": list(INTERVALS),
        }
        for what, name in (
            ("pod", "nbEnclosure"), ("sensor", "nbSensor"), ("camera", "nbCamera"),
            ("port", "nbPort"),
        ):  # fmt: skip
            shown[what] = [
                {
                    "id": v.get("varid"),
                    "pod": pods.get(text_of(slot_of(v, "nbEncID")), ""),
                    **self._describe(snap, what, v),
                }
                for v in snap.of(name)
            ]
        return shown

    def _describe(self, snap: Snapshot, what: str, variable: ET.Element) -> dict[str, Any]:
        read = {"pod": self._pod, "sensor": self._sensor, "camera": self._camera,
                "port": self._port}[what]  # fmt: skip
        try:
            found = read(snap, variable)
        except (ValueError, TypeError):
            return {"label": label_of(variable), "problem": ODD}
        return {"label": label_of(variable), "version": _hash(found.pop("seal")), **found}

    @staticmethod
    def _pod(snap: Snapshot, pod: ET.Element) -> dict[str, Any]:
        values = _simple(pod, POD)
        seal = [_raw(slot_of(pod, slot)) for slot, _ in POD.values()]
        sounds = value_of(fields_of(slot_of(pod, "nbErrorStatusAlarmOpts")).get("alarm_enum"))
        if sounds:
            need = {f"severity_{n}": ("i32-val",) for n in range(len(SEVERITIES))}
            stored = _structure(pod, ALARMS, need)
            values["alarms"] = [stored[f"severity_{n}"] for n in range(len(SEVERITIES))]
            seal.append(_raw(slot_of(pod, ALARMS)))
        return {"values": values, "sounds": sounds or [], "seal": seal}

    @staticmethod
    def _sensor(snap: Snapshot, sensor: ET.Element) -> dict[str, Any]:
        values = _simple(sensor, SENSOR)
        longest = value_of(slot_of(sensor, "nbMaxHistoryTime"))
        return {
            "values": values,
            "history": [h for h in HISTORY if not isinstance(longest, int) or h <= longest],
            "seal": [_raw(slot_of(sensor, slot)) for slot, _ in SENSOR.values()],
        }

    @staticmethod
    def _camera(snap: Snapshot, camera: ET.Element) -> dict[str, Any]:
        limits = {
            k: value_of(e)
            for v in snap.of("nbCaptureLimit")
            for k, e in fields_of(v.find("struct-val")).items()
        }
        slots = (*(slot for slot, _ in CAMERA.values()), CAPTURE, MOTION)
        return {
            **read_camera(camera, limits),
            "seal": [_raw(slot_of(camera, slot)) for slot in slots],
        }

    @staticmethod
    def _affected(snap: Snapshot, port: ET.Element) -> list[ET.Element]:
        """The sensor in this port and its thresholds: all of this goes away when
        something else is connected to the port."""
        sensors = [
            v for v in snap.of("nbSensor") if text_of(slot_of(v, "nbPortID")) == port.get("varid")
        ]
        ids = {v.get("varid") for v in sensors}
        return sensors + [
            v for v in snap.of("nbPolicyBlock") if text_of(slot_of(v, "nbSensorID")) in ids
        ]

    @staticmethod
    def _types(snap: Snapshot, port: ET.Element) -> list[ET.Element]:
        """What can be connected to this port."""
        if not _is(port, "nbDINPort"):
            return snap.of("nbRelayOutType")
        can = {
            "4TO20MA": "nbDINSupports4to20mA", "DRY": "nbDINSupportsDryContact",
        }  # fmt: skip
        fitting = {c for c, slot in can.items() if value_of(slot_of(port, slot)) is True}
        return [
            v for v in snap.of("nbDINSensorType")
            if text_of(fields_of(v.find("struct-val")).get("class")) in fitting
        ]  # fmt: skip

    @staticmethod
    def _seal(variable: ET.Element) -> str:
        """Everything in a threshold, and what people can set in a sensor. The rest of
        a sensor, such as its reading, changes by itself."""
        kept = ("nbLabel", "nbHistoryTime", "nbSensorPlugged", "nbAdjust", "nbLocationData")
        if not _is(variable, "nbSensor"):
            return _raw(variable)
        return f"{variable.get('varid')} {[_raw(slot_of(variable, slot)) for slot in kept]}"

    def _port(self, snap: Snapshot, port: ET.Element) -> dict[str, Any]:
        stored = slot_of(port, _definition(port))
        now = text_of(fields_of(stored).get("typeid")) if stored is not None else ""
        if stored is not None and (stored.tag != "struct-val" or not now):
            raise ValueError("type")
        affected = self._affected(snap, port)
        types = [{"id": v.get("varid"), "label": label_of(v)} for v in self._types(snap, port)]
        # Anything that someone changed or added in the meantime must be seen first.
        seal = [
            _raw(slot_of(port, "nbLabel")), _raw(stored), *sorted(map(self._seal, affected)),
        ]  # fmt: skip
        return {
            "values": {"label": label_of(port), "type": now},
            "types": sorted(types, key=lambda t: str(t["label"])),
            "output": not _is(port, "nbDINPort"),
            "affected": [
                {"sensor": _is(v, "nbSensor"), "label": label_of(v)} for v in affected
            ],
            "seal": seal,
        }  # fmt: skip

    # ---- Changing ----

    def save(self, body: dict[str, Any]) -> dict[str, Any]:
        """Change one pod, sensor, camera, or port. With "preview", only check it and
        tell what would change."""
        if body.get("preview") is True:
            plan = self._plan(self._snapshot(), body)
            return {"before": plan.before, "wanted": plan.wanted}
        return self._change(lambda snap: self._plan(snap, body))

    def _plan(self, snap: Snapshot, body: dict[str, Any]) -> Plan:
        classes = {"pod": "nbEnclosure", "sensor": "nbSensor", "camera": "nbCamera",
                   "port": "nbPort"}  # fmt: skip
        what, given = body.get("what"), body.get("values")
        if not isinstance(what, str) or what not in classes or not isinstance(given, dict):
            raise ConfigRefused("unknown setting")
        variable = snap.get(body.get("id"), classes[what])
        shown = self._describe(snap, what, variable)
        if "problem" in shown:
            raise ConfigRefused(ODD)
        if body.get("version") != shown["version"]:
            raise Stale("This changed in the meantime. Reload and try again.")
        old = shown["values"]
        if not given.keys() <= old.keys():
            raise ConfigRefused("the page sent an unknown field")
        check = {"pod": self._check_pod, "sensor": self._check_sensor,
                 "camera": self._check_camera, "port": self._check_port}[what]  # fmt: skip
        checked = {k: check(snap, shown, k, v) for k, v in given.items()}
        new = {k: v for k, v in checked.items() if v != old[k]}
        if what == "camera":
            new = self._complete_camera(shown, new)
        if not new:
            raise ConfigRefused("Nothing was changed")
        if what == "port" and "type" in new and shown["affected"] and body.get("sure") is not True:
            raise ConfigRefused("Confirm that the sensor and its thresholds may be deleted")
        varid, final = variable.get("varid", ""), {**old, **new}
        parts = self._parts(snap, what, variable, final, new)
        before = {WORDS[k]: self._word(snap, shown, k, old[k]) for k in new if k != "alarms"}
        wanted = {WORDS[k]: self._word(snap, shown, k, v) for k, v in new.items() if k != "alarms"}
        if "mask" in new:  # the number alone can be the same as before
            added, gone = (len(set(a) - set(b)) for a, b in (
                (new["mask"], old["mask"]), (old["mask"], new["mask"])))  # fmt: skip
            wanted[WORDS["mask"]] += f", {added} added and {gone} cleared"
        for n, name in enumerate(SEVERITIES if "alarms" in new else ()):
            if old["alarms"][n] != new["alarms"][n]:
                before[f"Alarm sound, {name}"] = shown["sounds"][old["alarms"][n]]
                wanted[f"Alarm sound, {name}"] = shown["sounds"][new["alarms"][n]]
        if "type" in new and shown["affected"]:
            before["Deleted with it"] = ""
            wanted["Deleted with it"] = ", ".join(
                f"{'sensor' if a['sensor'] else 'threshold'} {a['label']}"
                for a in shown["affected"]
            )

        def done(after: Snapshot) -> bool:
            now = after.variables.get(varid)
            values = self._describe(after, what, now).get("values", {}) if now is not None else {}
            return all(values.get(k) == v for k, v in new.items())

        kind = {"pod": "Pod", "sensor": "Sensor", "camera": "Camera", "port": "Port"}[what]
        name = label_of(variable)
        return Plan(f"{kind}: {name}", varid, request_of(*parts), before, wanted, done)

    def _parts(
        self, snap: Snapshot, what: str, variable: ET.Element, final: dict[str, Any],
        new: dict[str, Any],
    ) -> list[ET.Element]:  # fmt: skip
        varid = variable.get("varid", "")
        add, delete = ET.Element("meta-add", updateifexists="yes", varid=varid), None
        simple = {"pod": POD, "sensor": SENSOR, "camera": CAMERA, "port": {"label": POD["label"]}}
        for key, (slot, tag) in simple[what].items():
            if key in new:
                add.append(detail_of(slot, make(tag, new[key])))
        if "alarms" in new:
            values = {f"severity_{n}": ("i32-val", v) for n, v in enumerate(new["alarms"])}
            add.append(detail_of(ALARMS, _replace(slot_of(variable, ALARMS), values)))
        if what == "camera" and CAPTURED.keys() & new.keys():
            numbers = {name: final[k] for k, name in CAPTURED.items()}
            if {"before", "after", "interval"} & new.keys():
                early = pictures(final["before"], final["interval"])
                numbers["num_pre_pix"] = early
                numbers["num_pix"] = early + pictures(final["after"], final["interval"])
            old = slot_of(variable, CAPTURE)
            tags = {k: v.tag for k, v in fields_of(old).items()}
            add.append(
                detail_of(CAPTURE, _replace(old, {k: (tags[k], v) for k, v in numbers.items()}))
            )
        if what == "camera" and MOVED.keys() & new.keys():
            can = read_camera(variable, {})["can"]
            values = {MOVED[k][0]: (MOVED[k][1], final[k]) for k in MOVED if k in new}
            if "mask" in new:
                packed = pack_mask(new["mask"], can["columns"], can["rows"])
                values["motionmask"] = ("octet-val", packed)
            add.append(detail_of(MOTION, _replace(slot_of(variable, MOTION), values)))
        if "type" in new:
            slot = _definition(variable)
            if new["type"]:
                add.append(detail_of(slot, self._definition_of(snap, new["type"])))
            else:
                delete = ET.Element("meta-delete", varid=varid, slotid=slot, type="struct")
        return [part for part in (add if len(add) else None, delete) if part is not None]

    @staticmethod
    def _definition_of(snap: Snapshot, type_id: str) -> ET.Element:
        """A port holds a copy of the description of what is connected to it."""
        struct = copy.deepcopy(snap.variables[type_id].find("struct-val"))
        if struct is None or not {"class", "ver", "parms"} <= fields_of(struct).keys():
            raise ConfigRefused(ODD)
        put(struct, "typeid", make("varid-val", type_id))
        return struct

    # ---- Checking ----

    @staticmethod
    def _check_pod(snap: Snapshot, shown: dict[str, Any], key: str, value: Any) -> Any:
        if key == "label":
            return check_label(value)
        if key == "severity":
            return whole_number(WORDS[key], value, 0, len(SEVERITIES) - 1)
        if key == "profile":
            known = {v.get("varid") for v in snap.of("nbAlertProfile")}
            if value != shown["values"][key] and (not isinstance(value, str) or value not in known):
                raise ConfigRefused("This alert profile does not exist")
            return value
        if not isinstance(value, list) or len(value) != len(SEVERITIES):
            raise ConfigRefused("the page sent an incomplete form")
        return [whole_number("Alarm sound", v, 0, len(shown["sounds"]) - 1) for v in value]

    @staticmethod
    def _check_sensor(snap: Snapshot, shown: dict[str, Any], key: str, value: Any) -> Any:
        if key == "label":
            return check_label(value)
        if key == "history":
            if value != shown["values"][key] and value not in shown["history"]:
                raise ConfigRefused("History: choose one of the listed times")
            return whole_number(WORDS[key], value, 0, 10**7)
        return _truth(key, value)

    @staticmethod
    def _check_camera(snap: Snapshot, shown: dict[str, Any], key: str, value: Any) -> Any:
        can, name = shown["can"], WORDS[key]
        if key == "label":  # often empty: a camera is then called after its pod
            return check_label(value) if value != "" else ""
        if key in ("disabled", "flip", "wide", "watch", "outline"):
            return _truth(key, value)
        if key == "schedule":
            return check_schedule(value)
        if key == "mask":
            last = can["columns"] * can["rows"]
            if not isinstance(value, list) or len(value) > last:
                raise ConfigRefused(f"{name}: must be a list")
            return sorted({whole_number(name, v, 0, last - 1) for v in value})
        if key == "interval":
            if value != shown["values"][key] and value not in INTERVALS:
                raise ConfigRefused(f"{name}: choose one of the listed times")
            return whole_number(name, value, 1, 10**7)
        ends = {
            "max_percent": (1, 100), "max_mode": (0, len(can["modes"]) - 1),
            "brightness": (0, 255), "gamma": (0, 255), "light": (0, len(can["lights"]) - 1),
            "red": (0, 254), "blue": (0, 254), "stamp": (0, len(can["stamps"]) - 1),
            "quality": (0, len(can["qualities"]) - 1), "mode": (0, len(can["modes"]) - 1),
            "after": (0, can["longest"] or 1800), "before": (0, can["longest"] or 1800),
            "delay": (0, 1000 * (can["longest"] or 1800)), "sensitivity": (1, 15), "area": (1, 15),
            "pan_x": (-can["pan_x"], can["pan_x"]), "pan_y": (-can["pan_y"], can["pan_y"]),
        }  # fmt: skip
        number = whole_number(name, value, *ends[key])
        if key in ("pan_x", "pan_y") and number % PAN_STEP:
            raise ConfigRefused(f"{name}: must be a multiple of {PAN_STEP}")
        return number

    @staticmethod
    def _complete_camera(shown: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
        """Settings that depend on each other."""
        can, old = shown["can"], shown["values"]
        new = dict(new)
        light = can["lights"][{**old, **new}["light"]]
        if "light" in new and light["red"] is not None:
            # The colors of a preset are stored along with it
            new.update({k: light[k] for k in ("red", "blue")})
        elif {"red", "blue"} & new.keys() and {**old, **new}["light"] != 1:
            raise ConfigRefused("Red and blue can only be set with “Own values” as lighting")
        new = {k: v for k, v in new.items() if v != old[k]}
        if not {"mode", "quality", "after", "before", "delay", "interval"} & new.keys():
            return new
        final = {**old, **new}
        if final["before"] and final["delay"]:
            raise ConfigRefused("A delay is only possible without pictures from before the alert")
        if final["interval"] <= 0:
            raise ConfigRefused("This NetBotz has no time between two pictures. Choose one")
        fastest = can["rates"][final["quality"]][final["mode"]]
        # 33 and 66 ms stand for 30 and 15 pictures a second
        if 1000 / final["interval"] > fastest * 1.02:
            raise ConfigRefused(
                f"At this size and quality, at most {fastest:g} pictures a second are possible"
            )
        early = pictures(final["before"], final["interval"])
        all_of_them = early + pictures(final["after"], final["interval"])
        size = can["sizes"][final["quality"]][final["mode"]]
        for count, limit, said in (
            (early, can["early"], "from before the alert"), (all_of_them, can["total"], "in all"),
        ):  # fmt: skip
            if isinstance(limit, int) and count * size > limit:
                raise ConfigRefused(
                    f"{count} pictures {said} need about {count * size / 1048576:.1f} MB, but only"
                    f" {limit / 1048576:g} MB are possible. Choose a shorter time, fewer pictures a"
                    " second, a smaller size, or more compression"
                )
        return new

    @staticmethod
    def _check_port(snap: Snapshot, shown: dict[str, Any], key: str, value: Any) -> Any:
        if key == "label":
            return check_label(value)
        known = {"", shown["values"]["type"], *(t["id"] for t in shown["types"])}
        if not isinstance(value, str) or value not in known:
            raise ConfigRefused("This cannot be connected to this port")
        return value

    # ---- Words ----

    @staticmethod
    def _word(snap: Snapshot, shown: dict[str, Any], key: str, value: Any) -> str:
        can = shown.get("can", {})
        lists: dict[str, Callable[[], str]] = {
            "severity": lambda: SEVERITIES[value], "max_mode": lambda: can["modes"][value],
            "mode": lambda: can["modes"][value], "quality": lambda: can["qualities"][value],
            "stamp": lambda: can["stamps"][value], "light": lambda: can["lights"][value]["label"],
            "schedule": lambda: times_in_words(value), "gamma": lambda: f"{1 + value / 100:.2f}",
            "history": lambda: f"{value / 3600:g} hours", "max_percent": lambda: f"{value} %",
            "interval": lambda: f"{value / 1000:g} s", "delay": lambda: f"{value / 1000:g} s",
            "mask": lambda: f"{len(value)} squares" if value else "none",
        }  # fmt: skip
        if key in lists:
            try:
                return lists[key]()
            except (IndexError, TypeError):
                return str(value)
        if key in ("profile", "type"):
            named = snap.variables.get(value)
            return label_of(named) if named is not None else value or "Nothing"
        if isinstance(value, bool):
            return "On" if value else "Off"
        return str(value)

    # ---- Trying out ----

    def test_alarm(self, body: dict[str, Any]) -> dict[str, Any]:
        """Play one of the pod's own alarm sounds. This is loud."""
        snap = self._snapshot()
        pod = snap.get(body.get("id"), "nbEnclosure")
        sounds = self._describe(snap, "pod", pod).get("sounds")
        if not sounds:
            raise ConfigRefused("This pod has no alarm sounds")
        sound = whole_number("Alarm sound", body.get("sound"), 1, len(sounds) - 1)
        varid = pod.get("varid", "")
        add = ET.Element("meta-add", updateifexists="yes", varid=varid)
        add.append(detail_of("nbErrorStatusAlarmTest", make("i32-val", sound)))
        if not self._lock.acquire(blocking=False):
            raise Stale("Another change is still being saved. Try again in a moment.")
        try:
            answer = self._client.write(ET.tostring(request_of(add), encoding="unicode"))
        finally:
            self._lock.release()
        if re.search(rb'result="(?!success)', answer):
            raise ApplianceError("the NetBotz refused to play it")
        return {"ok": True}


def _truth(key: str, value: Any) -> bool:
    if not isinstance(value, bool):
        raise ConfigRefused(f"{WORDS[key]}: must be on or off")
    return value


def _replace(old: ET.Element | None, new: dict[str, tuple[str, Any]]) -> ET.Element:
    """A copy of a structure with some fields changed."""
    struct = ET.Element("struct-val")
    for name, element in fields_of(old).items():
        put(struct, name, make(*new[name]) if name in new else copy.deepcopy(element))
    for name, (tag, value) in new.items():
        if name not in fields_of(old):
            put(struct, name, make(tag, value))
    return struct
