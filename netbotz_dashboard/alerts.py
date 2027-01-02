"""Warning levels and Slack alerts.

`Alerter.tick` is the only place levels are evaluated. The collector's thread
calls it after every poll, whether or not the poll worked. It writes each level
change and its outgoing message in one transaction. `Sender` delivers messages
at least once: if Slack accepts one but the answer is lost, it is sent again,
so each carries its alert number.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

log = logging.getLogger(__name__)
LEVELS = ("ok", "warning", "critical")
HOLD_MS = 60_000
OUTAGE_MS = 300_000
EXPIRES_MS = 86_400_000
APPLIANCE = "appliance"
POD = "pod."
PENDING, SENT, NOT_SENT = 0, 1, 2
NUMBER_RE = re.compile(r"(-?[0-9]{1,12}(?:\.[0-9]{1,4})?)([CF]?)")


@dataclass(frozen=True)
class Limits:
    """Limits for a numeric sensor; temperatures in Celsius."""

    low_critical: float | None
    low_warning: float | None
    high_warning: float | None
    high_critical: float | None

    def level(self, value: float, margin: float = 0.0) -> int:
        """Severity of a value. A margin makes the limits stricter."""

        def low(limit: float | None) -> bool:
            return limit is not None and value < limit + margin

        def high(limit: float | None) -> bool:
            return limit is not None and value > limit - margin

        if low(self.low_critical) or high(self.high_critical):
            return 2
        return int(low(self.low_warning) or high(self.high_warning))


@dataclass(frozen=True)
class StateRule:
    """A named state of a door, leak, or similar sensor that is a problem."""

    severity: int
    state: str


def parse_rule(text: str) -> Limits | StateRule:
    words = text.split()
    if len(words) >= 2 and words[0] in LEVELS[1:]:
        return StateRule(LEVELS.index(words[0]), " ".join(words[1:]))
    if len(words) != 4:
        raise ValueError("needs four limits, or a level and a state")
    numbers: list[float | None] = []
    for word in words:
        match = NUMBER_RE.fullmatch(word)
        if word == "-":
            numbers.append(None)
        elif match:
            number = float(match[1])
            numbers.append((number - 32) * 5 / 9 if match[2] == "F" else number)
        else:
            raise ValueError(f"is not a limit: {word[:20]}")
    given = [n for n in numbers if n is not None]
    if not given:
        raise ValueError("needs at least one limit")
    lows = [n for n in numbers[:2] if n is not None]
    highs = [n for n in numbers[2:] if n is not None]
    if given != sorted(given) or (lows and highs and max(lows) >= min(highs)):
        raise ValueError("limits must go from lowest to highest")
    return Limits(*numbers)


def margin_for(unit: str) -> float:
    return {"DegC": 0.5, "PctRH": 1.0}.get(unit, 0.0)


def show(value: float | None, unit: str, states: list[str], fahrenheit: bool) -> str:
    if value is None:
        return "no reading"
    if states:
        return states[int(value)] if 0 <= value < len(states) else str(int(value))
    if unit == "DegC":
        return f"{value * 9 / 5 + 32:.1f}°F" if fahrenheit else f"{value:.1f}°C"
    if unit == "bit/s":
        return f"{value / 1e6:.2f} Mb/s"
    return f"{value:.1f}%" if unit == "PctRH" else f"{value:.1f} {unit}".strip()


def wanted(messages: dict[str, str], sensor: str) -> bool:
    """Whether this sensor's alerts are to be sent."""
    key = "pods" if sensor.startswith(POD) else sensor
    return "off" not in (messages["all"], messages.get(key))


