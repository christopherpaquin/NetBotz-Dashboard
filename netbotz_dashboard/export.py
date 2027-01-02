"""The history of several sensors as a table, one row for each stored reading."""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timezone, tzinfo
from typing import Any
from zoneinfo import ZoneInfo

from .store import Store

SEPARATORS = {"comma": ",", "semicolon": ";", "tab": "\t"}
MAX_SENSORS = 200
# Spreadsheets take a cell that starts like this for a formula
FORMULA_RE = re.compile(r"[=+\-@\t\r]")
UNITS = {"PctRH": "%", "DegC": "°C"}


@dataclass
class Series:
    unit: str  # the NetBotz it belongs to
    store: Store
    sensor: dict[str, Any]


def _cell(text: str) -> str:
    return f"'{text}" if FORMULA_RE.match(text) else text


def _zone(name: str) -> tzinfo | None:
    """None is for plain milliseconds."""
    if name == "ms":
        return None
    if name == "utc":
        return timezone.utc
    if not re.fullmatch(r"[A-Za-z0-9_+\-/]{1,64}", name) or name.startswith("/"):
        raise ValueError("unknown time zone")
    try:
        return ZoneInfo(name)
    except Exception as exc:  # it raises several unrelated kinds
        raise ValueError("unknown time zone") from exc


def table(
    series: list[Series], start: int, end: int, separator: str, zone: str, fahrenheit: bool
) -> Iterator[bytes]:
    """The parts of the file. Raises ValueError before the first one if anything that
    was asked for is not possible."""
    if separator not in SEPARATORS:
        raise ValueError("unknown separator")
    if not 1 <= len(series) <= MAX_SENSORS:
        raise ValueError(f"choose from 1 to {MAX_SENSORS} sensors")
    return _rows(series, start, end, SEPARATORS[separator], zone, _zone(zone), fahrenheit)


def _rows(
    series: list[Series], start: int, end: int, separator: str, name: str, zone: tzinfo | None,
    fahrenheit: bool,
) -> Iterator[bytes]:  # fmt: skip
    text = io.StringIO()
    writer = csv.writer(text, delimiter=separator, lineterminator="\r\n")

    def flush() -> bytes:
        part = text.getvalue().encode()
        text.seek(0)
        text.truncate()
        return part

    writer.writerow([f"time ({name})", "netbotz", "sensor", "value", "measure", "sensor id"])
    yield "﻿".encode() + flush()  # so that spreadsheets read ° correctly
    for one in series:
        sensor, states = one.sensor, one.sensor["states"]
        measure = UNITS.get(sensor["unit"], sensor["unit"])
        convert = fahrenheit and measure == "°C"
        about = [_cell(one.unit), _cell(sensor["label"])]
        last = ["°F" if convert else _cell(measure), _cell(sensor["id"])]
        for batch in one.store.batches(sensor["id"], start, end):
            for ms, value in batch:
                shown: Any = value
                if value is None:
                    shown = ""
                elif states:
                    number = int(value)
                    shown = _cell(states[number]) if 0 <= number < len(states) else number
                elif convert:
                    shown = round(value * 9 / 5 + 32, 3)
                moment = (
                    ms if zone is None
                    else datetime.fromtimestamp(ms / 1000, zone).strftime("%Y-%m-%d %H:%M:%S")
                )  # fmt: skip
                writer.writerow([moment, *about, shown, *last])
            yield flush()
