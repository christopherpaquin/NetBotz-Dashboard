"""The shared, hand-editable display settings (dashboard.conf).

Saving edits the file line by line, so comments and ordering survive.
"""

from __future__ import annotations

import configparser
import hashlib
import os
import re
import threading
import time
import zoneinfo
from pathlib import Path
from typing import Any

from .alerts import parse_rule

CHOICES: dict[tuple[str, str], tuple[str, ...]] = {
    ("display", "temperature"): ("C", "F"),
    ("display", "time_format"): ("24h", "12h"),
    ("display", "date_format"): ("ymd", "mdy", "dmy"),
    ("display", "theme"): (
        "auto",
        "light",
        "dark",
        "grafana",
        "ubuntu",
        "ubuntu-light",
        "nord",
        "dracula",
        "solarized",
        "solarized-light",
        "gruvbox",
        "synthwave",
        "ocean",
        "midnight",
        "slate",
        "panels",
        "terminal",
        "amber",
        "paper",
        "contrast",
    ),
    ("camera", "rotate"): ("0", "90", "180", "270"),
    ("camera", "flip"): ("none", "horizontal", "vertical"),
    ("sound", "play"): ("off", "critical", "warning"),
}
# On the overview page, @ and a unit id say which unit a widget is about.
WIDGET_RE = re.compile(
    r"(camera|status|motion|device|alerts|unit|(value|chart|gauge|sample):[A-Za-z0-9_.\-]{1,128})"
    r"(@[a-z0-9][a-z0-9-]{0,31})?"
)
SENSOR_RE = re.compile(r"[A-Za-z0-9_.\-]{1,128}")
SIZE_RE = re.compile(r"[0-9]{2,4}x[0-9]{2,4}")
SECTIONS = ("display", "camera", "levels", "messages", "sound", "trend", "layout", "phone")
QUIET_RE = re.compile(r"([01][0-9]|2[0-3]):[0-5][0-9]-([01][0-9]|2[0-3]):[0-5][0-9]")
TREND_RE = re.compile(r"[A-Za-z0-9_.\-]{1,128}(@[a-z0-9][a-z0-9-]{0,31})?")
COLUMNS, MAX_ROW, MAX_HEIGHT, MAX_WIDGETS = 12, 500, 40, 200
BACKUPS = 10


class SettingsError(ValueError):
    """The settings are not valid."""


class Conflict(Exception):
    """Someone else changed the settings first."""