class Alerter:
    def __init__(self, store: Any, settings: Any, started_ms: int, deliver: bool) -> None:
        self._store, self._settings = store, settings
        self._started, self._deliver = started_ms, deliver
        self._grace = 0
        # sensor -> (rule text, severity it may change to, since when)
        self._waiting: dict[str, tuple[str, int, int]] = {}

    def expect_restart(self, now: int) -> None:
        """The unit will restart because of a change made here. That takes up
        to five minutes, so an outage counts only after twice as long."""
        self._grace = now + OUTAGE_MS

    def _held(self, key: str, rule: str, level: int, now: int, hold: int) -> bool:
        """True once a new level has lasted `hold` milliseconds."""
        waiting = self._waiting.get(key)
        if waiting is None or waiting[:2] != (rule, level):
            waiting = self._waiting[key] = (rule, level, now)
        if now - waiting[2] < hold:
            return False
        del self._waiting[key]
        return True

    def tick(
        self,
        now: int,
        fresh: Callable[[dict[str, Any]], bool],
        pods: dict[str, tuple[str, int | None]] | None = None,
    ) -> None:
        """Evaluate everything once. `fresh` tells whether a stored sensor
        value is current; one that is not never starts or ends an alert.
        `pods` holds the current pod states, or None if they are unknown."""
        settings = self._settings.current()
        fahrenheit = settings["display"]["temperature"] == "F"
        active = self._store.alert_levels()
        rules = {k: (text, parse_rule(text)) for k, text in settings["levels"].items()}
        changes: list[tuple[str, str, int, str]] = []
        self._waiting = {k: w for k, w in self._waiting.items() if k in rules or k.startswith(POD)}

        last = self._store.last_poll() or 0
        if APPLIANCE not in active:
            # Time when this program was not running is not an outage. But a
            # restart during an outage must not look like a recovery.
            last = max(last, self._started, self._grace)
        down = 2 if now - last > OUTAGE_MS else 0
        if down != active.get(APPLIANCE, 0):
            text = "has stopped answering" if down else "is answering again"
            changes.append((APPLIANCE, "NetBotz", down, text))

        gone_pods: list[str] = []
        if pods is None:
            self._waiting = {k: w for k, w in self._waiting.items() if not k.startswith(POD)}
        else:
            self._waiting = {
                k: w for k, w in self._waiting.items()
                if not k.startswith(POD) or k[len(POD) :] in pods
            }  # fmt: skip
            gone_pods = [k for k in active if k.startswith(POD) and k[len(POD) :] not in pods]
            for pod, (label, state) in pods.items():
                key, level = POD + pod, int(state != 2)
                if state is None:  # neither starts, continues, nor ends anything
                    self._waiting.pop(key, None)
                elif level == active.get(key, 0):
                    self._waiting.pop(key, None)
                elif self._held(key, "pod", level, now, HOLD_MS):
                    words = ("is disconnected", "has an error", "is connected again")
                    changes.append((key, label, level, words[state]))

        for sensor in self._store.sensors():
            key = sensor["id"]
            if key not in rules:
                continue
            text, rule = rules[key]
            value, before = sensor["value"], active.get(key, 0)
            if value is None or not fresh(sensor):
                self._waiting.pop(key, None)
                continue
            if isinstance(rule, StateRule):
                name = show(value, "", sensor["states"], False)
                level, hold = (rule.severity if " ".join(name.split()) == rule.state else 0), 0
            elif sensor["states"]:
                continue
            else:
                level, hold = rule.level(value), HOLD_MS
                if level < before:
                    level = min(before, rule.level(value, margin_for(sensor["unit"])))
            if level == before:
                self._waiting.pop(key, None)
                continue
            if self._held(key, text, level, now, hold):
                shown = show(value, sensor["unit"], sensor["states"], fahrenheit)
                changes.append((key, sensor["label"], level, f"is {shown}"))

        # After a broken hand edit the limits are unknown, not removed.
        gone = (
            []
            if settings["error"]
            else [k for k in active if k != APPLIANCE and k not in rules and not k.startswith(POD)]
        )
        gone += gone_pods
        if changes or gone:
            chosen = settings["messages"]
            rows = []
            for sensor_id, label, level, text in changes:
                on = wanted(chosen, sensor_id)
                sent = PENDING if self._deliver and on else NOT_SENT
                reason = None if on or not self._deliver else "turned off"
                rows.append((sensor_id, label, level, text, sent, reason))
            self._store.record_alerts(now, rows, gone)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


class DeliveryError(Exception):
    """A message was not delivered. The text is safe to show: it never holds
    the webhook address or anything the server said."""

    def __init__(self, message: str, *, permanent: bool) -> None:
        super().__init__(message)
        self.permanent = permanent


