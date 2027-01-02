import pytest
from conftest import JPEG, NOW

from netbotz_dashboard.client import ApplianceError, Camera, Reading, Sensor, Sound
from netbotz_dashboard.collector import DAY_MS, Collector
from netbotz_dashboard.store import Store

MOTION = "nbOwlEnc_0_CMOT"


class FakeClient:
    """Keeps history in real time and reports it on a clock that may be wrong,
    like the appliance, which shifts stored history when its clock is set."""

    def __init__(self, world):
        self.world, self.offset, self.events = world, 0, [(NOW - 7_200_000, 0.0)]
        self.reads, self.frames, self.fail_frame = [], 0, False

    def read(self, start, end):
        self.reads.append((start, end))
        shifted = [(t + self.offset, v) for t, v in self.events]
        before = [s for s in shifted if s[0] < start][-1:]
        inside = [s for s in shifted if start <= s[0] <= end]
        sensor = Sensor(MOTION, "Motion", "nbCamMotSnr", "nbOwlEnc_0", "", ["No", "Yes"],
                        before + inside)  # fmt: skip
        return Reading(self.world["now"] + self.offset, [sensor], set())

    def cameras(self):
        return [Camera("cam", "Cam", "nbOwlEnc_0", ["640x480"])]

    def sounds(self):
        return [Sound("beep", "Beep")]

    def product(self):
        return {"model": "M"}

    def play(self, sound):
        self.played = [*getattr(self, "played", []), sound]

    def frame(self, camera, resolution, max_age=1.0):
        self.frames += 1
        if self.fail_frame:
            raise ApplianceError("down")
        return JPEG


@pytest.fixture
def rig(tmp_path):
    world = {"now": NOW}
    fake = FakeClient(world)
    store = Store(tmp_path / "h.db")

    def make():
        return Collector(fake, store, tmp_path, now_ms=lambda: world["now"])

    return world, fake, store, make, tmp_path


def motions(store):
    return store.motion(0, NOW * 2)


def test_backfills_a_day_then_reads_a_short_range(rig):
    world, fake, store, make, _ = rig
    c = make()
    c.poll_once()
    assert fake.reads[0][0] == NOW - DAY_MS
    world["now"] += 5000
    c.poll_once()
    assert fake.reads[-1][0] == NOW - 60_000


def test_motion_shorter_than_a_poll_is_recorded_once_with_picture(rig):
    world, fake, store, make, folder = rig
    c = make()
    c.poll_once()
    fake.events += [(NOW + 1000, 1.0), (NOW + 2000, 0.0)]
    for _ in range(4):
        world["now"] += 5000
        c.poll_once()
    (event,) = motions(store)
    assert (event["start_ms"], event["end_ms"]) == (NOW + 1000, NOW + 2000)
    assert (folder / event["file"]).read_bytes() == JPEG and fake.frames == 1


def test_old_motion_gets_no_picture(rig):
    world, fake, store, make, _ = rig
    fake.events.append((NOW - 60_000, 1.0))
    make().poll_once()
    assert motions(store)[0]["file"] is None and fake.frames == 0


def test_failed_picture_is_recorded_and_does_not_stop_polling(rig):
    world, fake, store, make, _ = rig
    fake.events.append((NOW - 1000, 1.0))
    fake.fail_frame = True
    make().poll_once()
    assert motions(store)[0]["error"] == "down"


@pytest.mark.parametrize("steps", [[1_937_500, -1_937_500, 0], [0, 300, -400], [-50_000, 0]])
def test_clock_corrections_do_not_move_or_duplicate_events(rig, steps):
    world, fake, store, make, _ = rig
    fake.events += [(NOW - 500_000, 1.0), (NOW - 494_000, 0.0)]
    c = make()
    for step in steps:
        fake.offset = step
        c.poll_once()
        world["now"] += 5000
    fake.events += [(world["now"] - 3000, 1.0), (world["now"] - 1000, 0.0)]
    expected = [world["now"] - 3000, NOW - 500_000]
    c.poll_once()
    assert [e["start_ms"] for e in motions(store)] == pytest.approx(expected, abs=500)


def test_restart_fills_the_gap_without_duplicates(rig):
    world, fake, store, make, _ = rig
    make().poll_once()
    fake.events += [(NOW + 600_000, 1.0), (NOW + 606_000, 0.0)]
    world["now"] += 3_600_000
    make().poll_once()
    make().poll_once()
    assert [e["start_ms"] for e in motions(store)] == [NOW + 600_000]


def test_failed_write_leaves_the_poll_time_alone(rig):
    world, fake, store, make, _ = rig
    make().poll_once()
    before = store.last_poll()
    bad = Sensor("x", "x", "k", "e", "", [], [(1, 1.0), (2, object())])
    with pytest.raises(Exception):  # noqa: B017
        store.record([bad], set(), 0, NOW + 9)
    assert store.last_poll() == before and not store.history("x", 0, NOW)


