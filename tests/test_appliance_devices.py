"""Changing pods, sensors, cameras, and ports, against a fake appliance."""

import dataclasses
import json
import xml.etree.ElementTree as ET
from threading import Lock

import pytest
from alerting_unit import WORLD, AlertingUnit, enum, nls, ref, struct, u32, variable
from test_units import two  # noqa: F401 (a fixture)

from netbotz_dashboard.appliance_change import ALWAYS
from netbotz_dashboard.appliance_config import ConfigRefused, Stale
from netbotz_dashboard.appliance_devices import ApplianceDevices, pack_mask, unpack_mask
from netbotz_dashboard.client import ApplianceError, Client
from netbotz_dashboard.store import Store


def strings(*values):
    return f"<string-list-val>{''.join(f'<string-val>{v}</string-val>' for v in values)}</string-list-val>"  # noqa: E501


EMPTY = "0" * 300
NUMBERS = {
    "nbCameraMaxIntPct": 100, "nbCameraMaxIntMode": 1, "nbCameraBrightness": 100,
    "nbGammaCorrection": 80, "nbCameraBalancePresetIndex": 2, "nbCameraRedBalance": 80,
    "nbCameraBlueBalance": 180, "nbCameraTimePlacement": 1, "nbCameraQuality": 1,
}  # fmt: skip
CAMERA = variable(
    "nbCam", "/nbCamera/nbMdgCamera", u32(0), nbLabel=nls(""), nbEncID=ref("nbBeeper"),
    nbCameraDisable=False, nbCameraDisableSched=ALWAYS, nbCameraFlip=False, nbCameraFullView=True,
    **{k: u32(v) for k, v in NUMBERS.items()},
    nbCameraModeRes=strings("640x480", "1280x1024"),
    nbCameraOverlayZones=enum("None", "Bottom right"),
    nbCameraQualityModeLabels=enum("Normal", "High"),
    nbCameraQualModeInfo=struct(
        maxrate_0=strings("30.00", "10.00"), typsize_0=strings(42000, 165000),
        maxrate_1=strings("30.00", "10.00"), typsize_1=strings(63000, 255000)),
    nbCameraBalancePresets=struct(label_0=nls("Bulb"), red_0=u32(80), blue_0=u32(180),
                                  label_1=nls("Daylight"), red_1=u32(105), blue_1=u32(150)),
    nbCameraMotionCap=struct(
        motion_xres=u32(640), motion_yres=u32(480), patch_xres=u32(16), patch_yres=u32(16)),
    nbCameraMotionCfg=struct(
        motionmask=f"<octet-val>{EMPTY}</octet-val>", motionsize=u32(4), sensitivity=u32(4),
        enabled=True, showoutline=False, custom_sensitivity=u32(7)),
    nbCameraCaptureDef=struct(
        mode=u32(0), duration=u32(10), delay=u32(0), num_pix=u32(100), interval=u32(100),
        pre_event_duration=u32(0), num_pre_pix=u32(0), pan_x=0, pan_y=16, future=u32(5)),
)  # fmt: skip


def sensor_type(name, cls, label):
    text = struct(**{"class": cls}, ver="<i64-val>1</i64-val>", parms={"sensor_label": nls("x")})
    return variable(name, "/nbDINSensorType", text, nbLabel=nls(label))


