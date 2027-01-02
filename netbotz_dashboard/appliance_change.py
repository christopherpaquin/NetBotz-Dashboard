"""What every change of the appliance has in common: reading its variables,
building a request, and sending it once with a record of what came of it.
"""

from __future__ import annotations

import contextlib
import json
import logging
import math
import re
import threading
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

from .appliance_config import CONFIRM_SECONDS, ConfigRefused, Stale, accepted
from .client import ApplianceError, Client, OutcomeUnknown
from .store import Store

log = logging.getLogger(__name__)
ALWAYS = "0 0 0 0 0 0 0"
ODD = "This NetBotz stores it in a way we do not know"


def text_of(element: ET.Element | None) -> str:
    return (element.text or "").strip() if element is not None else ""


def fields_of(struct: ET.Element | None) -> dict[str, ET.Element]:
    """The values in a structure by name, or nothing if it is an odd one."""
    if struct is None or struct.tag != "struct-val":
        return {}
    return {e.get("fieldid", ""): e[0] for e in struct if len(e) == 1}


def slot_of(variable: ET.Element, name: str) -> ET.Element | None:
    return variable.find(f"metadata[@slotid='{name}']/*")


def label_of(variable: ET.Element) -> str:
    return " ".join(text_of(slot_of(variable, "nbLabel")).split()) or variable.get("varid", "")


def number_of(text: str) -> float | None:
    try:
        number = float(text)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def value_of(element: ET.Element | None) -> Any:
    """A stored value in the form that the page uses. Passwords stay empty."""
    if element is None or element.tag == "password-val":
        return ""
    if element.tag == "bool-val":
        return element.get("val") == "true"
    if element.tag in ("double-val", "i32-val", "u32-val", "utc-val"):
        number = number_of(text_of(element))
        return number if element.tag == "double-val" or number is None else int(number)
    if element.tag.endswith("-list-val"):
        return [text_of(e) for e in element]
    return text_of(element)


def make(tag: str, value: Any) -> ET.Element:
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


def put(struct: ET.Element, name: str, value: ET.Element) -> None:
    ET.SubElement(struct, "struct-element", fieldid=name).append(value)


def in_order(item: tuple[str, Any]) -> tuple[str, int]:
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


def whole_number(label: str, value: Any, low: float, high: float) -> int:
    if type(value) is not int or not low <= value <= high:
        raise ConfigRefused(f"{label}: must be a whole number from {low:g} to {high:g}")
    return value


def times_in_words(schedule: Any) -> str:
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


def request_of(*parts: ET.Element) -> ET.Element:
    root = ET.Element("variable-write", {"rollback-on-error": "yes"})
    root.extend(parts)
    return root


def detail_of(name: str, value: ET.Element) -> ET.Element:
    detail = ET.Element("metadata", slotid=name)
    detail.append(value)
    return detail


class Changes:
    """Reads and changes one part of a unit. `lock` is the one that other changes of
    the same unit use."""

    CLASSES: tuple[str, ...] = ()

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

    def _snapshot(self) -> Snapshot:
        now, variables = self._client.classes(self.CLASSES)
        return Snapshot(now, {v.get("varid", ""): v for v in variables})

    @contextlib.contextmanager
    def _alone(self) -> Iterator[None]:
        """Nobody else changes this unit from here in the meantime."""
        if not self._lock.acquire(blocking=False):
            raise Stale("Another change is still being saved. Try again in a moment.")
        try:
            yield
        finally:
            self._lock.release()

    def _change(self, plan: Callable[[Snapshot], Plan]) -> dict[str, Any]:
        with self._alone():
            return self._send(plan(self._snapshot()))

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
        log.info("NetBotz device setting %s changed: %s", plan.varid, outcome)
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