def validate(data: Any) -> dict[str, dict[str, Any]]:
    """Check settings from the file or the web page; fills in defaults."""
    if not isinstance(data, dict) or not set(data) <= set(SECTIONS):
        raise SettingsError("unknown section")
    sections = {name: data.get(name, {}) for name in SECTIONS}
    if not all(isinstance(s, dict) for s in sections.values()):
        raise SettingsError("malformed section")
    known = {
        "display": {"title", "time_zone"},
        "camera": {"refresh", "size"},
        "phone": {"order", "hidden"},
        "sound": {"sound", "repeat", "quiet"},
    }
    clean: dict[str, dict[str, Any]] = {
        "display": {},
        "camera": {},
        "levels": {},
        "sound": {},
        "trend": {},
        "messages": {"all": "on", "appliance": "on", "pods": "on"},
        "layout": {},
        "phone": {},
    }
    for section, extra in known.items():
        allowed = extra | {k for s, k in CHOICES if s == section}
        for key in sections[section]:
            if key not in allowed:
                raise SettingsError(f"[{section}] has an unknown setting: {str(key)[:40]}")
    for (section, key), options in CHOICES.items():
        value = str(sections[section].get(key, options[0]))
        if value not in options:
            raise SettingsError(f"{key} must be one of: {', '.join(options)}")
        clean[section][key] = value
    title = str(sections["display"].get("title") or "auto").strip()
    if not title.isprintable() or not 1 <= len(title) <= 80:
        raise SettingsError("title must be 1 to 80 characters on one line")
    clean["display"]["title"] = title
    zone = str(sections["display"].get("time_zone") or "browser")
    if zone != "browser":
        try:
            zoneinfo.ZoneInfo(zone)
        except (ValueError, OSError, zoneinfo.ZoneInfoNotFoundError):
            raise SettingsError(f"unknown time zone: {zone[:60]}") from None
    clean["display"]["time_zone"] = zone
    refresh = str(sections["camera"].get("refresh", 1))
    if not re.fullmatch(r"[0-9]{1,2}", refresh) or not 1 <= int(refresh) <= 60:
        raise SettingsError("refresh must be 1 to 60 seconds")
    clean["camera"]["refresh"] = int(refresh)

    size = str(sections["camera"].get("size") or "640x480")
    if not SIZE_RE.fullmatch(size):
        raise SettingsError("size must look like 640x480")
    clean["camera"]["size"] = size
    sound = str(sections["sound"].get("sound") or "")
    if sound and not SENSOR_RE.fullmatch(sound):
        raise SettingsError("[sound] sound must be the id of an audio alert")
    repeat = str(sections["sound"].get("repeat") or 0)
    if not re.fullmatch(r"[0-9]{1,2}", repeat) or int(repeat) > 60:
        raise SettingsError("[sound] repeat must be 0 to 60 minutes")
    quiet = str(sections["sound"].get("quiet") or "").replace(" ", "")
    if quiet and not QUIET_RE.fullmatch(quiet):
        raise SettingsError("[sound] quiet must look like 22:00-07:00")
    clean["sound"].update(sound=sound, repeat=int(repeat), quiet=quiet)
    if len(sections["trend"]) > MAX_WIDGETS:
        raise SettingsError("too many trend settings")
    for name, value in sections["trend"].items():
        if not TREND_RE.fullmatch(str(name)) or value not in ("on", "off"):
            raise SettingsError(f"[trend] {str(name)[:60]} must be on or off")
        clean["trend"][name] = value
    for key in ("order", "hidden"):
        names = sections["phone"].get(key) or []
        names = names.split() if isinstance(names, str) else names
        if not isinstance(names, list) or len(names) > MAX_WIDGETS:
            raise SettingsError(f"[phone] {key} must be a list of widgets")
        for widget in names:
            if not isinstance(widget, str) or not WIDGET_RE.fullmatch(widget):
                raise SettingsError(f"[phone] unknown widget: {str(widget)[:60]}")
        clean["phone"][key] = list(dict.fromkeys(names))

    if len(sections["levels"]) > MAX_WIDGETS:
        raise SettingsError("too many warning levels")
    for sensor, rule in sections["levels"].items():
        if not SENSOR_RE.fullmatch(str(sensor)):
            raise SettingsError(f"[levels] has a bad sensor name: {str(sensor)[:60]}")
        text = " ".join(str(rule).split())
        if not text.isprintable() or len(text) > 120:
            raise SettingsError(f"[levels] {sensor} is not valid")
        try:
            parse_rule(text)
        except ValueError as exc:
            raise SettingsError(f"[levels] {sensor} {exc}") from exc
        clean["levels"][sensor] = text

    if len(sections["messages"]) > MAX_WIDGETS:
        raise SettingsError("too many message settings")
    for name, value in sections["messages"].items():
        if not SENSOR_RE.fullmatch(str(name)) or value not in ("on", "off"):
            raise SettingsError(f"[messages] {str(name)[:60]} must be on or off")
        clean["messages"][name] = value

    if len(sections["layout"]) > MAX_WIDGETS:
        raise SettingsError("too many widgets")
    for widget, place in sections["layout"].items():
        if not WIDGET_RE.fullmatch(str(widget)):
            raise SettingsError(f"unknown widget: {str(widget)[:60]}")
        numbers = place.split() if isinstance(place, str) else place
        if (
            not isinstance(numbers, list)
            or len(numbers) != 4
            or not all(re.fullmatch(r"[0-9]{1,3}", str(n)) for n in numbers)
        ):
            raise SettingsError(f"{widget} needs four numbers: column row width height")
        column, row, width, height = (int(n) for n in numbers)
        if not (
            1 <= column
            and 1 <= width
            and column + width - 1 <= COLUMNS
            and 1 <= row <= MAX_ROW
            and 1 <= height <= MAX_HEIGHT
        ):
            raise SettingsError(f"{widget} does not fit the {COLUMNS}-column page")
        clean["layout"][widget] = [column, row, width, height]
    return clean


def parse(text: str) -> dict[str, dict[str, Any]]:
    parser = configparser.ConfigParser(
        interpolation=None, delimiters=("=",), comment_prefixes=("#",), default_section="\0"
    )
    parser.optionxform = str  # type: ignore[assignment,method-assign]
    try:
        parser.read_string(text)
    except configparser.Error as exc:
        raise SettingsError(str(exc).replace("\n", " ")) from exc
    return validate({name: dict(parser[name]) for name in parser.sections()})


