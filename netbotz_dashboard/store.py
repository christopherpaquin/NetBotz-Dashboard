"""SQLite history. One connection guarded by a lock, shared by all threads."""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from .client import Sensor

SAME_SAMPLE_MS = 750
SCHEMA = """
CREATE TABLE IF NOT EXISTS sensor (
  id TEXT PRIMARY KEY, label TEXT, kind TEXT, enclosure TEXT, unit TEXT,
  states TEXT, alerting INTEGER NOT NULL DEFAULT 0, seen_ms INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS sample (
  sensor TEXT NOT NULL, ms INTEGER NOT NULL, value REAL,
  PRIMARY KEY (sensor, ms)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS snapshot (
  sensor TEXT NOT NULL, event_ms INTEGER NOT NULL, taken_ms INTEGER,
  file TEXT, error TEXT, PRIMARY KEY (sensor, event_ms)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS sound_test (ms INTEGER PRIMARY KEY, label TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS alert_level (sensor TEXT PRIMARY KEY, level INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS alert (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ms INTEGER NOT NULL, sensor TEXT NOT NULL,
  label TEXT NOT NULL, level INTEGER NOT NULL, text TEXT NOT NULL,
  sent INTEGER NOT NULL, error TEXT);
CREATE TABLE IF NOT EXISTS cleared (id TEXT PRIMARY KEY, ms INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS config_change (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ms INTEGER NOT NULL, section TEXT NOT NULL,
  before TEXT NOT NULL, wanted TEXT NOT NULL, after TEXT, outcome TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


class Store:
    def __init__(self, path: Path) -> None:
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(SCHEMA)
        self._add_columns()

    def _add_columns(self) -> None:
        """Bring a database from an older version up to date."""
        with self._db:
            have = {r["name"] for r in self._db.execute("PRAGMA table_info(alert_level)")}
            for column in ("alert", "seen_ms", "sounded_ms"):
                if column not in have:
                    self._db.execute(f"ALTER TABLE alert_level ADD COLUMN {column} INTEGER")
            have = {r["name"] for r in self._db.execute("PRAGMA table_info(alert)")}
            if "cleared_ms" not in have:
                self._db.execute("ALTER TABLE alert ADD COLUMN cleared_ms INTEGER")
            self._db.execute(
                "UPDATE alert_level SET alert=COALESCE((SELECT MAX(id) FROM alert a WHERE a.sensor="
                "alert_level.sensor AND a.level>0), 0) WHERE alert IS NULL"  # 0: log entry expired
            )

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def get(self, key: str) -> str | None:
        with self._lock:
            row = self._db.execute("SELECT value FROM state WHERE key=?", (key,)).fetchone()
        return str(row[0]) if row else None

    def put(self, key: str, value: str) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO state VALUES (?,?)", (key, value))

    def last_poll(self) -> int | None:
        with self._lock:
            row = self._db.execute("SELECT value FROM state WHERE key='last_poll'").fetchone()
        return int(row[0]) if row else None

    def record(
        self,
        sensors: list[Sensor],
        alerting: set[str],
        offset_ms: int,
        now_ms: int,
        *,
        polled: bool = True,
    ) -> list[tuple[str, int]]:
        """Store new samples and the poll time atomically.

        Times are converted to real time first (device time - clock offset).
        The appliance shifts its stored history when its clock is corrected, so
        real time stays put while device time does not. It records a sample only
        when a value changes, so the same value at nearly the same time is a
        re-read, not a new sample.

        `polled` is false for data that does not come from the sensor history,
        so that it does not affect where the next poll resumes.

        Returns the motion starts that are new, as (sensor id, real ms).
        """
        started: list[tuple[str, int]] = []
        with self._lock, self._db:
            for s in sensors:
                self._db.execute(
                    "INSERT INTO sensor VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
                    "label=excluded.label, kind=excluded.kind, enclosure=excluded.enclosure, "
                    "unit=excluded.unit, states=excluded.states, alerting=excluded.alerting, "
                    "seen_ms=excluded.seen_ms",
                    (s.id, s.label, s.kind, s.enclosure, s.unit, json.dumps(s.states),
                     int(s.id in alerting), now_ms),
                )  # fmt: skip
                row = self._db.execute(
                    "SELECT ms, value FROM sample WHERE sensor=? ORDER BY ms DESC LIMIT 1", (s.id,)
                ).fetchone()
                last: tuple[int, float | None] | None = (row[0], row[1]) if row else None
                for device_ms, value in s.samples:
                    ms = device_ms - offset_ms
                    if last and ms <= last[0]:
                        continue
                    if last and value == last[1] and ms - last[0] <= SAME_SAMPLE_MS:
                        continue
                    self._db.execute("INSERT INTO sample VALUES (?,?,?)", (s.id, ms, value))
                    if s.is_motion and value == 1 and not (last and last[1] == 1):
                        started.append((s.id, ms))
                    last = (ms, value)
            if polled:
                self._db.execute(
                    "INSERT OR REPLACE INTO state VALUES ('last_poll', ?)", (str(now_ms),)
                )
        return started

    def sensors(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT s.*, (SELECT value FROM sample WHERE sensor=s.id ORDER BY ms DESC LIMIT 1)"
                " AS value, (SELECT MAX(ms) FROM sample WHERE sensor=s.id) AS changed_ms"
                " FROM sensor s ORDER BY label, id"
            ).fetchall()
        return [{**dict(r), "states": json.loads(r["states"])} for r in rows]

    def history(
        self, sensor: str, start_ms: int, end_ms: int, points: int = 800
    ) -> list[list[float | None]]:
        """For numeric sensors: at most about `points` rows, averaged per bucket, plus the value in
        force at the start so a flat line is not drawn as missing data."""
        bucket = max(1, (end_ms - start_ms) // points)
        with self._lock:
            before = self._db.execute(
                "SELECT value FROM sample WHERE sensor=? AND ms<? ORDER BY ms DESC LIMIT 1",
                (sensor, start_ms),
            ).fetchone()
            rows = self._db.execute(
                "SELECT MIN(ms), AVG(value) FROM sample WHERE sensor=? AND ms BETWEEN ? AND ?"
                " GROUP BY (ms-?)/? , value IS NULL ORDER BY MIN(ms)",
                (sensor, start_ms, end_ms, start_ms, bucket),
            ).fetchall()
        result: list[list[float | None]] = [[r[0], r[1]] for r in rows]
        return ([[start_ms, before[0]]] if before else []) + result

    def raw(self, sensor: str, start_ms: int, end_ms: int) -> list[tuple[int, float | None]]:
        """Every stored change in the range, starting with the value in force."""
        with self._lock:
            before = self._db.execute(
                "SELECT value FROM sample WHERE sensor=? AND ms<? ORDER BY ms DESC LIMIT 1",
                (sensor, start_ms),
            ).fetchone()
            rows = self._db.execute(
                "SELECT ms, value FROM sample WHERE sensor=? AND ms BETWEEN ? AND ? ORDER BY ms",
                (sensor, start_ms, end_ms),
            ).fetchall()
        return ([(start_ms, before[0])] if before else []) + [(r[0], r[1]) for r in rows]

    def batches(
        self, sensor: str, start_ms: int, end_ms: int, size: int = 5000
    ) -> Iterator[list[tuple[int, float | None]]]:
        """The same as raw(), in parts. New readings can be saved between two parts,
        so a slow download holds up nothing."""
        with self._lock:
            before = self._db.execute(
                "SELECT value FROM sample WHERE sensor=? AND ms<? ORDER BY ms DESC LIMIT 1",
                (sensor, start_ms),
            ).fetchone()
        if before:
            yield [(start_ms, before[0])]
        last = start_ms - 1
        while True:
            with self._lock:
                rows = self._db.execute(
                    "SELECT ms, value FROM sample WHERE sensor=? AND ms>? AND ms<=?"
                    " ORDER BY ms LIMIT ?",
                    (sensor, last, end_ms, size),
                ).fetchall()
            if not rows:
                return
            last = rows[-1][0]
            yield [(r[0], r[1]) for r in rows]

    def changes(
        self, sensor: str, start_ms: int, end_ms: int, limit: int = 2000
    ) -> tuple[list[tuple[int, float | None]], bool]:
        """For door, leak, and other state sensors: the latest real changes,
        never averaged, and whether older ones in the range were left out."""
        rows = self.raw(sensor, start_ms, end_ms)
        return rows[-limit:], len(rows) > limit

    def has_states(self, sensor: str) -> bool:
        with self._lock:
            row = self._db.execute("SELECT states FROM sensor WHERE id=?", (sensor,)).fetchone()
        return bool(row and json.loads(row[0]))

    def stats(self, sensor: str, start_ms: int, end_ms: int) -> dict[str, float] | None:
        """Lowest, highest, and time-weighted average (a value holds until the
        next change, so a plain average of changes would be misleading)."""
        rows = self.raw(sensor, start_ms, end_ms)
        values = [v for _, v in rows if v is not None]
        if not values:
            return None
        total = weight = 0.0
        for (ms, value), (following, _) in zip(rows, [*rows[1:], (end_ms, None)]):
            if value is not None:
                total += value * (following - ms)
                weight += following - ms
        return {"min": min(values), "max": max(values),
                "avg": total / weight if weight else values[-1]}  # fmt: skip

    def motion(self, start_ms: int, end_ms: int, limit: int = 5000) -> list[dict[str, Any]]:
        """Newest first. `end_ms` is null while motion is still going on."""
        with self._lock:
            rows = self._db.execute(
                "SELECT m.sensor, m.ms AS start_ms,"
                " (SELECT MIN(e.ms) FROM sample e WHERE e.sensor=m.sensor AND e.ms>m.ms"
                "   AND e.value IS NOT 1) AS end_ms,"
                " p.file, p.taken_ms, p.error FROM sample m"
                " JOIN sensor s ON s.id=m.sensor AND s.kind='nbCamMotSnr'"
                " LEFT JOIN snapshot p ON p.sensor=m.sensor AND p.event_ms=m.ms"
                " WHERE m.value=1 AND m.ms BETWEEN ? AND ? ORDER BY m.ms DESC LIMIT ?",
                (start_ms, end_ms, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    def alert_levels(self) -> dict[str, int]:
        """Sensors that are not OK now."""
        with self._lock:
            return dict(self._db.execute("SELECT sensor, level FROM alert_level").fetchall())

    def active_alerts(self) -> dict[str, dict[str, Any]]:
        """By sensor: its level, the number of the alert, and when it was seen
        and last heard."""
        with self._lock:
            rows = self._db.execute("SELECT * FROM alert_level").fetchall()
        return {r["sensor"]: {k: r[k] for k in r.keys() if k != "sensor"} for r in rows}

    def mark_seen(self, sensor: str, number: int, now_ms: int) -> bool:
        """False if that alert is over, or a worse one has taken its place."""
        with self._lock, self._db:
            cursor = self._db.execute(
                "UPDATE alert_level SET seen_ms=COALESCE(seen_ms, ?) WHERE sensor=? AND alert=?",
                (now_ms, sensor, number),
            )
        return cursor.rowcount == 1

    def mark_sounded(self, alerts: list[tuple[str, int]], now_ms: int) -> None:
        with self._lock, self._db:
            self._db.executemany(
                "UPDATE alert_level SET sounded_ms=? WHERE sensor=? AND alert=?",
                [(now_ms, sensor, number) for sensor, number in alerts],
            )

    def record_alerts(
        self,
        now_ms: int,
        changes: list[tuple[str, str, int, str, int, str | None]],
        gone: list[str],
    ) -> None:
        """Save new levels and queue their messages together. `gone` sensors
        have no limits any more, so they are cleared without a message."""
        with self._lock, self._db:
            for sensor, label, level, text, sent, error in changes:
                number = self._db.execute(
                    "INSERT INTO alert (ms, sensor, label, level, text, sent, error)"
                    " VALUES (?,?,?,?,?,?,?)",
                    (now_ms, sensor, label, level, text, sent, error),
                ).lastrowid
                before = self._db.execute(
                    "SELECT level FROM alert_level WHERE sensor=?", (sensor,)
                ).fetchone()
                if not level:
                    self._db.execute("DELETE FROM alert_level WHERE sensor=?", (sensor,))
                elif before and level < before[0]:  # better, so still the same problem
                    self._db.execute(
                        "UPDATE alert_level SET level=? WHERE sensor=?", (level, sensor)
                    )
                else:  # new or worse: nobody has seen or heard this yet
                    self._db.execute(
                        "INSERT OR REPLACE INTO alert_level (sensor, level, alert) VALUES (?,?,?)",
                        (sensor, level, number),
                    )
            self._db.executemany("DELETE FROM alert_level WHERE sensor=?", [(g,) for g in gone])

    def waiting_alerts(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM alert WHERE sent=0 ORDER BY id LIMIT 50")
            return [dict(r) for r in rows.fetchall()]

    def close_alert(self, number: int, sent: int, error: str | None) -> None:
        with self._lock, self._db:
            self._db.execute("UPDATE alert SET sent=?, error=? WHERE id=?", (sent, error, number))

    def recent_alerts(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT id, ms, sensor, label, level, text, sent, error FROM alert"
                " WHERE cleared_ms IS NULL ORDER BY id DESC LIMIT ?",
                (limit,),
            )
            return [dict(r) for r in rows.fetchall()]

    def clear_alerts(self, numbers: list[int], now: int) -> None:
        """Take entries off the list. They stay in the database, and a message that is
        still to be sent is sent all the same."""
        with self._lock, self._db:
            self._db.executemany(
                "UPDATE alert SET cleared_ms=? WHERE id=? AND cleared_ms IS NULL",
                [(now, n) for n in numbers],
            )

    def cleared(self) -> set[str]:
        """Alerts of the appliance that someone took off the list."""
        with self._lock:
            return {r["id"] for r in self._db.execute("SELECT id FROM cleared")}

    def set_cleared(self, ids: list[str], now: int | None) -> None:
        """None puts them back."""
        with self._lock, self._db:
            if now is None:
                self._db.executemany("DELETE FROM cleared WHERE id=?", [(i,) for i in ids])
                return
            self._db.executemany(
                "INSERT OR IGNORE INTO cleared VALUES (?,?)", [(i, now) for i in ids]
            )
            # The appliance itself forgets its alerts after about a day
            self._db.execute("DELETE FROM cleared WHERE ms<?", (now - 30 * 86_400_000,))

    def begin_config_change(self, ms: int, section: str, before: str, wanted: str) -> int:
        with self._lock, self._db:
            cursor = self._db.execute(
                "INSERT INTO config_change (ms, section, before, wanted, outcome)"
                " VALUES (?,?,?,?,'unknown')",
                (ms, section, before, wanted),
            )
        return int(cursor.lastrowid or 0)

    def end_config_change(self, number: int, outcome: str, after: str | None) -> None:
        with self._lock, self._db:
            self._db.execute(
                "UPDATE config_change SET outcome=?, after=? WHERE id=?", (outcome, after, number)
            )

    def config_changes(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM config_change ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        decode = ("before", "wanted", "after")
        return [
            {k: json.loads(r[k]) if k in decode and r[k] else r[k] for k in r.keys()} for r in rows
        ]

    def add_sound_test(self, ms: int, label: str) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO sound_test VALUES (?,?)", (ms, label))

    def sound_tests(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT ms, label FROM sound_test ORDER BY ms DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]

    def add_snapshot(
        self, sensor: str, event_ms: int, taken_ms: int, file: str | None, error: str | None
    ) -> None:
        with self._lock, self._db:
            self._db.execute(
                "INSERT OR REPLACE INTO snapshot VALUES (?,?,?,?,?)",
                (sensor, event_ms, taken_ms, file, error),
            )

    def prune(self, samples_before: int, snapshots_before: int, keep: int) -> list[str]:
        """Delete expired rows; returns snapshot files that may now be removed.

        Each sensor's last sample before the cutoff is kept, because it is the
        value in force when the retained period starts.
        """
        with self._lock, self._db:
            self._db.execute(
                "DELETE FROM sample WHERE ms<? AND ms<"
                "(SELECT MAX(n.ms) FROM sample n WHERE n.sensor=sample.sensor AND n.ms<?)",
                (samples_before, samples_before),
            )
            self._db.execute("DELETE FROM alert WHERE ms<?", (samples_before,))
            self._db.execute("DELETE FROM config_change WHERE ms<?", (samples_before,))
            rows = self._db.execute(
                "SELECT sensor, event_ms, file FROM snapshot WHERE event_ms<? OR event_ms NOT IN"
                " (SELECT event_ms FROM snapshot ORDER BY event_ms DESC LIMIT ?)",
                (snapshots_before, keep),
            ).fetchall()
            self._db.executemany(
                "DELETE FROM snapshot WHERE sensor=? AND event_ms=?", [(r[0], r[1]) for r in rows]
            )
        return [r["file"] for r in rows if r["file"]]