DEVICES = (
    *WORLD,
    variable("nbBeeper", "/nbEnclosure/nbAlinkEnc", u32(2), nbLabel=nls("Sensor  Pod"),
             nbEncUnplugSev=4, nbEncUnplugProfile=ref("nbAlertProfile_default"),
             nbErrorStatusAlarmOpts=struct(alarm_enum=enum("no alarm", "siren", "beep")),
             nbErrorStatusAlarmCfg=struct(**{f"severity_{n}": 0 for n in range(5)}, other=9)),
    variable("nbPower", "/nbSensor/nbStateSensor", u32(0), nbLabel=nls("Power  (1)"),
             nbPortID=ref("nbDry"), nbHistoryTime=u32(28800), nbMaxHistoryTime=u32(43200),
             nbSensorPlugged=True),
    variable("nbPowerLimit", "/nbPolicyBlock", struct(x="1"), nbLabel=nls("Power is out"),
             nbSensorID=ref("nbPower")),
    variable("nbDry", "/nbPort/nbDINPort/nbAlinkDryContact", u32(2), nbLabel=nls("Dry (1)"),
             nbDINSupportsDryContact=True, nbDINSupports4to20mA=False,
             nbDINSensorDef=struct(typeid=ref("nbDINSensorType_DRY"), ver="1")),
    variable("nbMa", "/nbPort/nbDINPort/nbAlinkCurrentInput", u32(2), nbLabel=nls("4-20 (1)"),
             nbDINSupportsDryContact=False, nbDINSupports4to20mA=True),
    variable("nbOut", "/nbPort/nbRelayOutPort", u32(2), nbLabel=nls("Output (1)")),
    sensor_type("nbDINSensorType_DRY", "DRY", "Contact"),
    sensor_type("nbDINSensorType_WET", "DRY", "Water"),
    sensor_type("nbDINSensorType_LEVEL", "4TO20MA", "Level"),
    sensor_type("nbDINSensorType_AMP", "AMP", "Current"),
    variable("nbRelayOutType_sw", "/nbRelayOutType",
             struct(**{"class": "SWITCH"}, ver="<i64-val>1</i64-val>", parms={"init_on": False}),
             nbLabel=nls("Switch")),
    variable("nbLimits", "/nbCaptureLimit", struct(
        totalsizelimit=u32(8388608), preeventpixsizelimit=u32(1048576), maxduration=u32(1800))),
    CAMERA,
)  # fmt: skip


@pytest.fixture
def unit(tmp_path):
    fake = AlertingUnit(DEVICES)
    fake.store, fake.lock = Store(tmp_path / "h.db"), Lock()
    client = Client("127.0.0.1", fake.port, "u", "p", tls=False, timeout=5)
    fake.devices = ApplianceDevices(client, fake.store, fake.lock, sleep=lambda s: None)
    yield fake
    fake.close()


def item(unit, what, varid):
    return next(x for x in unit.devices.read()[what] if x["id"] == varid)


def edit(unit, what, varid, values, **more):
    version = item(unit, what, varid)["version"]
    body = {"what": what, "id": varid, "version": version, "values": values}
    return unit.devices.save({**body, **more})


def texts(unit):
    return {k: ET.tostring(v, encoding="unicode") for k, v in unit.variables.items()}


def sent(unit):
    """Slot -> value of the last change"""
    change = ET.fromstring(unit.writes[-1])
    return {m.get("slotid"): m[0] for m in change.iter("metadata")}


def part(struct_element, name):
    return struct_element.find(f"struct-element[@fieldid='{name}']")[0].text


def test_reading(unit):
    camera = item(unit, "camera", "nbCam")
    assert camera["values"]["mask"] == [] and camera["values"]["label"] == ""
    assert (camera["can"]["columns"], camera["can"]["rows"]) == (40, 30)
    assert (camera["can"]["pan_x"], camera["can"]["pan_y"]) == (320, 272)
    assert [x["label"] for x in camera["can"]["lights"]][2:] == ["Bulb", "Daylight"]
    assert item(unit, "sensor", "nbPower")["history"][-1] == 43200
    assert "unplugged" not in item(unit, "sensor", "nbTemp")["values"]
    assert item(unit, "pod", "nbPod")["sounds"] == []


def test_only_what_changed_is_sent(unit):
    before = texts(unit)
    new = {"label": "Power", "history": 43200, "unplugged": True}
    assert edit(unit, "sensor", "nbPower", new)["outcome"] == "confirmed"
    assert sent(unit).keys() == {"nbLabel", "nbHistoryTime"}
    after = texts(unit)
    assert {k for k in after if after[k] != before[k]} == {"nbPower"}
    change = unit.store.config_changes()[0]
    assert change["section"] == "Sensor: Power (1)" and change["wanted"]["Name"] == "Power"