class Slack:
    def __init__(self, url: str, timeout: float = 10.0) -> None:
        self._url, self._timeout = url, timeout
        self._open = urllib.request.build_opener(_NoRedirect).open

    def post(self, text: str) -> None:
        request = urllib.request.Request(  # noqa: S310 (https is checked by config)
            self._url,
            data=json.dumps({"text": text}).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with self._open(request, timeout=self._timeout):
                return
        except urllib.error.HTTPError as exc:
            exc.close()
            permanent = exc.code < 500 and exc.code not in (408, 429)
            raise DeliveryError(f"Slack answered HTTP {exc.code}", permanent=permanent) from None
        except Exception:
            # The original error can contain the address, so it is not kept.
            raise DeliveryError("could not reach Slack", permanent=False) from None


def message(title: str, row: dict[str, Any]) -> str:
    icon, word = {
        0: (":white_check_mark:", "Back to normal"),
        1: (":warning:", "Warning"),
        2: (":rotating_light:", "Critical"),
    }[row["level"]]
    text = f"{icon} *{word}:* {{}} {{}}\n{{}}, alert #{row['id']}"
    safe = (
        s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        for s in (row["label"], row["text"], title)
    )
    return text.format(*safe)


class Sender:
    """Delivers queued messages, oldest first."""

    def __init__(
        self,
        store: Any,
        slack: Slack,
        title: Callable[[], str],
        now_ms: Callable[[], int],
        messages: Callable[[], dict[str, str]],
    ) -> None:
        self._store, self._slack, self._title, self._now = store, slack, title, now_ms
        self._messages = messages
        self.error: str | None = None

    def send_waiting(self) -> bool:
        """Send what can be sent. False means to try again later."""
        for row in self._store.waiting_alerts():
            if self._now() - row["ms"] > EXPIRES_MS:
                self._store.close_alert(row["id"], NOT_SENT, "too old to send")
                continue
            if not wanted(self._messages(), row["sensor"]):
                self._store.close_alert(row["id"], NOT_SENT, "turned off")
                continue
            try:
                self._slack.post(message(self._title(), row))
            except DeliveryError as exc:
                self.error = str(exc)
                log.warning("alert #%d not sent: %s", row["id"], exc)
                if not exc.permanent:
                    return False
                self._store.close_alert(row["id"], NOT_SENT, str(exc))
                continue
            self.error = None
            self._store.close_alert(row["id"], SENT, None)
        return True

    def test(self) -> None:
        self._slack.post(f":wave: Test message from {self._title()}. Alerts will look like this.")
        self.error = None

    def run(self, stop: threading.Event) -> None:
        delay = 5.0
        while not stop.wait(delay):
            try:
                delay = 5.0 if self.send_waiting() else min(300.0, delay * 2)
            except Exception:
                log.exception("sending alerts failed")
                delay = 60.0


def is_quiet(span: str, minute: int) -> bool:
    """Whether a minute of the day is within HH:MM-HH:MM, also over midnight."""
    if not span:
        return False
    start, end = (int(t[:2]) * 60 + int(t[3:]) for t in span.split("-"))
    return start <= minute < end if start <= end else minute >= start or minute < end


def minute_of_day() -> int:
    now = time.localtime()
    return now.tm_hour * 60 + now.tm_min


class Chime:
    """Plays a sound on the unit's speaker while there is an alert that nobody
    has marked as seen. Independent of Slack, with a thread of its own.

    An alert sounds once, and again every `repeat` minutes if that is not 0.
    During quiet hours nothing plays; what is still going on sounds afterwards.
    """

    RETRY_MS = 60_000

    def __init__(
        self,
        store: Any,
        settings: Any,
        play: Callable[[str], None],
        now_ms: Callable[[], int],
        minute: Callable[[], int] = minute_of_day,
    ) -> None:
        self._store, self._settings, self._play = store, settings, play
        self._now, self._minute = now_ms, minute
        self._failed = 0

    def tick(self) -> None:
        chosen, now = self._settings.current()["sound"], self._now()
        if chosen["play"] == "off" or is_quiet(chosen["quiet"], self._minute()):
            return
        if now - self._failed < self.RETRY_MS:
            return
        least, repeat = LEVELS.index(chosen["play"]), chosen["repeat"] * 60_000
        due = [
            (sensor, a["alert"])
            for sensor, a in self._store.active_alerts().items()
            # A unit that does not answer cannot play anything either.
            if sensor != APPLIANCE and a["level"] >= least and not a["seen_ms"]
            and (not a["sounded_ms"] or (repeat and now - a["sounded_ms"] >= repeat))
        ]  # fmt: skip
        if not due:
            return
        try:
            self._play(chosen["sound"])
        except Exception as exc:
            self._failed = now
            log.warning("could not play the alert sound: %s", exc)
            return
        self._store.mark_sounded(due, now)

    def run(self, stop: threading.Event) -> None:
        while not stop.wait(5):
            try:
                self.tick()
            except Exception:
                log.exception("checking for alert sounds failed")
