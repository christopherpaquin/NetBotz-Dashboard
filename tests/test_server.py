import base64
import dataclasses
import json
import ssl
import threading
import urllib.error
import urllib.request

import pytest
from conftest import JPEG, NOW, document, free_port, motion

from netbotz_dashboard import server as server_module
from netbotz_dashboard.client import Client
from netbotz_dashboard.collector import Collector
from netbotz_dashboard.config import ConfigError, load
from netbotz_dashboard.server import App, Server, Site, tls_context
from netbotz_dashboard.settings import PageSettings, Settings
from netbotz_dashboard.setup_env import complete
from netbotz_dashboard.store import Store

PORT = 0  # a new one for each test


@pytest.fixture
def site(appliance, cert, tmp_path, monkeypatch):
    monkeypatch.setattr(server_module.time, "sleep", lambda s: None)
    global PORT
    PORT = free_port()
    env = tmp_path / "env"
    env.write_text(
        f"NETBOTZ_HOST=127.0.0.1\nNETBOTZ_PORT={appliance.port}\nNETBOTZ_USER=u\n"
        f"NETBOTZ_PASSWORD=p\nNETBOTZ_FINGERPRINT={appliance.fingerprint}\n"
        f"DASHBOARD_BIND=127.0.0.1\nDASHBOARD_PORT={PORT}\nDASHBOARD_USER=me\n"
        f"DASHBOARD_PASSWORD=pw\nDASHBOARD_CERT={cert[0]}\nDASHBOARD_KEY={cert[1]}\n"
        f"DATA_DIR={tmp_path}\n"
    )
    config = load(env)
    (tmp_path / "snapshots").mkdir()
    (tmp_path / "secret.jpg").write_bytes(b"secret")
    store = Store(tmp_path / "h.db")
    c = Client("127.0.0.1", appliance.port, "u", "p", fingerprint=appliance.fingerprint)
    collector = Collector(c, store, tmp_path / "snapshots")
    appliance.body = document(NOW, motion([(NOW - 9000, 0), (NOW - 1000, 1)]))
    collector.poll_once()
    shared = Settings(config.settings_file)
    app = App(config.devices[0], c, store, collector, shared)
    pages = Site(config, [app], PageSettings(shared, config.overview_file))
    server = Server(pages, tls_context(config))
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def get(path, login="me:pw"):
        request = urllib.request.Request(f"https://127.0.0.1:{PORT}" + path)
        if login:
            request.add_header(
                "Authorization", "Basic " + base64.b64encode(login.encode()).decode()
            )
        try:
            with urllib.request.urlopen(
                request, context=ssl._create_unverified_context(), timeout=10
            ) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    get.app, get.site = app, pages
    yield get, collector, tmp_path
    server.shutdown()
    server.server_close()


PRIVATE = [
    "/",
    "/app.js",
    "/style.css",
    "/icon.svg",
    "/api/status",
    "/api/history?sensor=x",
    "/api/motion",
    "/camera/nbOwlEnc_0_CAMERA.jpg",
    "/snapshots/1-a.jpg",
    "/nothing",
]


@pytest.mark.parametrize("path", PRIVATE)
@pytest.mark.parametrize("login", [None, "me:wrong", "me:", ":pw"])
def test_everything_needs_the_login(site, path, login):
    assert site[0](path, login)[0] == 401


def test_pages_and_data(site):
    get, _, folder = site
    for path in PRIVATE[:4]:
        assert get(path)[0] == 200
    status = json.loads(get("/api/status")[1])
    assert status["sensors"][0]["value"] == 1 and status["cameras"][0]["label"] == "Camera Pod"
    assert "password" not in json.dumps(status).lower()
    assert get("/camera/nbOwlEnc_0_CAMERA.jpg?res=160x120") == (200, JPEG)
    name = next((folder / "snapshots").iterdir()).name
    assert get(f"/snapshots/{name}") == (200, JPEG)


@pytest.mark.parametrize(
    "path,code",
    [("/camera/other.jpg", 404), ("/camera/nbOwlEnc_0_CAMERA.jpg?res=9999x9999", 400),
     ("/snapshots/../secret.jpg", 404), ("/snapshots/%2e%2e/secret.jpg", 404),
     ("/api/history?start=5&end=5", 400), ("/api/motion?start=0", 400),
     ("/api/motion?start=%C2%B2", 400)],
)  # fmt: skip
def test_bad_requests(site, path, code):
    assert site[0](path)[0] == code


def test_health_reflects_fresh_data_without_login(site):
    get, collector, _ = site
    assert get("/healthz", None)[0] == 503
    collector.error, collector.last_ok = None, collector._now()
    assert json.loads(get("/healthz", None)[1]) == {"ok": True, "answering": 1, "units": 1}