def test_double_spaces_in_a_name_are_no_change(unit):
    with pytest.raises(ConfigRefused, match="Nothing"):
        edit(unit, "sensor", "nbPower", {"label": "Power (1)"})


def test_a_reading_that_changes_does_not_make_the_page_outdated(unit):
    version = item(unit, "camera", "nbCam")["version"]
    unit.variables["nbCam"][0].text = "1"  # motion
    assert item(unit, "camera", "nbCam")["version"] == version
    edit(unit, "camera", "nbCam", {"brightness": 120})
    with pytest.raises(Stale):
        unit.devices.save({"what": "camera", "id": "nbCam", "version": version, "values": {}})


def test_pod_and_its_beeper(unit):
    new = {"alarms": [0, 0, 1, 2, 0], "severity": 1, "profile": "nbAlertProfile_free"}
    assert edit(unit, "pod", "nbBeeper", new)["outcome"] == "confirmed"
    config = sent(unit)["nbErrorStatusAlarmCfg"]
    assert [part(config, f"severity_{n}") for n in range(5)] == ["0", "0", "1", "2", "0"]
    assert part(config, "other") == "9"  # not known here, so sent back
    wanted = unit.store.config_changes()[0]["wanted"]
    assert wanted["Alarm sound, Error"] == "siren" and "Alarm sound, Failure" not in wanted
    for bad in (
        {"alarms": [0] * 4}, {"alarms": [0, 0, 0, 0, 3]}, {"alarms": 1}, {"severity": 5},
        {"profile": "nbGone"}, {"profile": ["x"]}, {"label": ""}, {"other": 1},
    ):  # fmt: skip
        with pytest.raises(ConfigRefused):
            edit(unit, "pod", "nbBeeper", bad)
    with pytest.raises(ConfigRefused):  # no beeper in this one
        edit(unit, "pod", "nbPod", {"alarms": [0] * 5})


def test_trying_an_alarm_sound(unit):
    assert unit.devices.test_alarm({"id": "nbBeeper", "sound": 2}) == {"ok": True}
    assert sent(unit)["nbErrorStatusAlarmTest"].text == "2"
    for body in ({"id": "nbBeeper", "sound": 0}, {"id": "nbBeeper", "sound": 3},
                 {"id": "nbPod", "sound": 1}, {"id": "nbTemp", "sound": 1}, {}):  # fmt: skip
        with pytest.raises(ConfigRefused):
            unit.devices.test_alarm(body)
    assert len(unit.writes) == 1
    unit.mode = "refuse"
    with pytest.raises(ApplianceError):
        unit.devices.test_alarm({"id": "nbBeeper", "sound": 2})
    with unit.lock, pytest.raises(Stale):
        unit.devices.test_alarm({"id": "nbBeeper", "sound": 2})


def test_mask_order_is_that_of_the_appliance():
    """Seen in Advanced View: the squares in row 1 of columns 3 and 4."""
    packed = pack_mask([1 * 40 + 3, 1 * 40 + 4], 40, 30)
    data = bytes.fromhex(packed)
    assert len(data) == 150 and {n: b for n, b in enumerate(data) if b} == {11: 8, 15: 2}
    corners = [0, 39, 29 * 40, 29 * 40 + 39]
    assert unpack_mask(pack_mask(corners, 40, 30), 40, 30) == corners
    assert bytes.fromhex(pack_mask([0], 40, 30))[0] == 1
    assert bytes.fromhex(pack_mask([1199], 40, 30))[149] == 128
    everything = list(range(1200))
    assert pack_mask(everything, 40, 30) == "f" * 300
    assert unpack_mask("f" * 300, 40, 30) == everything


