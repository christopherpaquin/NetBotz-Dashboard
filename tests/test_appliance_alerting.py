"""Changing the alerting of the appliance, against a fake one that stores it."""

import dataclasses
import json
import xml.etree.ElementTree as ET
from threading import Lock

import pytest
from alerting_unit import WORLD, AlertingUnit, nls, ref, struct, variable
from test_units import two  # noqa: F401 (a fixture)

from netbotz_dashboard.appliance_alerting import FOREVER, ApplianceAlerting
from netbotz_dashboard.appliance_change import ALWAYS
from netbotz_dashboard.appliance_config import ConfigRefused, Stale
from netbotz_dashboard.client import ApplianceError, Client
from netbotz_dashboard.store import Store

WORD = "hunter2"  # never to be seen in the log
REAL_NOW = 1_700_000_000_000  # the appliance's clock is far ahead of this


@pytest.fixture
def unit(tmp_path):
    fake = AlertingUnit()
    fake.store = Store(tmp_path / "h.db")
    client = Client("127.0.0.1", fake.port, "u", "p", tls=False, timeout=5)
    fake.lock = Lock()
    fake.alerting = ApplianceAlerting(
        client, fake.store, fake.lock, now_ms=lambda: REAL_NOW, sleep=lambda s: None
    )
    yield fake
    fake.close()


def item(unit, what, varid):
    return next(x for x in unit.alerting.read()[what] if x["id"] == varid)


def edit(unit, what, varid, **new):
    shown = item(unit, what, varid)
    body = {"what": what, "id": varid, "version": shown["version"], "label": shown["label"]}
    if what == "profile":
        body["sequences"] = shown["sequences"]
    else:
        body["values"] = {}
    return unit.alerting.save({**body, **new})


def create(unit, what, **new):
    return unit.alerting.save({"what": what, "id": None, "label": "New", **new})


def remove(unit, what, varid):
    version = item(unit, what, varid)["version"]
    return unit.alerting.delete({"what": what, "id": varid, "version": version})


def texts(unit):
    return {k: ET.tostring(v, encoding="unicode") for k, v in unit.variables.items()}


def raw(unit, varid):
    return ET.tostring(unit.variables[varid], encoding="unicode")


def log_text(unit):
    return json.dumps(unit.store.config_changes())


def test_reading(unit):
    data = unit.alerting.read()
    high = item(unit, "threshold", "nbHigh")
    assert high["sensor"] == "nbTemp" and high["problem"] == ""
    assert high["values"]["max"] == 25.55559 and high["values"]["sev"] == 2
    assert "Advanced View" in item(unit, "threshold", "nbForced")["problem"]
    assert "Advanced View" in item(unit, "action", "nbPdu")["problem"]
    assert {k["label"] for k in data["kinds"]["threshold"]} == {"Range", "IncRate", "StateMatch"}
    # A camera without a name is called after its pod.
    assert [c["label"] for c in data["choices"]["nbCamera"]] == ["Pod", "Second"]
    assert data["mail"]["values"]["servers"][1]["port"] is None
    hidden = [p["id"] for k in data["kinds"]["action"] for p in k["params"]]
    assert "locale" not in hidden


def test_only_the_changed_field_of_a_threshold_is_sent(unit):
    before = texts(unit)
    assert edit(unit, "threshold", "nbHigh", values={"max": 27})["outcome"] == "confirmed"
    sent = ET.fromstring(unit.writes[0])
    assert sent.get("rollback-on-error") == "yes"
    assert [e.get("fieldid") for e in sent.find(".//struct-val")] == ["parm_2"]
    after = texts(unit)
    assert {k for k in after if after[k] != before[k]} == {"nbHigh"}
    assert "keep me" in after["nbHigh"] and "9.444466" in after["nbHigh"]
    change = unit.store.config_changes()[0]
    assert change["section"] == "Threshold: High"
    assert (change["before"], change["wanted"]) == ({"Max": "25.5556 °C"}, {"Max": "27 °C"})


def test_a_field_that_was_not_there_gets_a_free_place(unit):
    values = {"sev": 1, "cameras": ["nbCam_1", "nbCam_2"]}
    assert edit(unit, "threshold", "nbHigh", values=values)["outcome"] == "confirmed"
    shown = item(unit, "threshold", "nbHigh")["values"]
    assert shown["sev"] == 1 and shown["cameras"] == ["nbCam_1", "nbCam_2"]
    assert shown["max"] == 25.55559 and "keep me" in raw(unit, "nbHigh")


