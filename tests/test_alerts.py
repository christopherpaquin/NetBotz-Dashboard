import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from netbotz_dashboard import alerts
from netbotz_dashboard.alerts import (
    Alerter,
    DeliveryError,
    Limits,
    Sender,
    Slack,
    StateRule,
    message,
    parse_rule,
)
from netbotz_dashboard.client import Sensor
from netbotz_dashboard.settings import Settings, SettingsError, validate
from netbotz_dashboard.store import Store

T0 = 1_800_000_000_000


def test_rules():
    assert parse_rule("50F - 80F 32C") == Limits(10, None, pytest.approx(26.667, abs=0.01), 32)
    assert parse_rule("critical Leak  Detected") == StateRule(2, "Leak Detected")
    limits = Limits(10, 20, 60, 70)
    assert [limits.level(v) for v in (9, 10, 19, 20, 60, 61, 70, 71)] == [2, 1, 1, 0, 0, 1, 1, 2]
    assert Limits(None, None, None, 5).level(5) == 0


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "1 2 3",
        "- - - -",
        "4 3 2 1",
        "- 5 5 -",
        "nan 1 2 3",
        "1e9 2 3 4",
        "inf - - -",
        "critical",
    ],
)
def test_bad_rules(bad):
    with pytest.raises(SettingsError):
        validate({"levels": {"s": bad}})


def test_rules_cannot_inject_lines():
    clean = validate({"levels": {"s": "critical a\n[display]\ntitle = x"}})
    assert "\n" not in clean["levels"]["s"]
    with pytest.raises(SettingsError):
        validate({"levels": {"a\nb": "1 2 3 4"}})


class Rig:
    def __init__(self, folder, levels="t = 10 20 60 70\nleak = critical Leak Detected\n"):
        self.conf = folder / "dashboard.conf"
        self.conf.write_text(f"[levels]\n{levels}")
        self.folder, self.now, self.fresh = folder, T0, True
        self.pods = {"cam": ("Camera Pod", 2)}
        self.store = Store(folder / "h.db")
        self.settings = Settings(self.conf)
        self.start()

    def start(self, deliver=True):
        self.alerter = Alerter(self.store, self.settings, self.now, deliver)

    def step(self, t=None, leak=0, seconds=5, poll=True):
        self.now += seconds * 1000
        if poll:
            sensors = [
                Sensor("t", "Temp <1>", "k", "e", "PctRH", [], [(self.now, t)]),
                Sensor("leak", "Leak", "k", "e", "", ["No Leak", "Leak Detected"],
                       [(self.now, leak)]),
            ]  # fmt: skip
            self.store.record(sensors, set(), 0, self.now)
        self.alerter.tick(self.now, lambda s: self.fresh, self.pods)

    def log(self):
        return [(a["sensor"], a["level"]) for a in reversed(self.store.recent_alerts())]


@pytest.fixture
def rig(tmp_path):
    return Rig(tmp_path)


def test_numbers_must_hold_and_states_do_not(rig):
    for _ in range(11):
        rig.step(65, leak=1)
    assert rig.log() == [("leak", 2)]
    for _ in range(3):
        rig.step(65, leak=1)
    assert rig.log() == [("leak", 2), ("t", 1)]


def test_brief_spike_is_ignored(rig):
    for value in [50, 75, 75, 50, 75, 75, 50] * 6:
        rig.step(value)
    assert rig.log() == []