def test_mask_and_motion(unit):
    assert edit(unit, "camera", "nbCam", {"mask": [44, 43, 43]})["outcome"] == "confirmed"
    motion = sent(unit)["nbCameraMotionCfg"]
    assert sent(unit).keys() == {"nbCameraMotionCfg"}
    assert part(motion, "custom_sensitivity") == "7" and part(motion, "sensitivity") == "4"
    assert item(unit, "camera", "nbCam")["values"]["mask"] == [43, 44]
    edit(unit, "camera", "nbCam", {"sensitivity": 9, "mask": [44, 45]})
    said = unit.store.config_changes()[0]["wanted"]
    assert said["Ignored squares"] == "2 squares, 1 added and 1 cleared"
    edit(unit, "camera", "nbCam", {"outline": True})
    assert item(unit, "camera", "nbCam")["values"]["mask"] == [44, 45]
    for bad in ([1200], [-1], ["1"], "x", [True], list(range(1201)), None):
        with pytest.raises(ConfigRefused):
            edit(unit, "camera", "nbCam", {"mask": bad})


def test_alert_pictures_are_counted_as_the_appliance_does(unit):
    """110 with 10 of them early is what Advanced View stores for 10 s, 1 s, and 10/s."""
    assert edit(unit, "camera", "nbCam", {"before": 1})["outcome"] == "confirmed"
    capture = sent(unit)["nbCameraCaptureDef"]
    assert (part(capture, "num_pix"), part(capture, "num_pre_pix")) == ("110", "10")
    assert (part(capture, "future"), part(capture, "pan_y")) == ("5", "16")
    edit(unit, "camera", "nbCam", {"before": 0, "delay": 3000, "interval": 333})
    capture = sent(unit)["nbCameraCaptureDef"]
    assert (part(capture, "num_pix"), part(capture, "delay")) == ("30", "3000")
    assert capture.find("struct-element[@fieldid='pan_x']")[0].tag == "i32-val"


@pytest.mark.parametrize(
    "values",
    [
        {"after": 14}, {"before": 2}, {"mode": 1}, {"before": 1, "delay": 1000}, {"interval": 0},
        {"interval": 99}, {"mode": 1, "after": 2, "interval": 50}, {"after": -1}, {"after": 1801},
        {"pan_x": 336}, {"pan_x": 15}, {"pan_y": -288}, {"gamma": 256}, {"brightness": 1.5},
        {"brightness": "100"}, {"sensitivity": 0}, {"area": 16}, {"quality": 2}, {"light": 4},
        {"red": 100}, {"light": 3, "red": 255}, {"flip": 1}, {"schedule": "x"}, {"label": "%{|x%}"},
        {"max_percent": 0}, {"stamp": 2}, {"num_pix": 5}, {"after": 10**400},
    ],
)  # fmt: skip
def test_bad_camera_settings_are_never_sent(unit, values):
    with pytest.raises(ConfigRefused):
        edit(unit, "camera", "nbCam", values)
    assert not unit.writes and not unit.store.config_changes()


def test_an_appliance_with_no_time_between_pictures(unit):
    old = ET.tostring(unit.variables["nbCam"], encoding="unicode")
    after = '</struct-element><struct-element fieldid="pre_'
    zero = old.replace(f"<u32-val>100</u32-val>{after}", f"<u32-val>0</u32-val>{after}")
    assert zero != old
    unit.variables["nbCam"] = ET.fromstring(zero)
    assert edit(unit, "camera", "nbCam", {"pan_x": 32})["outcome"] == "confirmed"
    assert part(sent(unit)["nbCameraCaptureDef"], "num_pix") == "100"  # left as it was
    with pytest.raises(ConfigRefused, match="Choose one"):
        edit(unit, "camera", "nbCam", {"after": 5})
    assert edit(unit, "camera", "nbCam", {"after": 5, "interval": 1000})["outcome"] == "confirmed"


def test_lighting_sets_its_colors(unit):
    edit(unit, "camera", "nbCam", {"light": 3})
    values = item(unit, "camera", "nbCam")["values"]
    assert (values["light"], values["red"], values["blue"]) == (3, 105, 150)
    edit(unit, "camera", "nbCam", {"light": 1, "red": 7})
    values = item(unit, "camera", "nbCam")["values"]
    assert (values["red"], values["blue"]) == (7, 150)


