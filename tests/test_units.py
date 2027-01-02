"""Several units in one dashboard. Both use the same sensor and camera ids, as
two units of the same model do."""

import base64
import json
import sqlite3
import ssl
import threading
import urllib.error
import urllib.request

import pytest
from conftest import JPEG, NOW, Appliance, document, free_port, motion, temperature

from netbotz_dashboard import server as server_module
from netbotz_dashboard.__main__ import Unit
from netbotz_dashboard.config import ConfigError, load
from netbotz_dashboard.server import Server, Site, tls_context
from netbotz_dashboard.settings import PageSettings, Settings
from netbotz_dashboard.setup_env import complete_device, set_password
from netbotz_dashboard.store import Store

CAM = "nbOwlEnc_0_CAMERA"


@pytest.fixture
def two(cert, tmp_path, monkeypatch):
    monkeypatch.setattr(server_module.time, "sleep", lambda s: None)
    fakes = [Appliance(*cert), Appliance(*cert)]
    port = free_port()

    def unit(fake):
        return (
            f"NETBOTZ_HOST=127.0.0.1\nNETBOTZ_PORT={fake.port}\nNETBOTZ_USER=u\n"
            f"NETBOTZ_PASSWORD=p\nNETBOTZ_FINGERPRINT={fake.fingerprint}\n"
        )

    conf = tmp_path / "conf"
    (conf / "devices").mkdir(parents=True)
    (conf / "config.env").write_text(
        unit(fakes[0]) + f"DASHBOARD_BIND=127.0.0.1\nDASHBOARD_PORT={port}\nDASHBOARD_USER=me\n"
        f"DASHBOARD_PASSWORD=pw\nDASHBOARD_CERT={cert[0]}\nDASHBOARD_KEY={cert[1]}\n"
        f"DATA_DIR={tmp_path}/data\n"
    )
    (conf / "devices" / "attic.env").write_text(unit(fakes[1]) + "DEVICE_NAME=Attic\n")
    config = load(conf / "config.env")
    shared = Settings(config.settings_file)
    units = [Unit(config, d, shared) for d in config.devices]
    for fake, value, state in zip(fakes, (20.0, 30.0), (0, 1)):
        fake.body = document(
            NOW, temperature([(NOW - 5000, value)]) + motion([(NOW - 9000, 0), (NOW - 900, state)])
        )
    for u in units:
        u.app.collector.poll_once()
        u.app.collector.error = None
        u.app.collector.last_ok = u.app.collector._now()
    pages = Site(config, [u.app for u in units], PageSettings(shared, config.overview_file))
    server = Server(pages, tls_context(config))
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def call(path, body=None, method="GET", login="me:pw"):
        request = urllib.request.Request(
            f"https://127.0.0.1:{port}" + path,
            data=None if body is None else json.dumps(body).encode(),
            method=method,
            headers={"Content-Type": "application/json"},
        )
        if login:
            token = base64.b64encode(login.encode()).decode()
            request.add_header("Authorization", f"Basic {token}")
        try:
            with urllib.request.urlopen(
                request, context=ssl._create_unverified_context(), timeout=10
            ) as r:
                raw, code = r.read(), r.status
        except urllib.error.HTTPError as e:
            raw, code = e.read(), e.code
        try:
            return code, json.loads(raw)
        except ValueError:
            return code, raw

    call.site = pages
    yield call, fakes, units, conf
    for closing in (server, *(f.server for f in fakes)):
        closing.shutdown()  # only closing it would leave its thread spinning
        closing.server_close()


def value(status, sensor):
    return next(s["value"] for s in status["sensors"] if s["id"] == sensor)


def test_each_unit_has_its_own_page_and_history(two):
    call, _, units, conf = two
    assert value(call("/d/main/api/status")[1], "nbTemp") == 20
    assert value(call("/d/attic/api/status")[1], "nbTemp") == 30
    assert len(call("/d/main/api/motion")[1]["events"]) == 0
    event = call("/d/attic/api/motion")[1]["events"][0]
    assert call(f"/d/attic/snapshots/{event['file']}") == (200, JPEG)
    assert call(f"/d/main/snapshots/{event['file']}")[0] == 404
    data = conf.parent / "data"
    assert (data / "history.sqlite3").exists()  # the first unit's place never changes
    assert (data / "devices" / "attic" / "history.sqlite3").exists()


