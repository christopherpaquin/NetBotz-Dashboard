"""The alerts that the NetBotz itself raised: reading them with their pictures and
graphs, and marking one as resolved.

The NetBotz keeps an alert for about a day after it is over.
"""

from __future__ import annotations

import re
import threading
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable
from typing import Any

from .appliance_change import (
    Changes,
    Plan,
    Snapshot,
    fields_of,
    label_of,
    make,
    put,
    request_of,
    slot_of,
    text_of,
    value_of,
)
from .appliance_config import ConfigRefused, Stale
from .client import ApplianceError, Client
from .store import Store

FILESET_RE = re.compile(r"nbFileSet_[A-Za-z0-9_]{1,80}")
MAX_NOTE = 500
KNOWN_FOR = 60.0  # seconds that a list of file sets is used again
IMAGES = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG\r\n\x1a\n": "image/png"}


def _flag(element: ET.Element | None) -> bool:
    return value_of(element) is True


def _whole(element: ET.Element | None) -> int | None:
    text = text_of(element)
    return int(text) if text.isdigit() else None


def _words(element: ET.Element | None) -> str:
    """A text, or a list of them, as one."""
    if element is None:
        return ""
    found = [text_of(e) for e in element] if element.tag.endswith("-list-val") else []
    return " ".join(" ".join(found or [text_of(element)]).split())