def test_setup_fills_blanks_once_and_keeps_edits(appliance, tmp_path):
    tricky = "a#b=$c"
    env = tmp_path / ".env"
    template = (server_module.Path(__file__).parent.parent / ".env-template").read_text()
    text = template.replace("NETBOTZ_HOST=", "NETBOTZ_HOST=127.0.0.1")
    text = text.replace("NETBOTZ_PORT=", f"NETBOTZ_PORT={appliance.port}")
    text = text.replace("NETBOTZ_USER=", "NETBOTZ_USER=u")
    env.write_text(text)
    with pytest.raises(ConfigError, match="NETBOTZ_PASSWORD"):
        complete(env, tmp_path, ask=False, trust_new=False)
    env.write_text(text.replace("NETBOTZ_PASSWORD=", f"NETBOTZ_PASSWORD={tricky}"))
    complete(env, tmp_path, ask=False, trust_new=False)
    first = env.read_text()
    config = load(env)
    unit = config.devices[0]
    assert unit.fingerprint == appliance.fingerprint and unit.password == tricky
    assert len(config.dash_password) >= 20 and env.stat().st_mode & 0o777 == 0o600
    complete(env, tmp_path, ask=False, trust_new=False)
    assert env.read_text() == first
    assert appliance.requests == []


def put(path, body, login="me:pw", kind="application/json", method="PUT"):
    request = urllib.request.Request(
        f"https://127.0.0.1:{PORT}" + path, data=json.dumps(body).encode(), method=method
    )
    request.add_header("Content-Type", kind)
    if login:
        request.add_header("Authorization", "Basic " + base64.b64encode(login.encode()).decode())
    try:
        with urllib.request.urlopen(
            request, context=ssl._create_unverified_context(), timeout=10
        ) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_saving_settings(site):
    get, _, folder = site
    now = json.loads(get("/api/status")[1])["settings"]
    good = {"settings": {"display": {"temperature": "F"}}, "version": now["version"]}
    assert put("/api/settings", good, login=None)[0] == 401
    assert put("/api/settings", good, kind="text/plain")[0] == 415
    assert put("/api/status", good)[0] == 404
    assert put("/api/settings", {"settings": {"display": {"x": 1}}, "version": ""})[0] == 400
    assert put("/api/settings", ["x"])[0] == 400
    assert not (folder / "dashboard.conf").exists()
    code, saved = put("/api/settings", good)
    assert code == 200 and saved["display"]["temperature"] == "F"
    assert put("/api/settings", good)[0] == 409


def test_export_and_stats(site):
    get, collector, _ = site
    end = collector._now()
    url = f"sensor=nbOwlEnc_0_CMOT&start={end - 5000}&end={end}"
    lines = get(f"/api/export.csv?{url}")[1].decode().split()
    assert lines[0] == "time_utc,value" and lines[1].endswith(",0.0") and len(lines) == 3
    history = json.loads(get(f"/api/history?{url}")[1])
    assert [v for _, v in history["points"]] == [0, 1] and history["truncated"] is False


def test_speaker_test(site, appliance):
    good = {"sound": "beep"}
    path = "/api/speaker-test"
    assert put(path, good, login=None, method="POST")[0] == 401
    assert put(path, good, kind="text/plain", method="POST")[0] == 415
    assert put(path, {"sound": "mail"}, method="POST")[0] == 409
    assert put(path, good, method="PUT")[0] == 404
    assert not any("testalertact" in r for r in appliance.requests)
    code, body = put(path, good, method="POST")
    assert code == 200 and body["tests"][0]["label"] == "beep label"
    assert put(path, good, method="POST")[0] == 409
    assert sum("testalertact" in r for r in appliance.requests) == 1


def test_speaker_test_can_be_turned_off(site, appliance):
    app = site[0].app
    app.device = dataclasses.replace(app.device, speaker_test=False)
    assert app.status()["speaker"]["sounds"] == []
    assert put("/api/speaker-test", {"sound": "beep"}, method="POST")[0] == 403
    assert not any("testalertact" in r for r in appliance.requests)


def test_alert_test_message(site):
    app = site[0].app
    path = "/api/alert-test"
    assert put(path, {}, login=None, method="POST")[0] == 401
    assert put(path, {}, method="POST")[0] == 409  # Slack is not set up

    class Fake:
        error, sent = None, 0

        def test(self):
            self.sent += 1

    app.sender = Fake()
    assert put(path, {}, method="POST")[0] == 200
    assert put(path, {}, method="POST")[0] == 409
    assert app.sender.sent == 1 and app.status()["alerts"]["slack"] is True