def test_overview_reaches_the_right_unit(two):
    call, fakes, _, _ = two
    status = call("/api/status")[1]
    assert (value(status, "nbTemp@main"), value(status, "nbTemp@attic")) == (20, 30)
    assert [u["name"] for u in status["units"]] == ["NBRK0450", "Attic"]
    assert {c["id"] for c in status["cameras"]} == {f"{CAM}@main", f"{CAM}@attic"}
    assert call("/api/history?sensor=nbTemp@attic")[1]["points"][-1][1] == 30
    assert b",30.0" in call("/api/export.csv?sensor=nbTemp@attic")[1]
    before = [len(f.requests) for f in fakes]
    assert call(f"/camera/{CAM}@attic.jpg?res=160x120") == (200, JPEG)
    assert [len(f.requests) for f in fakes] == [before[0], before[1] + 1]


@pytest.mark.parametrize(
    "path",
    ["/api/history?sensor=nbTemp", "/api/history?sensor=nbTemp@nowhere",
     "/api/history?sensor=@main",
     f"/camera/{CAM}.jpg", f"/camera/{CAM}@nowhere.jpg", "/api/motion", "/snapshots/1-a.jpg",
     "/d/nowhere/", "/d/overview/", "/d/../api/status", "/d/main/d/attic/"],
)  # fmt: skip
def test_overview_refuses_what_is_unclear(two, path):
    assert two[0](path)[0] == 404


def test_login_comes_first_everywhere(two):
    for path in ("/", "/d/main/", "/d/attic/api/status", "/d/nowhere/", "/api/status"):
        assert two[0](path, login=None)[0] == 401


def test_actions_belong_to_one_unit(two):
    call, fakes, _, _ = two
    for path in ("/api/speaker-test", "/api/alert-test"):
        assert call(path, {"sound": "beep"}, "POST")[0] == 404
    assert call("/d/attic/api/speaker-test", {"sound": "beep"}, "POST")[0] == 200
    played = [any("testalertact" in r for r in f.requests) for f in fakes]
    assert played == [False, True]


def test_one_unit_down_does_not_affect_the_other(two):
    call, fakes, units, _ = two
    assert call("/healthz", login=None) == (200, {"ok": True, "answering": 2, "units": 2})
    units[1].app.collector.error = "down"
    assert call("/healthz", login=None) == (503, {"ok": False, "answering": 1, "units": 2})
    status = call("/api/status")[1]
    assert status["appliance"]["error"] == "no answer from Attic"
    assert [u["ok"] for u in status["units"]] == [True, False]
    assert call("/d/main/api/status")[1]["appliance"]["ok"] is True


def test_layouts_are_separate_and_display_is_shared(two):
    call, _, _, conf = two

    def settings(path):
        return call(f"{path}api/status")[1]["settings"]

    now = settings("/d/attic/")
    new = {"display": {**now["display"], "temperature": "F", "title": "Up there"},
           "layout": {"motion": [1, 1, 6, 4]}, "levels": {"nbTemp": "1 2 3 4"}}  # fmt: skip
    code, saved = call("/d/attic/api/settings", {"version": now["version"], "settings": new}, "PUT")
    assert code == 200 and saved["display"]["title"] == "Up there"
    main, overview = settings("/d/main/"), settings("/")
    assert main["display"]["temperature"] == overview["display"]["temperature"] == "F"
    assert main["display"]["title"] == "auto" and main["layout"] == {} == main["levels"]
    assert overview["levels"] == {"nbTemp@attic": "1 2 3 4"}
    text = (conf / "dashboard-attic.conf").read_text()
    assert "title = Up there" in text and "temperature" not in text
    # A page that is out of date in either file is refused, and changes neither.
    old = {"version": now["version"], "settings": {**new, "layout": {}}}
    assert call("/d/attic/api/settings", old, "PUT")[0] == 409
    stale = settings("/d/attic/")
    assert call("/d/main/api/settings", {"version": main["version"], "settings": {
        "display": {**main["display"], "temperature": "C"}}}, "PUT")[0] == 200  # fmt: skip
    assert (
        call(
            "/d/attic/api/settings",
            {"version": stale["version"], "settings": {"layout": {}}},
            "PUT",
        )[0]
        == 409
    )
    assert settings("/d/attic/")["layout"] == {"motion": [1, 1, 6, 4]}