class ApplianceAlerts(Changes):
    CLASSES = ("nbErrorCond", "nbFileSet", "nbErrorType", "nbSensor", "nbEnclosure")

    def __init__(
        self,
        client: Client,
        store: Store,
        lock: threading.Lock,
        *args: Any,
        clock: Callable[[], float] = time.monotonic,
        **kwargs: Any,
    ) -> None:
        super().__init__(client, store, lock, *args, **kwargs)
        self._clock = clock
        self._files: dict[str, int] = {}  # file set -> number of files
        self._files_until = 0.0

    def read(self) -> dict[str, Any]:
        snap = self._snapshot()
        offset = snap.now - self._now()
        files: dict[str, list[dict[str, Any]]] = {}
        for variable in snap.of("nbFileSet"):
            about = self._file_set(variable, offset)
            if about:
                files.setdefault(text_of(slot_of(variable, "nbErrorCondID")), []).append(about)
        self._remember(snap)
        names = {v.get("varid"): label_of(v) for n in ("nbSensor", "nbEnclosure", "nbErrorType")
                 for v in snap.of(n)}  # fmt: skip
        alerts, cleared = [], self._store.cleared()
        for variable in snap.of("nbErrorCond"):
            found, varid = fields_of(variable.find("struct-val")), variable.get("varid", "")
            started, ended = _whole(found.get("starttime")), _whole(found.get("resolvetime"))
            over = _flag(slot_of(variable, "nbErrorResolved"))
            sensor = text_of(slot_of(variable, "nbSensorID"))
            pod = text_of(slot_of(variable, "nbEncID"))
            alerts.append(
                {
                    "id": varid, "version": _version(variable), "resolved": over,
                    "cleared": over and varid in cleared,
                    "label": label_of(variable),
                    "text": _words(slot_of(variable, "nbDescription")),
                    "kind": names.get(text_of(found.get("errortype")), ""),
                    "severity": text_of(found.get("severity")),
                    "sensor": names.get(sensor, sensor), "sensor_id": sensor,
                    "pod": names.get(pod, pod),
                    "started": started - offset if started is not None else None,
                    "ended": ended - offset if over and ended is not None else None,
                    "about": _words(found.get("user_resp_desc")),
                    "link": _words(found.get("user_url")),
                    # Who marked it as resolved, if someone did
                    "by": text_of(found.get("manual_resolve_uid")) if over else "",
                    "note": text_of(found.get("manual_resolve_note")) if over else "",
                    "files": files.get(varid, []),
                }
            )  # fmt: skip
        alerts.sort(key=lambda a: (a["resolved"], -(a["ended"] or a["started"] or 0)))
        return {"alerts": alerts}

    @staticmethod
    def _file_set(variable: ET.Element, offset: int) -> dict[str, Any] | None:
        found = fields_of(variable.find("struct-val"))
        varid, count = variable.get("varid", ""), _whole(found.get("numfiles"))
        path = variable.get("classpath", "").split("/")
        graph = "nbGraphFileSet" in path
        if not FILESET_RE.fullmatch(varid) or not count:
            return None
        if not graph and "nbJPEGSeqFileSet" not in path:
            return None  # sound, and whatever else there may be
        times = [_whole(found.get(f"capturetime_{n}")) for n in range(min(count, 10000))]
        return {
            "id": varid, "graph": graph, "count": count, "label": label_of(variable),
            "times": [t - offset if t is not None else None for t in times] if not graph else [],
        }  # fmt: skip

    def clear(self, body: dict[str, Any]) -> dict[str, Any]:
        """Take alerts that are over off our list, or put them back. The NetBotz itself
        is not changed."""
        ids, back = body.get("ids"), body.get("back") is True
        if not isinstance(ids, list) or not ids or len(ids) > 500:
            raise ConfigRefused("which alerts?")
        over = {a["id"] for a in self.read()["alerts"] if a["resolved"]}
        if not all(isinstance(i, str) and i in over for i in ids):
            raise Stale("One of them is not over, or is gone. Only alerts that are over can go.")
        self._store.set_cleared(ids, None if back else self._now())
        return {"ok": True}

    # ---- Pictures ----

    def _remember(self, snap: Snapshot) -> None:
        self._files = {
            v.get("varid", ""): _whole(fields_of(v.find("struct-val")).get("numfiles")) or 0
            for v in snap.of("nbFileSet")
        }
        self._files_until = self._clock() + KNOWN_FOR

    def picture(self, file_set: str, number: int) -> tuple[bytes, str]:
        """One picture or graph. Raises LookupError if there is none."""
        if not FILESET_RE.fullmatch(file_set):
            raise LookupError(file_set)
        if file_set not in self._files or self._clock() > self._files_until:
            _, variables = self._client.classes(("nbFileSet",))
            self._remember(Snapshot(0, {v.get("varid", ""): v for v in variables}))
        if not 0 <= number < self._files.get(file_set, 0):
            raise LookupError(file_set)
        data = self._client.capture(file_set, number)
        for start, kind in IMAGES.items():
            if data.startswith(start):
                return data, kind
        raise ApplianceError("the NetBotz did not return a picture")

    # ---- Resolving ----

    def resolve(self, body: dict[str, Any], who: str) -> dict[str, Any]:
        """Mark an alert as resolved, even if its cause persists. The NetBotz then
        reports it again only after the reading was normal in between."""
        note = body.get("note", "")
        if not isinstance(note, str) or len(note) > MAX_NOTE:
            raise ConfigRefused(f"Comment: use at most {MAX_NOTE} characters")
        note = " ".join(note.split())
        if not note.isprintable():
            raise ConfigRefused("Comment: use only ordinary characters")
        return self._change(lambda snap: self._plan_resolve(snap, body, note, who))

    @staticmethod
    def _plan_resolve(snap: Snapshot, body: dict[str, Any], note: str, who: str) -> Plan:
        variable = snap.get(body.get("id"), "nbErrorCond")
        if _flag(slot_of(variable, "nbErrorResolved")):
            raise Stale("This alert is already over")
        if body.get("version") != _version(variable):
            raise Stale("This changed in the meantime. Reload and try again.")
        varid, path = variable.get("varid", ""), variable.get("classpath", "")
        struct = ET.Element("struct-val")
        put(struct, "manual_resolve", make("bool-val", True))
        put(struct, "manual_resolve_note", make("string-val", note))
        put(struct, "manual_resolve_uid", make("string-val", who))
        update = ET.Element("variable-update", mergestruct="yes")
        # Not persistent: the NetBotz forgets its alerts when it restarts
        attributes = {"varid": varid, "class": path.rsplit("/", 1)[-1], "classpath": path,
                      "persistent": "no"}  # fmt: skip
        ET.SubElement(update, "variable", attributes).append(struct)

        def done(after: Snapshot) -> bool:
            now = after.variables.get(varid)
            return now is not None and _flag(slot_of(now, "nbErrorResolved"))

        wanted = {"Resolved": "yes", **({"Comment": note} if note else {})}
        before = dict.fromkeys(wanted, "")
        return Plan(
            f"Alert: {label_of(variable)}"[:200], varid, request_of(update), before, wanted, done
        )


def _version(variable: ET.Element) -> str:
    """One alert keeps its id and start until it is over. Its text follows the reading,
    so that is no reason to refuse anything."""
    started = text_of(fields_of(variable.find("struct-val")).get("starttime"))
    return f"{started}-{'over' if _flag(slot_of(variable, 'nbErrorResolved')) else 'on'}"
