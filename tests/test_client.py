import threading

import pytest
from conftest import ALERTING, CAMERA, NOW, document, motion, temperature

from netbotz_dashboard.client import (
    ApplianceError,
    AuthError,
    Client,
    parse_cameras,
    parse_reading,
)


def client(appliance, **kw):
    kw.setdefault("fingerprint", appliance.fingerprint)
    return Client("127.0.0.1", appliance.port, "u", "p", timeout=5, **kw)


def test_parse_reading_sorts_samples_and_keeps_nulls():
    reading = parse_reading(
        document(NOW, motion([(1, 0), (5, 1)]) + temperature([(2, 21.5), (9, None)]) + ALERTING)
    )
    mot, temp = reading.sensors
    assert mot.is_motion and mot.samples == [(1, 0.0), (5, 1.0)]
    assert mot.states == ["No Motion", "Motion Detected"] and mot.enclosure == "nbOwlEnc_0"
    assert temp.samples == [(2, 21.5), (9, None)] and temp.unit == "DegC"
    assert reading.alerting == {"nbTemp"} and reading.device_now == NOW


def test_empty_alert_set():
    body = (
        '<variable varid="nbSensorSet_Alerting" classpath="/nbSensorSet">'
        '<varid-list-val isnull="yes"/></variable>'
    )
    assert parse_reading(document(NOW, body)).alerting == set()


@pytest.mark.parametrize("bad", [b"", b"<html>", b"<html></html>", b"<variable-set/>"])
def test_bad_documents(bad):
    with pytest.raises(ApplianceError):
        parse_reading(bad)


def test_camera_label_falls_back_to_enclosure():
    (cam,) = parse_cameras(document(NOW, CAMERA))
    assert (cam.label, cam.resolutions) == ("Camera Pod", ["640x480", "160x120"])


def test_wrong_certificate_sends_nothing(appliance):
    with pytest.raises(ApplianceError, match="certificate changed"):
        client(appliance, fingerprint="0" * 64).read(0, 1)
    assert appliance.requests == []


def test_rejected_login_stops_all_requests_during_cooldown(appliance):
    now = [0.0]
    c = client(appliance, clock=lambda: now[0])
    appliance.status = 401
    with pytest.raises(AuthError):
        c.read(0, 1)
    with pytest.raises(AuthError):
        c.frame("cam", "640x480")
    assert len(appliance.requests) == 1
    now[0], appliance.status = 301.0, 200
    c.read(0, 1)
    assert len(appliance.requests) == 2


def test_simultaneous_viewers_share_one_frame(appliance):
    c = client(appliance)
    threads = [threading.Thread(target=c.frame, args=("cam", "640x480")) for _ in range(10)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(appliance.requests) == 1


@pytest.mark.parametrize("cam,res", [("../x", "640x480"), ("cam", "1/../x"), ("a/b", "640x480")])
def test_frame_rejects_path_tricks(appliance, cam, res):
    with pytest.raises(ValueError):
        client(appliance).frame(cam, res)
    assert appliance.requests == []


def test_polling_only_reads(appliance):
    c = client(appliance)
    c.read(0, 1)
    c.cameras()
    assert all(r.startswith("/xmlQuery.priv?QUERY=<variable-query") for r in appliance.requests)


def test_only_audio_actions_can_be_played(appliance):
    c = client(appliance)
    assert [s.id for s in c.sounds()] == ["beep"]
    with pytest.raises(ApplianceError, match="no longer exists"):
        c.play("mail")
    assert not any("testalertact" in r for r in appliance.requests)
    c.play("beep")
    assert appliance.requests[-1] == "/testalertact?ACT_ID=beep"
    # Action settings hold passwords, so they must never be asked for.
    assert all('incvalue="no"' in r for r in appliance.requests if "nbAlertAction" in r)


def test_product(appliance):
    assert client(appliance).product() == {
        "model": "NBRK0450",
        "name": "Rack Monitor 450",
        "firmware": "4.6.4",
    }


def test_unclear_pod_states_are_unknown():
    def pod(varid, value):
        return (
            f'<variable varid="{varid}" classpath="/nbEnclosure/x">{value}'
            '<metadata slotid="nbLabel"><nls-string-val raw="x">Pod</nls-string-val></metadata>'
            "</variable>"
        )

    body = (
        pod("a", "<u32-val>0</u32-val>")
        + pod("b", "<u32-val>2</u32-val>")
        + pod("c", '<u32-val isnull="yes"/>')
        + pod("d", "<u32-val>9</u32-val>")
    )
    states = {k: v[1] for k, v in parse_reading(document(NOW, body)).pods.items()}
    assert states == {"a": 0, "b": 2, "c": None, "d": None}