def test_overview_layout_is_saved(two):
    call = two[0]
    now = call("/api/status")[1]["settings"]
    layout = {
        "gauge:nbTemp@attic": [1, 1, 3, 4],
        "unit@main": [4, 1, 4, 3],
        "camera@main": [1, 5, 6, 7],
    }
    body = {"version": now["version"], "settings": {"display": now["display"], "layout": layout}}
    assert call("/api/settings", body, "PUT")[0] == 200
    assert call("/api/status")[1]["settings"]["layout"] == layout


def test_disconnected_camera_is_reported(two):
    call, _, units, _ = two
    units[1].app.collector.pods = {"nbOwlEnc_0": ("Camera Pod", 0)}
    cameras = {c["id"]: c["connected"] for c in call("/api/status")[1]["cameras"]}
    assert cameras == {f"{CAM}@main": True, f"{CAM}@attic": False}
    assert call(f"/d/attic/camera/{CAM}.jpg")[0] == 409


def test_slack_title_names_the_unit(two):
    assert [u.title() for u in two[2]] == ["NBRK0450", "Attic"]


@pytest.mark.parametrize("bad", ["main", "overview", "Attic", "-a", "a" * 33, "a b"])
def test_bad_ids_are_refused(two, bad):
    conf = two[3]
    (conf / "devices" / "attic.env").rename(conf / "devices" / f"{bad}.env")
    with pytest.raises(ConfigError):
        load(conf / "config.env")


def test_adding_a_unit_without_questions(appliance, tmp_path):
    template = (server_module.Path(__file__).parent.parent / ".env-device-template").read_text()
    path = tmp_path / "attic.env"
    path.write_text(template)
    with pytest.raises(ConfigError, match="NETBOTZ_HOST"):
        complete_device(path, ask=False, trust_new=False)
    filled = template.replace("NETBOTZ_HOST=", "NETBOTZ_HOST=127.0.0.1")
    filled = filled.replace("NETBOTZ_PORT=", f"NETBOTZ_PORT={appliance.port}")
    for key in ("NETBOTZ_USER=", "NETBOTZ_PASSWORD="):
        filled = filled.replace(key, key + "x")
    path.write_text(filled)
    complete_device(path, ask=False, trust_new=False)
    text = path.read_text()
    assert f"NETBOTZ_FINGERPRINT={appliance.fingerprint}" in text and "DEVICE_NAME=attic" in text
    assert path.stat().st_mode & 0o777 == 0o600


def test_set_password(tmp_path, monkeypatch, capsys):
    env = tmp_path / ".env"
    env.write_text("# keep me\nDASHBOARD_PASSWORD=old\nOTHER=1\n")

    class Typed:
        def __init__(self, text):
            self.text = text

        def isatty(self):
            return False

        def readline(self):
            return self.text

    monkeypatch.setattr("sys.stdin", Typed("apc\n"))  # any length is the owner's choice
    set_password(env)
    assert "PASSWORD=apc\n" in env.read_text()
    monkeypatch.setattr("sys.stdin", Typed("new pass#=1\n"))
    set_password(env)
    assert env.read_text() == "# keep me\nDASHBOARD_PASSWORD=new pass#=1\nOTHER=1\n"
    monkeypatch.setattr("sys.stdin", Typed("\n"))
    set_password(env)
    generated = env.read_text().split("PASSWORD=")[1].split()[0]
    assert len(generated) >= 20 and generated not in capsys.readouterr().out


def test_old_admin_password_line_is_ignored(two):
    conf = two[3] / "config.env"
    conf.write_text(conf.read_text() + "ADMIN_PASSWORD=x\n")
    assert load(conf).allow_config is True
    conf.write_text(conf.read_text() + "ALLOW_CONFIG=false\n")
    assert load(conf).allow_config is False


def test_home_screen_files_need_no_login_and_nothing_else_changes(two):
    call = two[0]
    for base in ("/", "/d/attic/"):
        code, manifest = call(f"{base}manifest.webmanifest", login=None)
        assert code == 200 and manifest["start_url"] == "./"
        assert call(f"{base}icon-192.png", login=None)[0] == 200
    for path in ("/icon.svg", "/style.css", "/other.png", "/d/attic/x/icon-192.png"):
        assert call(path, login=None)[0] == 401