@pytest.mark.parametrize(
    "values",
    [
        {"max": 86.0}, {"min": -1}, {"min": 30.0}, {"max": float("nan")}, {"max": float("inf")},
        {"max": 10**400}, {"sev": 10**400},
        {"max": "27"}, {"max": True}, {"sev": 3}, {"sev": 1.5}, {"enabled": 1}, {"unknown": 1},
        {"locale": "xx"}, {"cameras": ["nbGone"]}, {"cameras": "nbCam_1"}, {"notify": ["a b"]},
        {"notify": ["a,b"]}, {"profile": "nbGone"}, {"sched": "0 0"}, {"sched": "G 0 0 0 0 0 0"},
        {"sched": "FF 0 0 0 0 0 0"}, "x",
    ],
)  # fmt: skip
def test_bad_threshold_values_are_never_sent(unit, values):
    with pytest.raises(ConfigRefused):
        edit(unit, "threshold", "nbHigh", values=values)
    assert not unit.writes and not unit.store.config_changes()


def test_untouched_values_do_not_count_as_a_change(unit):
    with pytest.raises(ConfigRefused, match="Nothing"):
        edit(unit, "threshold", "nbHigh", values={"max": 25.555590, "sev": 2})


def test_a_schedule_survives(unit):
    sunday = "F" * 24 + " 0 0 0 0 0 " + "1" + "0" * 23
    edit(unit, "threshold", "nbHigh", values={"sched": sunday.lower()})
    assert item(unit, "threshold", "nbHigh")["values"]["sched"] == sunday


def test_creating_a_threshold(unit):
    made = create(
        unit, "threshold", kind="nbPlcyCls_nbRangeThresh", sensor="nbTemp", label="Too warm",
        values={"min": 0, "max": 30.5, "enabled": False},
    )  # fmt: skip
    assert made["outcome"] == "confirmed"
    new = item(unit, "threshold", made["id"])
    assert (new["label"], new["sensor"], new["problem"]) == ("Too warm", "nbTemp", "")
    assert new["values"]["max"] == 30.5 and new["values"]["enabled"] is False
    assert new["values"]["profile"] == "nbAlertProfile_default"
    for slot in ("nbPolicyBlockCls", "nbSensorID"):
        assert slot in raw(unit, made["id"])
    assert remove(unit, "threshold", made["id"])["outcome"] == "confirmed"
    assert made["id"] not in unit.variables


@pytest.mark.parametrize(
    "new",
    [
        {"kind": "nbPlcyCls_nbRangeThresh", "sensor": "nbDoor", "values": {"min": 0, "max": 1}},
        {"kind": "nbPlcyCls_nbStateMatchThresh", "sensor": "nbTemp", "values": {}},
        {"kind": "nbPlcyCls_nbStateMatchThresh", "sensor": "nbDoor", "values": {"error": 2}},
        {"kind": "nbPlcyCls_nbStateMatchDoorSequenceThresh", "sensor": "nbDoor", "values": {}},
        {"kind": "nbPlcyCls_nbRangeThresh", "sensor": "nbGone", "values": {"max": 5}},
        {"kind": "nbPlcyCls_nbRangeThresh", "sensor": "nbTemp", "values": {}},  # 0 to 0
        {"kind": None, "sensor": "nbTemp", "values": {}},
        {"kind": ["x"], "sensor": ["nbTemp"], "values": {}},
    ],
)
def test_thresholds_that_cannot_be_created(unit, new):
    with pytest.raises(ConfigRefused):
        create(unit, "threshold", **new)
    assert not unit.writes