def test_wobbling_at_the_limit_sends_one_message(rig):
    for _ in range(20):
        rig.step(61)
    for i in range(200):
        rig.step(59.5 if i // 20 % 2 else 60.5)
    assert rig.log() == [("t", 1)]
    for _ in range(20):
        rig.step(55)
    assert rig.log() == [("t", 1), ("t", 0)]


def test_warning_to_critical_and_back(rig):
    for value in [65] * 15 + [75] * 15 + [65] * 15 + [50] * 15:
        rig.step(value)
    assert rig.log() == [("t", 1), ("t", 2), ("t", 1), ("t", 0)]


def test_missing_or_stale_readings_neither_recover_nor_complete_a_hold(rig):
    for _ in range(15):
        rig.step(75)
    for _ in range(30):
        rig.step(None)
    assert rig.log() == [("t", 2)]
    rig.step(50)
    rig.fresh = False
    for _ in range(30):
        rig.step(50)
    rig.fresh = True
    rig.step(50)
    assert rig.log() == [("t", 2)]


def test_restart_does_not_repeat_and_restarts_the_hold(rig):
    for _ in range(15):
        rig.step(75)
    for _ in range(8):
        rig.step(50)
    rig.start()
    for _ in range(8):
        rig.step(50)
    assert rig.log() == [("t", 2)]
    for _ in range(8):
        rig.step(50)
    assert rig.log() == [("t", 2), ("t", 0)]


def test_removing_a_limit_clears_silently_but_a_broken_file_does_not(rig):
    for _ in range(15):
        rig.step(75)
    rig.conf.write_text("[levels]\nt = nonsense\n")
    rig.start()
    rig.alerter._settings = Settings(rig.conf)  # as after a restart: no last good settings
    rig.step(75)
    assert rig.store.alert_levels() == {"t": 2}
    rig.conf.write_text("[levels]\n")
    rig.step(75)
    assert rig.store.alert_levels() == {} and rig.log() == [("t", 2)]


def test_appliance_outage_is_reported_once_with_recovery(rig):
    rig.step(50)
    for _ in range(30):
        rig.step(seconds=30, poll=False)
    assert rig.log() == [("appliance", 2)]
    rig.start()
    rig.step(seconds=30, poll=False)
    assert rig.log() == [("appliance", 2)]
    rig.step(50)
    assert rig.log() == [("appliance", 2), ("appliance", 0)]


def test_starting_after_long_downtime_waits_before_reporting(rig):
    rig.step(50)
    rig.now += 86_400_000
    rig.start()
    rig.step(seconds=60, poll=False)
    assert rig.log() == []


def test_message_is_escaped_and_numbered():
    row = {"id": 7, "level": 2, "label": "A <!channel> & b", "text": "is {x}"}
    text = message("T", row)
    assert "&lt;!channel&gt; &amp; b" in text and "is {x}" in text and text.endswith("alert #7")


class FakeSlack:
    def __init__(self):
        self.sent, self.fail = [], None

    def post(self, text):
        if self.fail:
            raise self.fail
        self.sent.append(text)


def make_sender(rig, slack):
    return Sender(
        rig.store, slack, lambda: "T", lambda: rig.now, lambda: rig.settings.current()["messages"]
    )


def test_delivery_retries_gives_up_and_expires(rig):
    slack = FakeSlack()
    sender = make_sender(rig, slack)
    rig.step(50, leak=1)
    slack.fail = DeliveryError("could not reach Slack", permanent=False)
    assert sender.send_waiting() is False and sender.error
    assert len(rig.store.waiting_alerts()) == 1
    slack.fail = None
    assert sender.send_waiting() and sender.error is None
    assert len(slack.sent) == 1 and "50" not in slack.sent[0]
    assert sender.send_waiting() and len(slack.sent) == 1
    rig.step(50, leak=0)
    slack.fail = DeliveryError("Slack answered HTTP 404", permanent=True)
    sender.send_waiting()
    assert rig.store.recent_alerts()[0]["error"] == "Slack answered HTTP 404"
    slack.fail = None
    rig.step(50, leak=1)
    rig.now += alerts.EXPIRES_MS + 1
    sender.send_waiting()
    assert len(slack.sent) == 1 and not rig.store.waiting_alerts()


def test_without_slack_nothing_is_queued(rig):
    rig.start(deliver=False)
    rig.step(50, leak=1)
    assert rig.log() == [("leak", 2)] and not rig.store.waiting_alerts()


@pytest.fixture
def hook():
    got = []
    answer = {"code": 200, "location": None}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            got.append(
                (self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            )
            self.send_response(answer["code"])
            if answer["location"]:
                self.send_header("Location", answer["location"])
            self.end_headers()

        def do_GET(self):
            got.append((self.path, "followed"))
            self.send_response(200)
            self.end_headers()

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}/SECRET", got, answer
    server.shutdown()
    server.server_close()


def test_slack_post(hook):
    url, got, _ = hook
    Slack(url).post("hi")
    assert got == [("/SECRET", {"text": "hi"})]


@pytest.mark.parametrize("code,permanent", [(302, True), (404, True), (429, False), (500, False)])
def test_slack_errors_are_safe_to_show_and_redirects_refused(hook, code, permanent):
    url, got, answer = hook
    answer.update(code=code, location=url + "/elsewhere")
    with pytest.raises(DeliveryError) as caught:
        Slack(url).post("hi")
    assert caught.value.permanent is permanent and len(got) == 1
    assert "SECRET" not in repr(caught.value) and caught.value.__cause__ is None


def test_unreachable_slack_hides_the_address():
    with pytest.raises(DeliveryError) as caught:
        Slack("https://127.0.0.1:1/SECRET").post("hi")
    assert "SECRET" not in str(caught.value) and not caught.value.permanent


def test_old_page_cannot_delete_levels(rig):
    now = rig.settings.current()
    rig.settings.save({"display": {"title": "X"}}, now["version"])
    now = rig.settings.current()
    assert set(now["levels"]) == {"t", "leak"}
    rig.settings.save({"levels": {}}, now["version"])
    assert rig.settings.current()["levels"] == {}


def test_restored_limit_starts_a_new_hold(rig):
    original = rig.conf.read_text()
    rig.step(65)
    rig.conf.write_text("[levels]\n")
    for _ in range(15):
        rig.step(50)
    rig.conf.write_text(original)
    rig.step(65)
    assert rig.log() == []


def test_messages_can_be_turned_off_but_are_still_logged(rig):
    levels = rig.conf.read_text()
    for off, expected in (("leak = off", 0), ("all = off", 0), ("t = off", 1), ("leak = on", 1)):
        rig.conf.write_text(f"{levels}[messages]\n{off}\n")
        before = len(rig.store.waiting_alerts())
        rig.step(50, leak=1)
        latest = rig.store.recent_alerts()[0]
        assert (latest["sensor"], latest["level"]) == ("leak", 2)
        assert len(rig.store.waiting_alerts()) - before == expected
        assert latest["error"] == (None if expected else "turned off")
        rig.step(50, leak=0)


def test_appliance_message_can_be_turned_off(rig):
    rig.conf.write_text("[messages]\nappliance = off\n")
    rig.step(50)
    for _ in range(12):
        rig.step(seconds=30, poll=False)
    assert rig.log() == [("appliance", 2)] and not rig.store.waiting_alerts()


@pytest.mark.parametrize("bad", [{"all": "maybe"}, {"all": True}, {"a b": "off"}])
def test_bad_message_settings(bad):
    with pytest.raises(SettingsError):
        validate({"messages": bad})


def test_saving_only_messages_keeps_everything_else(rig):
    now = rig.settings.current()
    rig.settings.save({"messages": {"all": "on", "appliance": "on", "t": "off"}}, now["version"])
    after = rig.settings.current()
    assert after["levels"] == now["levels"] and after["messages"]["t"] == "off"
    rig.settings.save({"messages": {"all": "on", "appliance": "on"}}, after["version"])
    assert "t" not in rig.settings.current()["messages"]


@pytest.mark.parametrize("off,left", [("leak", 1), ("appliance", 1), ("all", 0), ("t", 2)])
def test_turning_off_also_stops_waiting_messages(rig, off, left):
    levels = rig.conf.read_text()
    slack = FakeSlack()
    sender = make_sender(rig, slack)
    slack.fail = DeliveryError("could not reach Slack", permanent=False)
    rig.step(50, leak=1)
    for _ in range(12):
        rig.step(seconds=30, poll=False)
    sender.send_waiting()
    assert len(rig.store.waiting_alerts()) == 2
    rig.conf.write_text(f"{levels}[messages]\n{off} = off\n")
    slack.fail = None
    assert sender.send_waiting() and len(slack.sent) == left
    assert len(rig.log()) == 2 and not rig.store.waiting_alerts()


def test_pod_disconnect_and_reconnect(rig):
    rig.pods = {"cam": ("Camera Pod", 0)}
    for _ in range(12):
        rig.step(50)
    assert rig.log() == []
    rig.step(50)
    assert rig.log() == [("pod.cam", 1)]
    assert rig.store.recent_alerts()[0]["text"] == "is disconnected"
    rig.start()  # a restart must neither repeat nor clear it
    rig.pods = None
    for _ in range(30):
        rig.step(50)
    assert rig.log() == [("pod.cam", 1)]
    rig.pods = {"cam": ("Camera Pod", 2)}
    for _ in range(13):
        rig.step(50)
    assert rig.log() == [("pod.cam", 1), ("pod.cam", 0)]


@pytest.mark.parametrize("unknown", [None, {"cam": ("Camera Pod", None)}])
def test_unknown_pod_state_restarts_the_hold_and_keeps_an_alert(rig, unknown):
    for _ in range(4):
        rig.pods = {"cam": ("Camera Pod", 0)}
        for _ in range(10):
            rig.step(50)
        rig.pods = unknown
        rig.step(50)
    assert rig.log() == []
    rig.pods = {"cam": ("Camera Pod", 0)}
    for _ in range(13):
        rig.step(50)
    rig.pods = unknown
    for _ in range(30):
        rig.step(50)
    assert rig.store.alert_levels() == {"pod.cam": 1} and len(rig.log()) == 1


def test_removed_pod_clears_silently_and_error_state_counts(rig):
    rig.pods = {"cam": ("Camera Pod", 1)}
    for _ in range(13):
        rig.step(50)
    assert rig.store.recent_alerts()[0]["text"] == "has an error"
    rig.pods = {}
    rig.step(50)
    assert rig.store.alert_levels() == {} and len(rig.log()) == 1


def test_pod_messages_can_be_turned_off(rig):
    rig.conf.write_text("[messages]\npods = off\n")
    rig.pods = {"cam": ("Camera Pod", 0)}
    for _ in range(13):
        rig.step(50)
    assert rig.log() == [("pod.cam", 1)] and not rig.store.waiting_alerts()


def test_an_expected_restart_gets_twice_the_time(rig):
    rig.step(50)
    rig.alerter.expect_restart(rig.now)
    for _ in range(19):
        rig.step(seconds=30, poll=False)
    assert rig.log() == []
    for _ in range(3):
        rig.step(seconds=30, poll=False)
    assert rig.log() == [("appliance", 2)]