def update_text(text: str, settings: dict[str, dict[str, Any]]) -> str:
    """Rewrite only the values that changed, keeping everything else."""
    wanted = {
        section: {
            key: " ".join(map(str, value)) if isinstance(value, list) else str(value)
            for key, value in values.items()
        }
        for section, values in settings.items()
    }
    output: list[str] = []
    section = ""

    def finish() -> None:
        """Add this section's remaining settings after its last used line."""
        end = len(output)
        while end and not output[end - 1].strip():
            end -= 1
        output[end:end] = [f"{k} = {v}" for k, v in wanted.pop(section, {}).items()]

    for line in text.splitlines():
        header = re.fullmatch(r"\s*\[(.+)\]\s*", line)
        if header:
            finish()
            section = header[1]
        elif "=" in line and not line.lstrip().startswith("#") and section in settings:
            key = line.partition("=")[0].strip()
            if key not in wanted.get(section, {}):
                continue  # a widget that was removed
            value = wanted[section].pop(key)
            if line.partition("=")[2].strip() != value:
                line = f"{key} = {value}"
        output.append(line)
    finish()
    for name, values in wanted.items():
        output += ["", f"[{name}]"] + [f"{k} = {v}" for k, v in values.items()]
    return "\n".join(output) + "\n"


PAGE_HEADER = """\
# NetBotz Dashboard: one page. See dashboard.conf for what each setting means.
# Units, clock, and theme are shared by all pages and are set there, not here.

"""


class Settings:
    """One settings file. All pages share one lock, because saving one page can
    also change the display settings that they have in common."""

    def __init__(self, path: Path, lock: threading.RLock | None = None, page: bool = False) -> None:
        self._path = path
        self.lock = lock or threading.RLock()
        # A page of a further unit, which has only its title under [display].
        self._page = page
        self._good: dict[str, dict[str, Any]] = validate({})

    def _read(self) -> tuple[str, str]:
        try:
            text = self._path.read_text(encoding="utf-8")
        except FileNotFoundError:
            text = ""
        return text, hashlib.sha256(text.encode()).hexdigest()[:16]

    def current(self) -> dict[str, Any]:
        """Settings plus `version`. A broken hand edit keeps the last good
        settings in use and is reported in `error`."""
        with self.lock:
            error = None
            try:
                text, version = self._read()
                self._good = parse(text)
            except (SettingsError, OSError, UnicodeDecodeError) as exc:
                error = f"{self._path.name}: {exc}"
                version = "invalid"
            return {**self._good, "version": version, "error": error}

    def save(self, data: Any, version: str) -> None:
        validate(data)
        with self.lock:
            text, now = self._read()
            if now != version:
                raise Conflict("The settings were changed by someone else. Reload and try again.")
            # A page from an older version does not know newer sections, so a
            # missing one is kept. An empty one is a request to clear it.
            clean = validate({**parse(text), **data})
            wanted = clean
            if self._page:
                title = {"title": clean["display"]["title"]}
                clean = {**clean, "display": validate({"display": title})["display"]}
                wanted = {**clean, "display": title}
            updated = update_text(text or (PAGE_HEADER if self._page else ""), wanted)
            if parse(updated) != clean:
                raise SettingsError("could not update the settings file safely; edit it by hand")
            if updated == text:
                return
            if text:
                stamp = time.strftime("%Y%m%d-%H%M%S")
                backup = self._path.with_name(f"{self._path.name}.bak-{stamp}")
                extra = 1
                while backup.exists():
                    backup = backup.with_name(f"{self._path.name}.bak-{stamp}-{extra}")
                    extra += 1
                backup.write_text(text, encoding="utf-8")
            temporary = self._path.with_name(f".{self._path.name}.tmp")
            temporary.write_text(updated, encoding="utf-8")
            os.replace(temporary, self._path)
            old = sorted(
                self._path.parent.glob(f"{self._path.name}.bak-*"),
                key=lambda p: p.stat().st_mtime_ns,
            )
            for path in old[:-BACKUPS]:
                path.unlink(missing_ok=True)


class PageSettings:
    """The settings of a further page: its own file, with the shared display
    settings of dashboard.conf merged in."""

    def __init__(self, shared: Settings, path: Path) -> None:
        self._shared = shared
        self._own = Settings(path, shared.lock, page=True)

    def current(self) -> dict[str, Any]:
        with self._shared.lock:
            shared, own = self._shared.current(), self._own.current()
        return {
            **own,
            "display": {**shared["display"], "title": own["display"]["title"]},
            "version": f"{shared['version']}-{own['version']}",
            "error": shared["error"] or own["error"],
        }

    def save(self, data: Any, version: str) -> None:
        clean = validate(data)
        with self._shared.lock:
            shared, own = self._shared.current(), self._own.current()
            if version != f"{shared['version']}-{own['version']}":
                raise Conflict("The settings were changed by someone else. Reload and try again.")
            if "display" in data:
                display = {**clean["display"], "title": shared["display"]["title"]}
                if display != shared["display"]:
                    self._shared.save({"display": display}, shared["version"])
            self._own.save(data, own["version"])