@pytest.mark.parametrize("size, good", [(80, True), (86, False), (-1, False)])
def test_a_rate_is_not_limited_like_a_reading(unit, size, good):
    """A sensor from 20 to 100 can change by 80, or by less than 20."""
    unit.variables["nbTemp"].find("metadata[@slotid='nbMinVal']")[0].text = "20"
    unit.variables["nbTemp"].find("metadata[@slotid='nbMaxVal']")[0].text = "100"
    new = {"kind": "nbPlcyCls_nbIncRateThresh", "sensor": "nbTemp"}
    if not good:
        with pytest.raises(ConfigRefused):
            create(unit, "threshold", **new, values={"incsize": size})
        return
    made = create(unit, "threshold", **new, values={"incsize": size, "timewin": 120})
    assert made["outcome"] == "confirmed"
    with pytest.raises(ConfigRefused):
        edit(unit, "threshold", made["id"], values={"timewin": 59})


def test_renaming_only(unit):
    assert edit(unit, "threshold", "nbHigh", label=" Too  hot ")["outcome"] == "confirmed"
    assert item(unit, "threshold", "nbHigh")["label"] == "Too hot"
    assert ET.fromstring(unit.writes[0])[0].tag == "meta-add"


@pytest.mark.parametrize("label", ["", " ", "x" * 65, "a\x00", "%{|x%}", 5, None])
def test_bad_names(unit, label):
    with pytest.raises(ConfigRefused):
        edit(unit, "threshold", "nbHigh", label=label)


def test_each_address_keeps_its_language(unit):
    edit(unit, "action", "nbMail", values={"notify": ["b@example.com", "new@example.com"]})
    assert "<string-val>b@example.com,new@example.com</string-val>" in raw(unit, "nbMail")
    assert "<string-val>de_DE,en_US</string-val>" in raw(unit, "nbMail")


def test_extras_of_an_action(unit):
    extras = {"sevlist": ["crit", "warn"], "incpix": 3, "incgraph": True}
    assert edit(unit, "action", "nbMail", extras=extras)["outcome"] == "confirmed"
    shown = item(unit, "action", "nbMail")["extras"]
    assert (shown["sevlist"], shown["incpix"], shown["incgraph"]) == (["warn", "crit"], 3, True)
    for bad in ({"incpix": -1}, {"sevlist": ["x"]}, {"incmap": True}, {"other": 1}, {"sched": ""}):
        with pytest.raises(ConfigRefused):
            edit(unit, "action", "nbMail", extras=bad)
    with pytest.raises(ConfigRefused):  # a trap has no pictures
        edit(unit, "action", "nbTrap", extras={"incpix": 3})


def test_a_password_is_kept_unless_given_and_never_logged(unit):
    edit(unit, "action", "nbFtp", values={"hostname_0": "192.0.2.9", "password_0": ""})
    assert unit.secrets == []
    done = edit(unit, "action", "nbFtp", values={"password_0": WORD})
    assert done["outcome"] == "password not checked" and unit.secrets == [WORD]
    edit(unit, "action", "nbTrap", values={"community": "secret2"})
    assert not any(s in log_text(unit) for s in (WORD, "secret1", "secret2"))
    assert "password_0" not in item(unit, "action", "nbFtp")["values"]


def test_creating_an_action(unit):
    made = create(
        unit, "action", kind="nbAlertActCls_nbSendFTPAlert",
        values={"hostname_0": "ftp.example.com", "password_0": WORD},
        extras={"sevlist": ["err"]},
    )  # fmt: skip
    assert made["outcome"] == "password not checked" and unit.secrets == [WORD]
    new = item(unit, "action", made["id"])
    assert new["extras"]["sevlist"] == ["err"] and new["extras"]["sched"] == ALWAYS
    assert "nbAlertActionCls" in raw(unit, made["id"])
    assert WORD not in log_text(unit)
    for kind in ("nbAlertActCls_nbSendRpduShutdownV1", "nbAlertActCls_nbNone"):
        with pytest.raises(ConfigRefused):
            create(unit, "action", kind=kind, values={})


@pytest.mark.parametrize("host", ["a b", "999.1.1.1", "http://x"])
def test_bad_host(unit, host):
    with pytest.raises(ConfigRefused):
        edit(unit, "action", "nbFtp", values={"hostname_0": host})


def test_a_device_that_is_gone_can_stay_chosen(unit):
    assert edit(unit, "action", "nbLight", label="Lamp", values={"switchid": "nbGone"})
    with pytest.raises(ConfigRefused):
        edit(unit, "action", "nbLight", values={"switchid": "nbOther"})