def test_choices_of_a_port_fit_it(unit):
    assert [t["label"] for t in item(unit, "port", "nbDry")["types"]] == ["Contact", "Water"]
    assert [t["label"] for t in item(unit, "port", "nbMa")["types"]] == ["Level"]
    assert [t["label"] for t in item(unit, "port", "nbOut")["types"]] == ["Switch"]
    for varid, bad in (("nbMa", "nbDINSensorType_WET"), ("nbOut", "nbDINSensorType_WET"),
                       ("nbMa", "nbTemp"), ("nbMa", None), ("nbMa", [])):  # fmt: skip
        with pytest.raises(ConfigRefused):
            edit(unit, "port", varid, {"type": bad}, sure=True)
    assert not unit.writes


def test_connecting_something_to_an_empty_port(unit):
    made = edit(unit, "port", "nbMa", {"type": "nbDINSensorType_LEVEL", "label": "Tank"})
    assert made["outcome"] == "confirmed"
    definition = sent(unit)["nbDINSensorDef"]
    assert part(definition, "typeid") == "nbDINSensorType_LEVEL"
    assert part(definition, "class") == "4TO20MA"
    assert definition.find("struct-element[@fieldid='parms']/struct-val") is not None
    assert edit(unit, "port", "nbOut", {"type": "nbRelayOutType_sw"})["outcome"] == "confirmed"
    assert "nbRelayOutDef" in sent(unit)


@pytest.mark.parametrize("new", ["nbDINSensorType_WET", ""])
def test_replacing_a_sensor_needs_to_be_confirmed(unit, new):
    with pytest.raises(ConfigRefused, match="Confirm"):
        edit(unit, "port", "nbDry", {"type": new})
    for not_sure in (False, 1, "true", None):
        with pytest.raises(ConfigRefused, match="Confirm"):
            edit(unit, "port", "nbDry", {"type": new}, sure=not_sure)
    assert not unit.writes
    shown = edit(unit, "port", "nbDry", {"type": new}, sure=True, preview=True)
    assert shown["wanted"]["Deleted with it"] == "sensor Power (1), threshold Power is out"
    assert edit(unit, "port", "nbDry", {"type": new}, sure=True)["outcome"] == "confirmed"
    assert not {"nbPower", "nbPowerLimit"} & unit.variables.keys()
    assert item(unit, "port", "nbDry")["values"]["type"] == new


def test_a_new_name_alone_deletes_nothing(unit):
    assert edit(unit, "port", "nbDry", {"label": "Mains"})["outcome"] == "confirmed"
    assert "nbPowerLimit" in unit.variables


def test_what_would_be_deleted_must_be_what_was_shown(unit):
    version = item(unit, "port", "nbDry")["version"]
    body = {"what": "port", "id": "nbDry", "values": {"type": ""}, "sure": True}
    another = variable("nbLater", "/nbPolicyBlock", struct(x="1"), nbLabel=nls("Later"),
                       nbSensorID=ref("nbPower"))  # fmt: skip
    unit.variables["nbLater"] = ET.fromstring(another)
    with pytest.raises(Stale):
        unit.devices.save({**body, "version": version})
    later, power = unit.variables["nbLater"], unit.variables["nbPower"]
    for changed in (
        later.find("struct-val/struct-element")[0], later.find("metadata[@slotid='nbLabel']")[0],
        power.find("metadata[@slotid='nbHistoryTime']")[0],
        power.find("metadata[@slotid='nbLabel']")[0],
    ):  # fmt: skip
        version = item(unit, "port", "nbDry")["version"]
        changed.text = "7200"
        with pytest.raises(Stale):
            unit.devices.save({**body, "version": version})
    assert not unit.writes
    version = item(unit, "port", "nbDry")["version"]
    power[0].text = "1"  # only its reading
    assert unit.devices.save({**body, "version": version})["outcome"] == "confirmed"


