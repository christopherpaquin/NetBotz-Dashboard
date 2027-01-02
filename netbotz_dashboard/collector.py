"""Background polling of the appliance."""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .alerts import Alerter
from .client import ApplianceError, AuthError, Camera, Client, Reading, Sound
from .snmp import NetworkMonitor
from .store import Store

log = logging.getLogger(__name__)
DAY_MS = 86_400_000
OVERLAP_MS = 60_000
CLOCK_STEP_MS = 2_000
SNAPSHOT_MAX_AGE_MS = 30_000
SNAPSHOT_RES = "640x480"
NETWORK_SECONDS = 3
SETTLE_MS = 30_000
SOUND_COOLDOWN_MS = 10_000


class Collector:
    def __init__(
        self,
        client: Client,
        store: Store,
        snapshot_dir: Path,
        *,
        poll_seconds: int = 5,
        sample_days: int = 365,
        snapshot_days: int = 30,
        snapshot_max: int = 1000,
        network: NetworkMonitor | None = None,
        alerter: Alerter | None = None,
        now_ms: Callable[[], int] = lambda: time.time_ns() // 1_000_000,
    ) -> None:
        self._client, self._store, self._dir = client, store, snapshot_dir
        self._poll_seconds = poll_seconds
        self._retention = (sample_days, snapshot_days, snapshot_max)
        self._now = now_ms
        self._stop = threading.Event()
        self._offset: int | None = None
        self._pruned = 0
        self.network, self._alerter = network, alerter
        self.cameras: list[Camera] = []
        self.pods: dict[str, tuple[str, int | None]] = {}
        self.product: dict[str, str] = {}
        self.sounds: list[Sound] = []
        self._details_read = 0
        # Set by the page's app; tries SNMP settings that could not be checked yet.
        self.settle_network: Callable[[], None] | None = None
        self._settled = 0
        self._sound_lock = threading.Lock()
        self._sound_played = 0
        self.error: str | None = "starting"
        self.last_ok: int | None = None

    def status(self) -> dict[str, Any]:
        fresh = self.last_ok is not None and (
            self._now() - self.last_ok < max(30_000, self._poll_seconds * 4000)
        )
        return {
            "ok": self.error is None and fresh,
            "error": self.error,
            "last_ok": self.last_ok,
            "clock_offset_ms": self._offset,
        }

    def _read(self, since: int) -> tuple[Reading, int, int]:
        """Read history since a real time; returns (reading, offset, real now)."""
        guess = self._offset or 0
        before = self._now()
        # The appliance accepts an end in the future, which covers clock drift.
        reading = self._client.read(since + guess, before + guess + DAY_MS)
        after = self._now()
        # The appliance notes its time when it answers, which can be seconds after we asked.
        return reading, reading.device_now - after, after

    def poll_once(self) -> None:
        now = self._now()
        last = self._store.last_poll()
        since = now - DAY_MS if last is None else max(now - DAY_MS, last - OVERLAP_MS)
        reading, offset, now = self._read(since)
        if self._offset is None or abs(offset - self._offset) > CLOCK_STEP_MS:
            # The range was asked for with the wrong clock, so ask once more.
            log.info("appliance clock offset is %.1f s", offset / 1000)
            self._offset = offset
            reading, offset, now = self._read(since)
        self._offset = offset
        if not self.cameras:
            # Before recording: a motion start is reported as new only once.
            self.cameras = self._client.cameras()
        self.pods = reading.pods
        started = self._store.record(reading.sensors, reading.alerting, offset, now)
        enclosure = {s.id: s.enclosure for s in reading.sensors}
        for sensor, event_ms in started:
            if self._now() - event_ms <= SNAPSHOT_MAX_AGE_MS:
                self._snapshot(sensor, enclosure.get(sensor, ""), event_ms)
        if now - self._pruned > 3_600_000:
            self._prune(now)
        if now - self._details_read > 300_000:
            self._read_details(now)

    def _read_details(self, now: int) -> None:
        """Model and sounds are optional, so failing to read them must not stop
        anything else. Tried again with the next refresh."""
        self._details_read = now
        try:
            self.cameras = self._client.cameras() or self.cameras
            self.product = self._client.product()
            self.sounds = self._client.sounds()
        except ApplianceError as exc:
            log.warning("could not read model and sounds: %s", exc)

    def play(self, sound: str) -> None:
        """Play a test sound, at most one every few seconds for all users."""
        if not self._sound_lock.acquire(blocking=False):
            raise ValueError("a test is already starting")
        try:
            label = next((s.label for s in self.sounds if s.id == sound), None)
            if label is None:
                raise ValueError("no such sound")
            if self._now() - self._sound_played < SOUND_COOLDOWN_MS:
                raise ValueError("wait a few seconds between tests")
            self._client.play(sound)
            self._sound_played = self._now()
            self._store.add_sound_test(self._sound_played, label)
        finally:
            self._sound_lock.release()

    def sound_alert(self, sound: str) -> None:
        """Play an alert sound, or the first one if none was chosen."""
        with self._sound_lock:
            sound = sound or next((s.id for s in self.sounds), "")
            if not sound:
                raise ValueError("the unit has no audio alert set up")
            self._client.play(sound)
            self._sound_played = self._now()

    def run_network(self) -> None:
        """Runs in its own thread, so slow SNMP never delays the sensors."""
        while not self._stop.is_set():
            try:
                self._settle_network(self._now())
                now, network = self._now(), self.network
                if network and (sensors := network.poll(now)):
                    self._store.record(sensors, set(), 0, now, polled=False)
            except Exception:
                log.exception("network poll failed")
            self._stop.wait(NETWORK_SECONDS)

    def connected(self, camera: Camera) -> bool:
        """False only if the appliance says so: without a camera it still sends
        a picture, a test pattern."""
        return self.pods.get(camera.enclosure, ("", None))[1] not in (0, 1)

    def _snapshot(self, sensor: str, enclosure: str, event_ms: int) -> None:
        """Best effort: the picture is from when motion was noticed, which can
        be a few seconds after it started."""
        camera = next((c for c in self.cameras if c.enclosure == enclosure), None)
        if camera is None:
            return
        taken = self._now()
        if not self.connected(camera):
            return self._store.add_snapshot(sensor, event_ms, taken, None, "camera disconnected")
        name = f"{event_ms}-{camera.id}.jpg"
        try:
            res = SNAPSHOT_RES if SNAPSHOT_RES in camera.resolutions else camera.resolutions[0]
            image = self._client.frame(camera.id, res, max_age=0)
            temporary = self._dir / f".{name}.tmp"
            temporary.write_bytes(image)
            os.replace(temporary, self._dir / name)
        except (ApplianceError, OSError) as exc:
            log.warning("motion snapshot failed: %s", exc)
            self._store.add_snapshot(sensor, event_ms, taken, None, str(exc))
            return
        self._store.add_snapshot(sensor, event_ms, taken, name, None)

    def _prune(self, now: int) -> None:
        samples, snapshots, keep = self._retention
        for name in self._store.prune(now - samples * DAY_MS, now - snapshots * DAY_MS, keep):
            (self._dir / name).unlink(missing_ok=True)
        self._pruned = now

    def _fresh(self, sensor: dict[str, Any]) -> bool:
        if sensor["id"].startswith("snmp."):
            return bool(self.network and self.network.status["ok"])
        return self.error is None and self._now() - sensor["seen_ms"] < 60_000

    def _settle_network(self, now: int) -> None:
        silent = self.network is None or not self.network.status["ok"]
        if silent and self.settle_network and now - self._settled >= SETTLE_MS:
            self._settled = now
            self.settle_network()

    def use_network(self, network: NetworkMonitor) -> None:
        """Read the traffic with other SNMP settings from now on."""
        self.network = network

    def expect_restart(self) -> None:
        if self._alerter:
            self._alerter.expect_restart(self._now())

    def check_alerts(self) -> None:
        if self._alerter:
            try:
                current = self.error is None and self.last_ok is not None
                current = current and self._now() - (self.last_ok or 0) < 60_000
                self._alerter.tick(self._now(), self._fresh, self.pods if current else None)
            except Exception:
                log.exception("checking warning levels failed")

    def run(self) -> None:
        delay = float(self._poll_seconds)
        while not self._stop.is_set():
            try:
                self.poll_once()
                self.error, self.last_ok = None, self._now()
                delay = float(self._poll_seconds)
            except AuthError as exc:
                self.error, delay = str(exc), 60.0
                log.error("%s", exc)
            except ApplianceError as exc:
                self.error, delay = str(exc), min(60.0, max(5.0, delay * 2))
                log.warning("%s (retry in %.0f s)", exc, delay)
            except Exception:
                self.error, delay = "internal error; see the service log", 60.0
                log.exception("poll failed")
            self.check_alerts()
            self._stop.wait(delay)

    @property
    def stopping(self) -> threading.Event:
        return self._stop

    def stop(self) -> None:
        self._stop.set()