def test_deleting_something_that_is_used(unit):
    with pytest.raises(ConfigRefused, match="Unplugged, Usual"):
        remove(unit, "action", "nbMail")
    with pytest.raises(ConfigRefused, match="Pod"):  # used only by a pod
        remove(unit, "profile", "nbAlertProfile_unplug")
    with pytest.raises(ConfigRefused, match="default"):
        remove(unit, "profile", "nbAlertProfile_default")
    assert not unit.writes
    assert remove(unit, "action", "nbFtp")["outcome"] == "confirmed"
    assert remove(unit, "profile", "nbAlertProfile_free")["outcome"] == "confirmed"


def test_nothing_is_deleted_if_its_users_cannot_be_read(unit, monkeypatch):
    def broken(varid):
        raise ApplianceError("no answer")

    monkeypatch.setattr(unit.alerting._client, "users_of", broken)
    for what, varid in (("action", "nbFtp"), ("threshold", "nbHigh")):
        with pytest.raises(ApplianceError):
            remove(unit, what, varid)
    assert not unit.writes


def test_a_threshold_that_something_refers_to_is_kept(unit):
    other = '<variable varid="nbX" classpath="/nbX"><varid-val>nbHigh</varid-val></variable>'
    unit.variables["nbX"] = ET.fromstring(other)
    with pytest.raises(ConfigRefused, match="nbX"):
        remove(unit, "threshold", "nbHigh")
    assert not unit.writes


def test_a_preview_tells_what_would_change_and_sends_nothing(unit):
    shown = edit(unit, "threshold", "nbHigh", values={"max": 27}, preview=True)
    assert shown == {"before": {"Max": "25.5556 °C"}, "wanted": {"Max": "27 °C"}}
    shown = edit(unit, "action", "nbFtp", values={"password_0": WORD}, preview=True)
    assert WORD not in json.dumps(shown) and len(shown["wanted"]) == 1
    new = {"profile": "nbAlertProfile_free", "sev": 1, "sched": "F" * 24 + " 0" * 6}
    shown = edit(unit, "threshold", "nbHigh", values=new, preview=True)["wanted"]
    assert shown == {"Profile": "Unused", "Sev": "Warning", "Sched": "off Sun 0:00 to 24:00"}
    shown = edit(unit, "threshold", "nbOpen", values={"error": 1}, preview=True)
    assert shown == {"before": {"Error": "Open"}, "wanted": {"Error": "Closed"}}
    new = {"kind": "nbPlcyCls_nbIncRateThresh", "sensor": "nbTemp", "values": {"incsize": 5}}
    shown = create(unit, "threshold", **new, preview=True)["wanted"]
    assert shown == {"Incsize": "5 °C difference", "Name": "New"}
    shown = edit(unit, "action", "nbMail", extras={"incpix": 3}, preview=True)
    assert shown["wanted"] == {"Most pictures to include": "3"}
    with pytest.raises(ConfigRefused):
        edit(unit, "threshold", "nbHigh", values={"max": 999}, preview=True)
    assert not unit.writes and not unit.store.config_changes()


def test_every_change_can_be_seen_in_the_preview(unit):
    def differs(what, varid, **new):
        shown = edit(unit, what, varid, **new, preview=True)
        assert shown["wanted"]
        assert all(shown["before"][k] != shown["wanted"][k] for k in shown["wanted"]), shown

    times = "1" + "0" * 23 + " 0 0 0 0 0 " + "0" * 22 + "8F"
    varid = "nbAlertProfile_default"
    steps = item(unit, "profile", varid)["sequences"]
    for new in (
        {"pictures": 2}, {"graphs": 0}, {"maps": 0}, {"schedule": times}, {"start": 11},
        {"interval": 121}, {"repeats": 4}, {"repeats": 0}, {"label": "x"}, {"actions": []},
    ):  # fmt: skip
        differs("profile", varid, sequences=[{**steps[0], **new}, steps[1]])
    for values in (
        {"max": 25.5557}, {"enabled": False}, {"sev": 0}, {"sched": times}, {"notify": ["a@b.c"]},
        {"profile": "nbAlertProfile_free"}, {"cameras": ["nbCam_1"]},
    ):  # fmt: skip
        differs("threshold", "nbHigh", values=values)
    for extras in ({"sched": times}, {"sevlist": []}, {"incpix": 1}, {"incgraph": True}):
        differs("action", "nbMail", extras=extras)
    edit(unit, "threshold", "nbHigh", values={"sched": times})
    said = unit.store.config_changes()[0]["wanted"]["Sched"]
    assert said == "off Sun 0:00 to 0:15, Sat 22:45 to 24:00"