def test_retention(rig):
    world, fake, store, make, folder = rig
    fake.events.append((NOW - 1000, 1.0))
    c = make()
    c.poll_once()
    name = motions(store)[0]["file"]
    world["now"] += 40 * DAY_MS
    c.poll_once()
    assert not (folder / name).exists()
    world["now"] += 400 * DAY_MS
    c.poll_once()
    assert store.sensors()[0]["value"] == 1.0  # newest value always survives


def test_history_is_bounded_and_starts_with_the_value_in_force(tmp_path):
    store = Store(tmp_path / "h.db")
    samples = [(i * 5000, float(i % 7) + i / 1e6) for i in range(20_000)]
    store.record([Sensor("t", "t", "k", "e", "", [], samples)], set(), 0, 1)
    points = store.history("t", 50_000_001, 100_000_000)
    assert len(points) <= 802 and points[0][0] == 50_000_001


def test_pruning_keeps_the_value_in_force_at_the_cutoff(tmp_path):
    store = Store(tmp_path / "h.db")
    samples = [(1000, 5.0), (2000, 10.0), (9000, 20.0)]
    store.record([Sensor("t", "t", "k", "e", "", [], samples)], set(), 0, 1)
    store.prune(5000, 0, 1)
    assert store.raw("t", 5000, 13_000) == [(5000, 10.0), (9000, 20.0)]
    assert store.stats("t", 5000, 13_000)["avg"] == 15


def test_state_changes_are_never_averaged(tmp_path):
    store = Store(tmp_path / "h.db")
    samples = [(i, float(i % 2 * 2)) for i in range(1, 3001)]
    store.record([Sensor("d", "d", "k", "e", "", ["a", "b", "c"], samples)], set(), 0, 1)
    rows, truncated = store.changes("d", 1, 86_400_000)
    assert store.has_states("d") and truncated and len(rows) == 2000
    assert {v for _, v in rows} == {0.0, 2.0} and rows[-1][0] == 3000


def test_sounds_are_limited_to_known_ones_and_rate_limited(rig):
    world, fake, store, make, _ = rig
    c = make()
    c.poll_once()
    with pytest.raises(ValueError, match="no such sound"):
        c.play("mail")
    c.play("beep")
    with pytest.raises(ValueError, match="wait"):
        c.play("beep")
    world["now"] += 11_000
    c.play("beep")
    assert fake.played == ["beep", "beep"]
    assert [t["label"] for t in store.sound_tests()] == ["Beep", "Beep"]


def test_network_samples_do_not_move_the_sensor_poll_time(rig):
    world, fake, store, make, _ = rig
    make().poll_once()
    before = store.last_poll()
    store.record(
        [Sensor("n", "n", "k", "", "", [], [(NOW + 5, 1.0)])], set(), 0, NOW + 99, polled=False
    )
    assert store.last_poll() == before


def test_optional_details_failing_does_not_cost_a_picture(rig):
    world, fake, store, make, _ = rig

    def broken():
        raise ApplianceError("busy")

    fake.sounds = fake.product = broken
    fake.events.append((NOW - 1000, 1.0))
    make().poll_once()
    assert motions(store)[0]["file"] and store.last_poll() == NOW


def test_motion_is_kept_for_the_next_poll_if_the_camera_list_fails(rig):
    world, fake, store, make, _ = rig
    real = fake.cameras

    def broken():
        raise ApplianceError("busy")

    fake.cameras = broken
    fake.events.append((NOW - 1000, 1.0))
    c = make()
    with pytest.raises(ApplianceError):
        c.poll_once()
    fake.cameras = real
    world["now"] += 5000
    c.poll_once()
    assert motions(store)[0]["file"]


def test_no_picture_is_taken_while_the_camera_pod_is_disconnected(rig):
    world, fake, store, make, _ = rig
    fake.events.append((NOW - 1000, 1.0))
    read = fake.read

    def unplugged(start, end):
        reading = read(start, end)
        reading.pods = {"nbOwlEnc_0": ("Camera Pod", 0)}
        return reading

    fake.read = unplugged
    make().poll_once()
    assert motions(store)[0]["error"] == "camera disconnected" and fake.frames == 0


def test_a_slow_answer_does_not_look_like_a_wrong_clock(rig):
    world, fake, _, make, _ = rig
    fake.offset, quick = -10_000, fake.read

    def slow(start, end):
        world["now"] += 4_000  # the time passes before the appliance looks at its clock
        return quick(start, end)

    fake.read = slow
    collector = make()
    collector.poll_once()
    assert collector.status()["clock_offset_ms"] == -10_000
