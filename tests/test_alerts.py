import json
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from netbotz_dashboard import alerts
from netbotz_dashboard.alerts import (
    Alerter,
    Chime,
    DeliveryError,
    Limits,
    Sender,
    Slack,
    StateRule,
    is_quiet,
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


def raise_alert(rig, value=65):
    for _ in range(14):
        rig.step(value)


def test_seen_is_kept_on_improvement_and_reset_when_it_gets_worse(rig):
    raise_alert(rig, 75)
    first = rig.store.active_alerts()["t"]
    assert first["level"] == 2 and first["seen_ms"] is None
    assert rig.store.mark_seen("t", first["alert"], 5) and rig.store.mark_seen(
        "t", first["alert"], 9
    )
    raise_alert(rig, 65)
    better = rig.store.active_alerts()["t"]
    assert (better["level"], better["seen_ms"], better["alert"]) == (1, 5, first["alert"])
    raise_alert(rig, 75)
    worse = rig.store.active_alerts()["t"]
    assert worse["level"] == 2 and worse["seen_ms"] is None and worse["alert"] != first["alert"]


def test_an_old_page_cannot_mark_a_newer_alert(rig):
    raise_alert(rig)
    old = rig.store.active_alerts()["t"]["alert"]
    raise_alert(rig, 50)
    assert not rig.store.mark_seen("t", old, 5)
    raise_alert(rig)
    assert not rig.store.mark_seen("t", old, 5)
    assert rig.store.active_alerts()["t"]["seen_ms"] is None


def test_database_of_an_older_version_is_brought_up_to_date(tmp_path):
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE alert_level (sensor TEXT PRIMARY KEY, level INTEGER NOT NULL)")
        db.execute("INSERT INTO alert_level VALUES ('t', 1), ('expired', 2)")
        db.execute(
            "CREATE TABLE alert (id INTEGER PRIMARY KEY AUTOINCREMENT, ms INTEGER NOT NULL,"
            " sensor TEXT NOT NULL, label TEXT NOT NULL, level INTEGER NOT NULL,"
            " text TEXT NOT NULL, sent INTEGER NOT NULL, error TEXT)"
        )
        db.execute("INSERT INTO alert VALUES (7, 1, 't', 'T', 1, 'x', 1, NULL)")
    db.close()
    for _ in range(2):  # and doing it again changes nothing
        store = Store(path)
        assert store.active_alerts() == {
            "t": {"level": 1, "alert": 7, "seen_ms": None, "sounded_ms": None},
            "expired": {"level": 2, "alert": 0, "seen_ms": None, "sounded_ms": None},
        }
        store.close()


@pytest.mark.parametrize(
    "span,minute,quiet",
    [("", 0, False), ("22:00-07:00", 1320, True), ("22:00-07:00", 419, True),
     ("22:00-07:00", 420, False), ("22:00-07:00", 720, False), ("12:30-13:00", 760, True),
     ("12:30-13:00", 780, False), ("08:00-08:00", 480, False)],
)  # fmt: skip
def test_quiet_hours(span, minute, quiet):
    assert is_quiet(span, minute) is quiet


class Speaker:
    def __init__(self, rig, sound):
        rig.conf.write_text(f"{rig.conf.read_text()}[sound]\n{sound}")
        self.played, self.minute, self.broken, self.rig = [], 720, False, rig

        def play(sound):
            if self.broken:
                raise OSError("no")
            self.played.append(sound)

        self.chime = Chime(rig.store, rig.settings, play, lambda: rig.now, lambda: self.minute)

    def wait(self, minutes, value=65):
        for _ in range(minutes * 12):
            self.rig.step(value)
            self.chime.tick()
        return len(self.played)


def test_sound_plays_once_or_repeats_until_seen(rig):
    speaker = Speaker(rig, "play = warning\nsound = beep\nrepeat = 0\n")
    assert speaker.wait(10) == 1 and speaker.played == ["beep"]
    assert speaker.wait(3, 75) == 2  # worse, so again
    assert speaker.wait(5, 50) == 2
    rig.conf.write_text(rig.conf.read_text().replace("repeat = 0", "repeat = 5"))
    assert speaker.wait(12) == 5  # at once, and after 5 and 10 minutes
    rig.store.mark_seen("t", rig.store.active_alerts()["t"]["alert"], rig.now)
    assert speaker.wait(20) == 5


def test_sound_respects_level_quiet_hours_and_off(rig):
    speaker = Speaker(rig, "play = critical\nquiet = 22:00-07:00\n")
    assert speaker.wait(3) == 0
    speaker.minute = 60
    assert speaker.wait(3, 75) == 0
    speaker.minute = 421
    assert speaker.wait(1, 75) == 1  # still going on in the morning
    rig.conf.write_text(rig.conf.read_text().replace("play = critical", "play = off"))
    assert speaker.wait(3, 50) == 1 and speaker.wait(3, 75) == 1


def test_a_failed_sound_is_tried_again_after_a_minute(rig):
    speaker = Speaker(rig, "play = warning\n")
    speaker.broken = True
    speaker.wait(3)
    speaker.broken = False
    assert speaker.wait(2) == 1


def test_no_sound_for_a_unit_that_does_not_answer(rig):
    speaker = Speaker(rig, "play = warning\n")
    rig.step(50)
    for _ in range(12):
        rig.step(seconds=30, poll=False)
        speaker.chime.tick()
    assert rig.log() == [("appliance", 2)] and speaker.played == []


@pytest.mark.parametrize(
    "bad",
    [{"sound": {"play": "loud"}}, {"sound": {"repeat": 61}}, {"sound": {"repeat": "x"}},
     {"sound": {"quiet": "25:00-07:00"}}, {"sound": {"quiet": "22-7"}}, {"sound": {"sound": "a b"}},
     {"trend": {"t": "maybe"}}, {"trend": {"a b": "off"}}],
)  # fmt: skip
def test_bad_sound_and_trend_settings(bad):
    with pytest.raises(SettingsError):
        validate(bad)


def test_an_alert_whose_log_entry_expired_can_be_heard_once_and_seen(rig):
    raise_alert(rig)
    with rig.store._db as db:
        db.execute("UPDATE alert_level SET alert=NULL")
        db.execute("DELETE FROM alert")
    rig.store._add_columns()
    assert Speaker(rig, "play = warning\n").wait(5) == 1
    assert rig.store.mark_seen("t", 0, 5)