@pytest.mark.parametrize("over", [True, False])
def test_an_alert_that_is_over_does_not_keep_its_threshold(unit, over):
    text = variable("nbErrorCond_1", "/nbErrorCond", struct(policyblock=ref("nbHigh")),
                    nbLabel=nls("Too hot"), nbErrorResolved=over)  # fmt: skip
    unit.variables["nbErrorCond_1"] = ET.fromstring(text)
    if over:
        assert remove(unit, "threshold", "nbHigh")["outcome"] == "confirmed"
        return
    with pytest.raises(ConfigRefused, match="Too hot"):
        remove(unit, "threshold", "nbHigh")


def test_only_known_things_can_be_deleted(unit):
    for body in ({"what": "mail", "id": "nbSMTP"}, {"what": "threshold", "id": "nbMail"}, {}):
        with pytest.raises(ConfigRefused):
            unit.alerting.delete(body)
    assert not unit.writes


def test_changing_a_profile_keeps_what_we_do_not_know(unit):
    varid = "nbAlertProfile_default"
    steps = item(unit, "profile", varid)["sequences"]
    steps[0].update(repeats=FOREVER, interval=300, actions=["nbTrap", "nbMail"])
    assert edit(unit, "profile", varid, sequences=steps)["outcome"] == "confirmed"
    assert item(unit, "profile", varid)["sequences"] == steps
    assert "keep me too" in raw(unit, varid) and "nbOther" in raw(unit, varid)
    assert "until it is over" in log_text(unit)


def test_removing_and_adding_steps_leaves_no_gap(unit):
    varid = "nbAlertProfile_default"
    steps = item(unit, "profile", varid)["sequences"]
    new = {**steps[0], "label": "Third", "actions": ["nbTrap"]}
    del new["key"]
    assert edit(unit, "profile", varid, sequences=[steps[1], new])["outcome"] == "confirmed"
    shown = item(unit, "profile", varid)["sequences"]
    assert [(s["key"], s["label"]) for s in shown] == [("sched_0", "Second"), ("sched_1", "Third")]


def test_bad_profiles(unit):
    varid = "nbAlertProfile_default"
    good = item(unit, "profile", varid)["sequences"][0]
    for bad in (
        {"start": -1}, {"interval": 5}, {"repeats": FOREVER + 1}, {"actions": ["nbGone"]},
        {"actions": [[]]}, {"label": ""}, {"schedule": "x"}, {"pictures": 3}, {"key": "sched_9"},
        {"key": []}, {"start": "1"},
    ):  # fmt: skip
        with pytest.raises(ConfigRefused):
            edit(unit, "profile", varid, sequences=[{**good, **bad}])
    for bad in ([good, good], ["x"], "x", [{}], [good] * 30):
        with pytest.raises(ConfigRefused):
            edit(unit, "profile", varid, sequences=bad)
    with pytest.raises(ConfigRefused, match="Nothing"):
        edit(unit, "profile", varid)
    assert not unit.writes


def test_creating_a_profile(unit):
    step = {
        "label": "Only", "start": 0, "interval": 60, "repeats": 0, "actions": ["nbMail"],
        "schedule": ALWAYS, "pictures": 0, "graphs": 1, "maps": 2,
    }  # fmt: skip
    made = create(unit, "profile", sequences=[step])
    assert made["outcome"] == "confirmed"
    assert item(unit, "profile", made["id"])["sequences"] == [{"key": "sched_0", **step}]


def pause(unit, varid, minutes):
    version = item(unit, "profile", varid)["version"]
    return unit.alerting.pause({"id": varid, "version": version, "minutes": minutes})