def test_camera_size_and_phone_order_are_settings_of_one_unit(two):
    call = two[0]
    now = call("/d/attic/api/status")[1]["settings"]
    new = {"camera": {**now["camera"], "size": "160x120"},
           "phone": {"order": ["motion", "camera"], "hidden": ["status"]}}  # fmt: skip
    body = {"version": now["version"], "settings": new}
    code, saved = call("/d/attic/api/settings", body, "PUT")
    assert code == 200 and saved["phone"] == new["phone"] and saved["layout"] == now["layout"]
    sizes = {c["id"]: c["size"] for c in call("/api/status")[1]["cameras"]}
    assert sizes == {f"{CAM}@main": "640x480", f"{CAM}@attic": "160x120"}


def test_marking_an_alert_as_seen(two):
    call, _, units, _ = two
    path = "/d/attic/api/alert-seen"
    units[1].app.store.record_alerts(NOW, [("nbTemp", "T", 1, "is x", 2, None)], [])
    active = call("/api/status")[1]["alerts"]["active"]
    assert set(active) == {"nbTemp@attic"}
    body = {"sensor": "nbTemp", "alert": active["nbTemp@attic"]["alert"]}
    assert call(path, body, "POST", login=None)[0] == 401
    assert call("/api/alert-seen", body, "POST")[0] == 404  # belongs to one unit
    assert call("/d/main/api/alert-seen", body, "POST")[0] == 409
    assert call(path, {**body, "alert": True}, "POST")[0] == 400
    assert call(path, {**body, "alert": 99}, "POST")[0] == 409
    code, answer = call(path, body, "POST")
    assert code == 200 and answer["active"]["nbTemp"]["seen_ms"]


def test_trend_setting_works_on_the_overview(two):
    call = two[0]
    now = call("/api/status")[1]["settings"]
    body = {"version": now["version"], "settings": {"trend": {"nbTemp@attic": "off"}}}
    assert call("/api/settings", body, "PUT")[1]["trend"] == {"nbTemp@attic": "off"}
    assert call("/d/attic/api/status")[1]["settings"]["trend"] == {}


def test_clearing_entries_of_the_alert_list(two):
    call, _, units, _ = two
    store = units[1].app.store
    store.record_alerts(NOW, [("nbTemp", "T", 1, "is x", 2, None)], [])
    store.record_alerts(NOW + 1, [("nbTemp", "T", 2, "is y", 2, None)], [])
    rows = call("/api/status")[1]["alerts"]["recent"]
    assert [(r["text"], r["unit"]) for r in rows] == [("is y", "attic"), ("is x", "attic")]
    path, body = "/d/attic/api/alert-clear", {"alerts": [rows[1]["id"]]}
    assert call(path, body, "POST", login=None)[0] == 401
    assert call("/api/alert-clear", body, "POST")[0] == 404  # belongs to one unit
    for bad in ({}, {"alerts": []}, {"alerts": ["1"]}, {"alerts": [True]}, {"alerts": [10**30]},
                {"alerts": 1}, {"alerts": [1] * 501}):  # fmt: skip
        assert call(path, bad, "POST")[0] == 400
    waiting = len(store.waiting_alerts())
    assert call(path, body, "POST")[0] == 200
    status = call("/d/attic/api/status")[1]["alerts"]
    assert [r["text"] for r in status["recent"]] == ["is y"]
    assert set(status["active"]) == {"nbTemp"}  # the problem itself stays visible
    assert len(store.waiting_alerts()) == waiting  # and its message is still sent


def test_an_older_database_learns_to_clear(tmp_path):
    path = tmp_path / "h.db"
    old = sqlite3.connect(path)
    old.executescript(
        "CREATE TABLE alert (id INTEGER PRIMARY KEY AUTOINCREMENT, ms INTEGER NOT NULL,"
        " sensor TEXT NOT NULL, label TEXT NOT NULL, level INTEGER NOT NULL, text TEXT NOT NULL,"
        " sent INTEGER NOT NULL, error TEXT);"
        "INSERT INTO alert VALUES (1, 5, 's', 'L', 1, 'is x', 1, NULL);"
    )
    old.close()
    store = Store(path)
    assert len(store.recent_alerts()) == 1
    store.clear_alerts([1], NOW)
    assert store.recent_alerts() == [] and Store(path).recent_alerts() == []