@pytest.mark.parametrize("mode, outcome", [("refuse", "rejected"), ("drop", "unknown")])
def test_outcomes_are_honest(unit, mode, outcome):
    unit.mode = mode
    assert edit(unit, "pod", "nbBeeper", {"label": "x"})["outcome"] == outcome
    assert unit.store.config_changes()[0]["outcome"] == outcome and len(unit.writes) == 1


def test_a_change_that_does_not_show_up_is_not_confirmed(unit, monkeypatch):
    monkeypatch.setattr(unit, "write", lambda change: unit.results([("nbBeeper", "success")]))
    assert edit(unit, "pod", "nbBeeper", {"label": "x"})["outcome"] == "not confirmed"


@pytest.mark.parametrize(
    "what, varid, old, new",
    [
        ("camera", "nbCam", EMPTY, "0" * 298),
        ("camera", "nbCam", "<u32-val>100</u32-val>", "<string-val>100</string-val>"),
        ("camera", "nbCam", "<u32-val>16</u32-val>", "<u32-val>0</u32-val>"),
        ("camera", "nbCam", "<u32-val>2</u32-val>", "<u32-val>4</u32-val>"),  # lighting
        ("sensor", "nbPower", "<u32-val>28800</u32-val>", "<string-val>8 h</string-val>"),
        ("pod", "nbBeeper", "<i32-val>0</i32-val>", "<string-val>off</string-val>"),
        ("port", "nbDry", "<varid-val>nbDINSensorType_DRY</varid-val>", "<varid-val/>"),
    ],
)
def test_what_is_stored_in_an_unknown_way_cannot_be_changed(unit, what, varid, old, new):
    text = ET.tostring(unit.variables[varid], encoding="unicode")
    assert old in text
    unit.variables[varid] = ET.fromstring(text.replace(old, new))
    assert item(unit, what, varid)["problem"]
    with pytest.raises(ConfigRefused):
        unit.devices.save({"what": what, "id": varid, "version": "", "values": {"label": "x"}})
    assert not unit.writes


def test_unknown_requests(unit):
    for body in (
        {}, {"what": "x"}, {"what": ["pod"]}, {"what": "pod", "id": "nbTemp", "values": {}},
        {"what": "pod", "id": None, "values": {}}, {"what": "pod", "id": "nbPod"},
    ):  # fmt: skip
        with pytest.raises(ConfigRefused):
            unit.devices.save(body)


def test_over_https(two):  # noqa: F811
    call, fakes, units, _ = two
    routes = [f"/api/devices/{r}" for r in ("read", "save", "test")]
    fake = AlertingUnit(DEVICES)
    attic = units[1].app.devices
    attic._client = Client("127.0.0.1", fake.port, "u", "p", tls=False, timeout=5)
    attic._sleep = lambda s: None
    for route in routes:
        assert call(f"/d/attic{route}", {}, "POST", login=None)[0] == 401
        assert call(route, {}, "POST")[0] == 404  # the overview is no unit
    code, data = call("/d/attic/api/devices/read", {}, "POST")
    pod = next(p for p in data["pod"] if p["id"] == "nbBeeper")
    body = {"what": "pod", "id": "nbBeeper", "version": pod["version"], "values": {"label": "x"}}
    save = "/d/attic/api/devices/save"
    assert code == 200 and call(save, {**body, "values": {"label": ""}}, "POST")[0] == 400
    assert call(save, body, "POST")[1]["outcome"] == "confirmed"
    assert call(save, body, "POST")[0] == 409
    assert units[0].app.store.config_changes() == []  # the other unit is left alone
    writes = len(fake.writes)
    call.site.config = dataclasses.replace(call.site.config, allow_config=False)
    for route in routes:
        assert call(f"/d/attic{route}", body, "POST")[0] == 403
    assert len(fake.writes) == writes and "nbCam" in json.dumps(data)
    assert not any("xmlWrite" in r for f in fakes for r in f.requests)
    fake.close()