def test_pausing_goes_by_the_clock_of_the_appliance(unit):
    varid = "nbAlertProfile_default"
    steps = item(unit, "profile", varid)["sequences"]
    assert pause(unit, varid, 60)["outcome"] == "confirmed"
    assert f"<utc-val>{unit.now // 1000 + 3600}</utc-val>" in raw(unit, varid)
    shown = item(unit, "profile", varid)
    assert shown["paused_until"] == REAL_NOW + 3_600_000 and shown["sequences"] == steps
    unit.now += 3_700_000
    assert item(unit, "profile", varid)["paused_until"] is None
    assert pause(unit, varid, 0)["outcome"] == "confirmed"
    assert "<utc-val>0</utc-val>" in raw(unit, varid)
    for bad in (-1, 7 * 24 * 60 + 1, "60", None, 0):
        with pytest.raises(ConfigRefused):
            pause(unit, varid, bad)


def test_editing_a_paused_profile_keeps_it_paused(unit):
    varid = "nbAlertProfile_default"
    pause(unit, varid, 60)
    edit(unit, "profile", varid, label="Other")
    shown = item(unit, "profile", varid)
    assert shown["label"] == "Other" and shown["paused_until"] == REAL_NOW + 3_600_000


def mail(unit, number=0, **new):
    shown = unit.alerting.read()["mail"]
    values = {**shown["values"]}
    sender = new.pop("sender", values["from"])
    servers = [{**s, "password": ""} for s in values["servers"]]
    servers[number].update(new)
    values.update({"from": sender, "servers": servers})
    return unit.alerting.save({"what": "mail", "version": shown["version"], "values": values})


def test_mail_server(unit):
    assert mail(unit, hostname="mail.example.com", usessl=2)["outcome"] == "confirmed"
    assert unit.secrets == []  # the password was not touched
    assert mail(unit, password=WORD)["outcome"] == "password not checked"
    assert unit.secrets == [WORD] and WORD not in log_text(unit)
    assert mail(unit, 1, hostname="192.0.2.77", port=587)["outcome"] == "confirmed"
    assert mail(unit, user="")["outcome"] == "confirmed"
    assert unit.secrets == [WORD, ""]  # no login, so no password either
    with pytest.raises(ConfigRefused, match="Nothing"):
        mail(unit)


@pytest.mark.parametrize(
    "new",
    [
        {"hostname": "a b"}, {"port": None}, {"port": 0}, {"port": 70000}, {"port": "25"},
        {"usessl": 5}, {"user": "", "password": "x"}, {"password": 5}, {"extra": 1},
        {"sender": "a b"}, {"sender": None},
    ],
)  # fmt: skip
def test_bad_mail_server(unit, new):
    with pytest.raises(ConfigRefused):
        mail(unit, **new)
    assert not unit.writes


def test_only_messages_can_be_tested(unit):
    version = item(unit, "action", "nbTrap")["version"]
    with pytest.raises(Stale):
        unit.alerting.test({"what": "action", "id": "nbTrap", "version": "old"})
    unit.alerting.test({"what": "action", "id": "nbTrap", "version": version})
    unit.alerting.test({"what": "mail", "address": "me+x@example.com"})
    assert unit.tests == ["/testalertact?ACT_ID=nbTrap", "/test-email?TARGET=me+x@example.com"]
    for body in (
        {"id": "nbPdu"}, {"id": "nbLight"}, {"id": "nbHigh"}, {"id": None}, {},
        {"what": "mail", "address": "a@b.example&X=1"}, {"what": "mail", "address": ""},
        {"what": "mail"},
    ):  # fmt: skip
        with pytest.raises(ConfigRefused):
            unit.alerting.test(body)
    assert len(unit.tests) == 2 and not unit.writes


def test_an_outdated_page_is_refused(unit):
    shown = item(unit, "threshold", "nbHigh")
    edit(unit, "threshold", "nbHigh", values={"max": 27})
    body = {"what": "threshold", "id": "nbHigh", "version": shown["version"], "label": "High"}
    with pytest.raises(Stale):
        unit.alerting.save({**body, "values": {"max": 28}})
    with pytest.raises(Stale):
        unit.alerting.delete(body)
    with unit.lock, pytest.raises(Stale):
        edit(unit, "threshold", "nbHigh", values={"max": 29})


@pytest.mark.parametrize("mode, outcome", [("refuse", "rejected"), ("drop", "unknown")])
def test_outcomes_are_honest(unit, mode, outcome):
    shown = item(unit, "threshold", "nbOpen")
    unit.mode = mode
    body = {"what": "threshold", "id": "nbOpen", "version": shown["version"]}
    assert unit.alerting.delete(body)["outcome"] == outcome
    assert unit.store.config_changes()[0]["outcome"] == outcome and len(unit.writes) == 1


