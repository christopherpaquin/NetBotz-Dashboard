"""The live view: one stream from the appliance for all viewers."""

import threading
import time

import pytest
from alerting_unit import AlertingUnit
from test_units import two  # noqa: F401 (a fixture)

from netbotz_dashboard import client as client_module
from netbotz_dashboard.client import ApplianceError, AuthError, Client
from netbotz_dashboard.live import MAX_SECONDS, MAX_VIEWERS, Live


def jpeg(n):
    return b"\xff\xd8\xff\xe0" + bytes([n]) * 50 + b"\xff\xd9"


class Camera:
    """Hands out a picture whenever the test says so."""

    def __init__(self):
        self.opened, self.closed = 0, 0
        self.next = threading.Semaphore(0)
        self.error = None

    def __call__(self, camera, resolution):
        self.opened += 1
        return self

    def __iter__(self):
        n = 0
        while True:
            assert self.next.acquire(timeout=5)
            if self.error:
                raise self.error
            n += 1
            yield jpeg(n)

    def cancel(self):
        self.closed += 1
        self.error = OSError("cut off")
        self.next.release()


def until(check):
    for _ in range(200):
        if check():
            return True
        time.sleep(0.02)
    return False


def test_viewers_share_one_stream_and_it_ends_with_the_last():
    camera = Camera()
    live = Live(camera)
    one, other = live.watch("c", "640x480"), live.watch("c", "640x480")
    camera.next.release()
    assert next(one) == next(other) == jpeg(1)
    assert camera.opened == 1
    one.close()
    camera.next.release()
    assert next(other) == jpeg(2)
    other.close()
    other.close()  # twice does no harm
    assert camera.closed == 1 and not live._feeds


def test_a_slow_viewer_gets_the_newest_picture():
    camera = Camera()
    live = Live(camera)
    slow = live.watch("c", "640x480")
    camera.next.release()
    assert next(slow) == jpeg(1)
    for _ in range(5):
        camera.next.release()
    feed = live._feeds["c", "640x480"]
    assert until(lambda: feed.number == 6)
    assert next(slow) == jpeg(6)
    slow.close()


def test_limits():
    live = Live(lambda camera, resolution: Camera())
    watching = [live.watch("c", "640x480") for _ in range(MAX_VIEWERS - 1)]
    watching.append(live.watch("c", "320x240"))
    with pytest.raises(ApplianceError, match="too many"):
        live.watch("c", "640x480")
    for viewer in watching[:3]:
        viewer.close()
    with pytest.raises(ApplianceError, match="two other sizes"):
        live.watch("c", "1280x1024")
    for viewer in watching[3:]:
        viewer.close()
    assert not live._feeds  # also though nobody ever saw a picture


def test_viewers_of_an_ended_stream_count_until_they_leave():
    camera = Camera()
    live = Live(camera)
    watching = [live.watch("c", "640x480") for _ in range(MAX_VIEWERS)]
    camera.error = ApplianceError("unplugged")
    camera.next.release()
    assert until(lambda: not live._feeds)
    with pytest.raises(ApplianceError, match="too many"):
        live.watch("c", "640x480")
    watching[0].close()
    live.watch("c", "640x480").close()


def test_it_pauses_after_a_while():
    camera, clock = Camera(), [0.0]
    viewer = Live(camera, clock=lambda: clock[0]).watch("c", "640x480")
    camera.next.release()
    next(viewer)
    clock[0] = MAX_SECONDS + 1
    assert next(viewer, None) is None and viewer.paused
    viewer.close()
    assert camera.closed == 1


def test_a_problem_reaches_the_viewer():
    camera = Camera()
    viewer = Live(camera).watch("c", "640x480")
    camera.error = ApplianceError("unplugged")
    camera.next.release()
    with pytest.raises(ApplianceError, match="unplugged"):
        next(viewer)


@pytest.fixture
def unit():
    fake = AlertingUnit()
    fake.client = Client("127.0.0.1", fake.port, "u", "p", tls=False, timeout=5)
    yield fake
    fake.close()


def test_the_pictures_are_cut_out_of_the_stream(unit):
    tricky = b"\xff\xd8\xff\xe0 \r\n\r\n-- \xff\xd8 inside \xff\xd9"
    unit.film = lambda: iter([jpeg(1), tricky, jpeg(3) * 3000])
    assert list(unit.client.stream("cam", "640x480")) == [jpeg(1), tricky, jpeg(3) * 3000]


def test_leaving_cuts_a_silent_stream_at_once(unit):
    quiet = threading.Event()

    def film():
        yield jpeg(1)
        yield jpeg(2)
        quiet.wait(20)

    unit.film = film
    viewer = Live(unit.client.stream).watch("cam", "640x480")
    next(viewer)
    thread = next(t for t in threading.enumerate() if t.name == "live-view")
    viewer.close()
    thread.join(2)
    assert not thread.is_alive()
    quiet.set()


def test_a_camera_that_stops_is_no_pause(unit):
    unit.film = lambda: iter([jpeg(1)])
    viewer = Live(unit.client.stream).watch("cam", "640x480")
    assert next(viewer) == jpeg(1)
    with pytest.raises(ApplianceError, match="stopped"):
        next(viewer)
    assert not viewer.paused


def test_bytes_without_a_picture_do_not_count(unit, monkeypatch):
    monkeypatch.setattr(client_module, "STREAM_PATIENCE", 0.2)

    def film():
        for _ in range(100):
            time.sleep(0.05)
            yield b"nothing"

    unit.film = film
    with pytest.raises(ApplianceError, match="no pictures"):
        list(unit.client.stream("cam", "640x480"))


def test_what_is_no_stream(unit, monkeypatch):
    for bad in (("a/b", "640x480"), ("cam", "big"), ("cam", "640x480/../x")):
        with pytest.raises(ValueError):
            unit.client.stream(*bad)
    unit.client._blocked_until = float("inf")
    with pytest.raises(AuthError):
        list(unit.client.stream("cam", "640x480"))
    gone = Client("127.0.0.1", 1, "u", "p", tls=False, timeout=1)
    with pytest.raises(ApplianceError):
        list(gone.stream("cam", "640x480"))
    assert unit.streams == 0


def test_over_https(two):  # noqa: F811
    call, _, units, _ = two
    fake = AlertingUnit()
    fake.film = lambda: iter([jpeg(1), jpeg(2)])
    app = units[1].app
    client = Client("127.0.0.1", fake.port, "u", "p", tls=False, timeout=5)
    app.live = Live(client.stream)
    camera = app.collector.cameras[0]
    path = f"/live/{camera.id}.jpg?res={camera.resolutions[0]}"
    assert call(f"/d/attic{path}", login=None)[0] == 401
    code, data = call(f"/d/attic{path}")
    assert code == 200
    pictures = []
    while data:  # a length, and then the picture
        size = int.from_bytes(data[:4], "big")
        pictures.append(data[4 : 4 + size])
        data = data[4 + size :]
    assert pictures and pictures[-1] == jpeg(2)
    assert call(f"/live/{camera.id}@attic.jpg?res={camera.resolutions[0]}")[0] == 200
    assert call(f"/d/attic/live/{camera.id}.jpg?res=5x5")[0] == 400
    assert call("/d/attic/live/nbNone.jpg")[0] == 404
    fake.film = lambda: iter(())
    assert call(f"/d/attic{path}")[0] == 502
    fake.close()