def test_a_change_that_does_not_show_up_is_not_confirmed(unit, monkeypatch):
    monkeypatch.setattr(unit, "write", lambda change: unit.results([("nbHigh", "success")]))
    assert edit(unit, "threshold", "nbHigh", values={"max": 27})["outcome"] == "not confirmed"


def test_nothing_is_sent_if_it_cannot_be_logged(unit, monkeypatch):
    def broken(*args):
        raise OSError("disk full")

    monkeypatch.setattr(unit.store, "begin_config_change", broken)
    with pytest.raises(OSError):
        edit(unit, "threshold", "nbHigh", values={"max": 27})
    assert not unit.writes


@pytest.mark.parametrize(
    "varid, old, new",
    [
        ("nbHigh", "<double-val>25.555590</double-val>", "<string-val>hot</string-val>"),
        ("nbAlertProfile_default", "<u32-val>120</u32-val>", "<string-val>2 min</string-val>"),
        ("nbSMTP", "<u32-val>25</u32-val>", "<string-val>smtp</string-val>"),
    ],
)
def test_what_is_stored_in_an_unknown_way_cannot_be_changed(unit, varid, old, new):
    text = raw(unit, varid)
    assert old in text
    unit.variables[varid] = ET.fromstring(text.replace(old, new))
    data = unit.alerting.read()
    found = [x for w in ("threshold", "profile") for x in data[w] if x["id"] == varid]
    assert (found[0] if found else data["mail"])["problem"]
    with pytest.raises(ConfigRefused):
        if varid == "nbSMTP":
            unit.alerting.save({"what": "mail", "version": "x", "values": {}})
        else:
            edit(unit, "threshold" if found[0].get("values") else "profile", varid, label="New")
    assert not unit.writes


def test_a_unit_without_any_alerting(tmp_path):
    fake = AlertingUnit(world=WORLD[:1])
    client = Client("127.0.0.1", fake.port, "u", "p", tls=False, timeout=5)
    data = ApplianceAlerting(client, Store(tmp_path / "h.db"), Lock()).read()
    assert data["threshold"] == data["profile"] == [] and data["mail"]["problem"]
    fake.close()


def test_over_https(two):  # noqa: F811
    call, fakes, units, _ = two
    routes = [f"/api/alerting/{r}" for r in ("read", "save", "delete", "pause", "test")]
    fake = AlertingUnit()
    attic = units[1].app.alerting
    attic._client = Client("127.0.0.1", fake.port, "u", "p", tls=False, timeout=5)
    attic._sleep = lambda s: None
    for route in routes:
        assert call(f"/d/attic{route}", {}, "POST", login=None)[0] == 401
        assert call(route, {}, "POST")[0] == 404  # the overview is no unit
        assert call(f"/d/attic{route}")[0] == 404
    code, data = call("/d/attic/api/alerting/read", {}, "POST")
    high = next(t for t in data["threshold"] if t["id"] == "nbHigh")
    body = {"what": "threshold", "id": "nbHigh", "version": high["version"], "label": "High"}
    save = "/d/attic/api/alerting/save"
    assert code == 200 and call(save, {**body, "values": {"max": 999}}, "POST")[0] == 400
    assert call(save, {**body, "values": {"max": 27}}, "POST")[1]["outcome"] == "confirmed"
    assert call(save, {**body, "values": {"max": 28}}, "POST")[0] == 409
    trap = next(a for a in data["action"] if a["id"] == "nbTrap")
    test = {"what": "action", "id": "nbTrap", "version": trap["version"]}
    assert call("/d/attic/api/alerting/test", test, "POST")[0] == 200
    assert units[0].app.store.config_changes() == []  # the other unit is left alone
    writes, tests = len(fake.writes), len(fake.tests)
    call.site.config = dataclasses.replace(call.site.config, allow_config=False)
    for route in routes:
        assert call(f"/d/attic{route}", body, "POST")[0] == 403
    assert (len(fake.writes), len(fake.tests)) == (writes, tests)
    assert not any("xmlWrite" in r or "test" in r for f in fakes for r in f.requests)
    fake.close()
