"""The appliance's own alerts, its periodic reports, and the export of history."""

import base64
import csv
import dataclasses
import io
import json
import socket
import ssl
import xml.etree.ElementTree as ET
from threading import Lock

import pytest
from alerting_unit import WORLD, AlertingUnit, nls, ref, struct, u32, variable
from test_units import two  # noqa: F401 (a fixture)

from netbotz_dashboard.appliance_alerts import ApplianceAlerts
from netbotz_dashboard.appliance_change import ALWAYS
from netbotz_dashboard.appliance_config import ConfigRefused, Stale
from netbotz_dashboard.appliance_reports import ApplianceReports
from netbotz_dashboard.client import ApplianceError, Client
from netbotz_dashboard.export import Series, table
from netbotz_dashboard.store import Store

AHEAD = 5000  # the appliance's clock, in milliseconds
NOW = 1_800_000_000_000
JPEG, PNG = b"\xff\xd8\xff\xe0one", b"\x89PNG\r\n\x1a\ngraph"
WORD = "hunter2"  # never to be seen in the log


def ms(value):
    return f"<utc-msec-val>{value}</utc-msec-val>"


def alert(varid, started, over=False, **more):
    about = f"<nls-string-list-val>{nls('It is too hot.')}</nls-string-list-val>"
    text = struct(severity="warn", errortype=ref("nbErrorType_hot"), starttime=ms(started),
                  manual_resolve=False, future="keep me", **more)  # fmt: skip
    return variable(varid, "/nbErrorCond/nbSensorErrorCond", text, nbLabel=nls("Hot"),
                    nbDescription=about, nbErrorResolved=over, nbSensorID=ref("nbTemp"),
                    nbEncID=ref("nbPod"))  # fmt: skip


def files(varid, kind, count, **more):
    return variable(varid, f"/nbFileSet/{kind}", struct(numfiles=u32(count), **more),
                    nbErrorCondID=ref("nbErrorCond_1"), nbLabel=nls("10 seconds"))  # fmt: skip


SERVER = {"userid": "", "password": "<password-val/>"}
PLACES = {f"{k}_{n}": v for n in (0, 1) for k, v in SERVER.items()}
REPORT = {"enable": False, "schedule": ALWAYS, "interval": u32(86400), "incpix": True,
          "sensorprio": 30}  # fmt: skip
DRAWN = {"graphprio": -1, "graphtime": u32(3600)}
ALERTS = (
    *WORLD,
    variable("nbErrorType_hot", "/nbErrorType", struct(abbrev="HOT"), nbLabel=nls("Too High")),
    variable("nbTestErrorCond", "/", struct(severity="err"), nbLabel=nls("Test")),
    alert("nbErrorCond_2", NOW - 9000, True, resolvetime=ms(NOW - 1000), manual_resolve_uid="bob",
          manual_resolve_note="fan"),
    alert("nbErrorCond_1", NOW - 60000),
    files("nbFileSet_1", "nbJPEGSeqFileSet", 2, capturetime_0=ms(NOW), capturetime_1=ms(NOW + 100)),
    files("nbFileSet_2", "nbGraphFileSet", 1),
    files("nbFileSet_3", "nbAudioFileSet", 1),
    variable("nbPeriodicEmail", "/nbPeriodicReport/nbPeriodicReportEmail", struct(
        **REPORT, **DRAWN, targets="<string-list-val/>", locale="<string-list-val/>", future="x"),
        nbLabel=nls("E-mail report")),
    variable("nbPeriodicFTP", "/nbPeriodicReport/nbPeriodicReportFTP", struct(
        **REPORT, **DRAWN, **PLACES, hostname_0="", hostname_1="", path_0="a", path_1="a",
        fname_0="b", fname_1="b", incmaps=False), nbLabel=nls("FTP report")),
    variable("nbPeriodicHTTP", "/nbPeriodicReport/nbPeriodicReportHTTP", struct(
        **REPORT, **PLACES, url_0="", url_1="", secopt=u32(0)), nbLabel=nls("HTTP report")),
)  # fmt: skip


@pytest.fixture
def unit(tmp_path):
    fake = AlertingUnit(ALERTS, NOW + AHEAD)
    fake.jpeg, fake.captured = JPEG, {"nbFileSet_2": PNG}
    fake.store, fake.time = Store(tmp_path / "h.db"), 0.0
    client = Client("127.0.0.1", fake.port, "u", "p", tls=False, timeout=5)
    own = {"now_ms": lambda: NOW, "sleep": lambda s: None}
    fake.alerts = ApplianceAlerts(client, fake.store, Lock(), clock=lambda: fake.time, **own)
    fake.reports = ApplianceReports(client, fake.store, Lock(), **own)
    yield fake
    fake.close()


def raw(unit, varid):
    return ET.tostring(unit.variables[varid], encoding="unicode")


def log_text(unit):
    return json.dumps(unit.store.config_changes())


# ---- Alerts ----


def test_alerts_in_real_time_with_their_files(unit):
    now, over = unit.alerts.read()["alerts"]
    assert (now["id"], now["resolved"], over["resolved"]) == ("nbErrorCond_1", False, True)
    assert now["started"] == NOW - 60000 - AHEAD and now["ended"] is None
    assert (now["text"], now["kind"]) == ("It is too hot.", "Too High")
    assert (now["sensor"], now["pod"], now["severity"]) == ("Temperature", "Pod", "warn")
    assert over["ended"] == NOW - 1000 - AHEAD and (over["by"], over["note"]) == ("bob", "fan")
    assert [(f["id"], f["graph"], f["count"]) for f in now["files"]] == [
        ("nbFileSet_1", False, 2), ("nbFileSet_2", True, 1),
    ]  # fmt: skip
    assert now["files"][0]["times"] == [NOW - AHEAD, NOW + 100 - AHEAD] and over["files"] == []


def test_pictures(unit):
    assert unit.alerts.picture("nbFileSet_1", 1) == (JPEG, "image/jpeg")
    assert unit.alerts.picture("nbFileSet_2", 0) == (PNG, "image/png")
    assert unit.captures[0] == "/capture/nbFileSet_1/file1.jpg"
    before = len(unit.captures)
    for name, number in (("nbFileSet_1", 2), ("nbFileSet_1", -1), ("nbFileSet_9", 0),
                         ("../nbFileSet_1", 0), ("nbTemp", 0), ("", 0)):  # fmt: skip
        with pytest.raises(LookupError):
            unit.alerts.picture(name, number)
    assert len(unit.captures) == before
    unit.captured["nbFileSet_1"] = b"<html>no</html>"
    with pytest.raises(ApplianceError):
        unit.alerts.picture("nbFileSet_1", 0)


def test_a_picture_that_is_gone_is_noticed(unit):
    unit.alerts.picture("nbFileSet_1", 0)
    del unit.variables["nbFileSet_1"]
    unit.time = 61
    with pytest.raises(LookupError):
        unit.alerts.picture("nbFileSet_1", 0)


def resolve(unit, varid="nbErrorCond_1", who="me", **more):
    shown = next(a for a in unit.alerts.read()["alerts"] if a["id"] == varid)
    return unit.alerts.resolve({"id": varid, "version": shown["version"], **more}, who)


def test_resolving(unit):
    assert resolve(unit, note=" new  fan ")["outcome"] == "confirmed"
    assert 'persistent="no"' in unit.writes[0] and "keep me" in raw(unit, "nbErrorCond_1")
    shown = next(a for a in unit.alerts.read()["alerts"] if a["id"] == "nbErrorCond_1")
    assert shown["resolved"] and (shown["by"], shown["note"]) == ("me", "new fan")
    assert unit.store.config_changes()[0]["wanted"] == {"Resolved": "yes", "Comment": "new fan"}
    with pytest.raises(Stale, match="already over"):
        resolve(unit)
    assert len(unit.writes) == 1


def test_a_new_reading_does_not_get_in_the_way_of_resolving(unit):
    shown = unit.alerts.read()["alerts"][0]
    label = unit.variables["nbErrorCond_1"].find("metadata[@slotid='nbLabel']")[0]
    label.text = "Hotter"
    done = unit.alerts.resolve({"id": shown["id"], "version": shown["version"]}, "me")
    assert done["outcome"] == "confirmed"


def test_what_cannot_be_resolved(unit):
    for body in (
        {"id": "nbTemp", "version": "x"}, {"id": "nbTestErrorCond"}, {"id": None}, {},
        {"id": "nbErrorCond_1", "version": "old"}, {"id": "nbErrorCond_1", "note": "x" * 501},
        {"id": "nbErrorCond_1", "note": 5}, {"id": "nbErrorCond_1", "note": "a\x00b"},
    ):  # fmt: skip
        with pytest.raises(ConfigRefused):
            unit.alerts.resolve(body, "me")
    assert not unit.writes


def test_clearing(unit):
    shown = {a["id"]: a["cleared"] for a in unit.alerts.read()["alerts"]}
    assert shown == {"nbErrorCond_1": False, "nbErrorCond_2": False}
    for bad in (["nbErrorCond_1"], ["nbErrorCond_2", "nbGone"], [5], [["x"]]):
        with pytest.raises(Stale):  # one still lasts, and others do not exist
            unit.alerts.clear({"ids": bad})
    for bad in ({}, {"ids": []}, {"ids": "nbErrorCond_2"}, {"ids": ["x"] * 501}):
        with pytest.raises(ConfigRefused):
            unit.alerts.clear(bad)
    unit.alerts.clear({"ids": ["nbErrorCond_2"]})
    assert [a["cleared"] for a in unit.alerts.read()["alerts"]] == [False, True]
    unit.alerts.clear({"ids": ["nbErrorCond_2"], "back": True})
    assert [a["cleared"] for a in unit.alerts.read()["alerts"]] == [False, False]
    assert not unit.writes  # nothing changes in the appliance


def test_the_list_of_cleared_alerts_does_not_grow_forever(unit):
    unit.store.set_cleared(["old"], NOW - 31 * 86_400_000)
    unit.store.set_cleared(["new"], NOW)
    assert unit.store.cleared() == {"new"}


# ---- Reports ----


def report(unit, varid):
    return next(r for r in unit.reports.read()["reports"] if r["id"] == varid)


def edit(unit, varid, values, **more):
    body = {"id": varid, "version": report(unit, varid)["version"], "values": values, **more}
    return unit.reports.save(body)


def test_email_report(unit):
    values = {"enable": True, "addresses": ["a@example.com"], "minutes": 90, "graphs": 20,
              "graph_hours": 2, "maps": True}  # fmt: skip
    assert edit(unit, "nbPeriodicEmail", values)["outcome"] == "confirmed"
    text = raw(unit, "nbPeriodicEmail")
    for part in ("<u32-val>5400</u32-val>", "<u32-val>7200</u32-val>", "<i32-val>20</i32-val>",
                 "incmaps", '"future"'):  # fmt: skip
        assert part in text
    assert "incpix" not in unit.writes[0]  # only what changed is sent
    edit(unit, "nbPeriodicEmail", {"addresses": ["b@example.com", "a@example.com"]})
    sent = ET.fromstring(unit.writes[1])
    languages = sent.find(".//struct-element[@fieldid='locale']/string-list-val")
    assert [e.text for e in languages] == ["en_US", "en_US"]
    shown = edit(unit, "nbPeriodicEmail", {"minutes": 60}, preview=True)
    assert shown == {"before": {"Every": "90 minutes"}, "wanted": {"Every": "60 minutes"}}


def test_a_report_needs_somewhere_to_go(unit):
    for varid, good in (("nbPeriodicEmail", {"addresses": ["a@example.com"]}),
                        ("nbPeriodicFTP", {"hostname_0": "192.0.2.1"}),
                        ("nbPeriodicHTTP", {"url_0": "https://example.com/x"})):  # fmt: skip
        with pytest.raises(ConfigRefused):
            edit(unit, varid, {"enable": True})
        assert edit(unit, varid, {"enable": True, **good})["outcome"] == "confirmed"
        with pytest.raises(ConfigRefused):
            edit(unit, varid, {next(iter(good)): [] if "addresses" in good else ""})


def test_an_email_report_needs_a_mail_server(unit):
    host = unit.variables["nbSMTP"].find(".//struct-element[@fieldid='hostname']")[0]
    host.text = ""
    assert unit.reports.read()["mail"] is False
    with pytest.raises(ConfigRefused, match="mail server"):
        edit(unit, "nbPeriodicEmail", {"enable": True, "addresses": ["a@example.com"]})


def test_passwords_of_reports(unit):
    edit(unit, "nbPeriodicFTP", {"hostname_0": "192.0.2.1", "password_0": ""})
    assert unit.secrets == []
    done = edit(unit, "nbPeriodicFTP", {"password_1": WORD})
    assert done["outcome"] == "password not checked" and unit.secrets == [WORD]
    assert WORD not in log_text(unit) and WORD not in json.dumps(unit.reports.read())


@pytest.mark.parametrize(
    "varid, values",
    [
        ("nbPeriodicEmail", {"addresses": ["a b"]}), ("nbPeriodicEmail", {"addresses": ["nobody"]}),
        ("nbPeriodicEmail", {"addresses": "a@b.c"}), ("nbPeriodicEmail", {"addresses": [5]}),
        ("nbPeriodicEmail", {"minutes": 0}), ("nbPeriodicEmail", {"minutes": 1.5}),
        ("nbPeriodicEmail", {"graphs": 5}), ("nbPeriodicEmail", {"graph_hours": 5}),
        ("nbPeriodicEmail", {"sensors": -1}), ("nbPeriodicEmail", {"sensors": "10"}),
        ("nbPeriodicEmail", {"schedule": "x"}), ("nbPeriodicEmail", {"hostname_0": "x"}),
        ("nbPeriodicFTP", {"hostname_0": "a b"}), ("nbPeriodicFTP", {"path_0": "a\nb"}),
        ("nbPeriodicFTP", {"enable": 1}), ("nbPeriodicHTTP", {"url_0": "ftp://x"}),
        ("nbPeriodicHTTP", {"security": 3}), ("nbPeriodicHTTP", {"graphs": 10}),
        ("nbPeriodicHTTP", {}), ("nbPeriodicHTTP", None),
    ],
)  # fmt: skip
def test_bad_report_settings_are_never_sent(unit, varid, values):
    with pytest.raises(ConfigRefused):
        edit(unit, varid, values)
    assert not unit.writes


def test_trying_a_report(unit):
    off = report(unit, "nbPeriodicHTTP")["version"]
    with pytest.raises(ConfigRefused, match="Turn the report on"):
        unit.reports.test({"id": "nbPeriodicHTTP", "version": off})
    edit(unit, "nbPeriodicHTTP", {"enable": True, "url_0": "http://example.com"})
    with pytest.raises(Stale):  # someone changed where it goes
        unit.reports.test({"id": "nbPeriodicHTTP", "version": off})
    good = {"id": "nbPeriodicHTTP", "version": report(unit, "nbPeriodicHTTP")["version"]}
    with unit.reports._lock, pytest.raises(Stale):
        unit.reports.test(good)
    unit.reports.test(good)
    assert unit.tests == ["/testperiodic?ACT_ID=nbPeriodicHTTP"]
    for bad in ({"id": "nbTrap"}, {"id": ["x"]}, {}):
        with pytest.raises(ConfigRefused):
            unit.reports.test(bad)
    assert len(unit.tests) == 1


def test_an_outdated_or_odd_report(unit):
    version = report(unit, "nbPeriodicFTP")["version"]
    edit(unit, "nbPeriodicFTP", {"minutes": 5})
    with pytest.raises(Stale):
        unit.reports.save({"id": "nbPeriodicFTP", "version": version, "values": {"minutes": 6}})
    text = raw(unit, "nbPeriodicFTP").replace(
        "<u32-val>300</u32-val>", "<string-val>5</string-val>"
    )
    unit.variables["nbPeriodicFTP"] = ET.fromstring(text)
    assert report(unit, "nbPeriodicFTP")["problem"]
    with pytest.raises(ConfigRefused):
        unit.reports.save({"id": "nbPeriodicFTP", "version": "", "values": {"minutes": 6}})


# ---- Export ----


@pytest.fixture
def store(tmp_path):
    found = Store(tmp_path / "e.db")
    with found._lock, found._db:
        rows = [("t", 1000 * n, 20 + n / 10) for n in range(25)]
        rows += [("t", 30_000, None), ("d", 500, 1), ("d", 9000, 0), ("d", 9500, 7)]
        found._db.executemany("INSERT INTO sample VALUES (?,?,?)", rows)
    return found


TEMPERATURE = {"id": "t", "label": "=Temp, inside", "unit": "DegC", "states": []}
DOOR = {"id": "d", "label": "Door", "unit": "", "states": ["Open", "Closed"]}


def rows_of(parts, delimiter=","):
    text = b"".join(parts).decode("utf-8-sig")
    return list(csv.reader(io.StringIO(text), delimiter=delimiter))


def test_batches_are_the_same_as_reading_at_once(store):
    for start, end in ((0, 40_000), (5500, 12_000), (24_000, 24_000), (50_000, 60_000)):
        for size in (1, 7, 5000):
            parts = store.batches("t", start, end, size)
            assert [row for part in parts for row in part] == store.raw("t", start, end)


def test_new_readings_can_be_saved_during_a_slow_export(store):
    parts = store.batches("t", 0, 40_000, 10)
    next(parts)
    assert store._lock.acquire(timeout=1)
    store._lock.release()


def test_export(store):
    series = [Series("Office", store, TEMPERATURE), Series("Attic", store, DOOR)]
    head, *rows = rows_of(table(series, 8000, 31_000, "comma", "America/New_York", True))
    assert head == ["time (America/New_York)", "netbotz", "sensor", "value", "measure", "sensor id"]
    first = ["1969-12-31 19:00:08", "Office", "'=Temp, inside", "69.26", "°F", "t"]
    assert rows[0][1:] == ["Office", "'=Temp, inside", "69.26", "°F", "t"]  # in force before
    assert rows[1] == first or rows[0] == first
    assert [r[3] for r in rows if r[2] == "Door"] == ["Closed", "Open", "7"]
    assert next(r for r in rows if r[3] == "")[0] == "1969-12-31 19:00:30"  # unplugged
    plain = rows_of(table(series[:1], 8000, 9000, "tab", "ms", False), "\t")
    assert plain[-1][0] == "9000" and plain[-1][3:5] == ["20.9", "°C"]


@pytest.mark.parametrize(
    "count, separator, zone",
    [(0, "comma", "utc"), (201, "comma", "utc"), (1, "|", "utc"), (1, "comma", "Nowhere/X"),
     (1, "comma", "../../etc/passwd"), (1, "comma", "/etc/localtime"), (1, "comma", "")],
)  # fmt: skip
def test_bad_exports_fail_before_anything_is_sent(store, count, separator, zone):
    with pytest.raises(ValueError):
        table([Series("x", store, DOOR)] * count, 0, 10, separator, zone, False)


# ---- Over HTTPS ----


def test_over_https(two):  # noqa: F811
    call, fakes, units, _ = two
    fake = AlertingUnit(ALERTS, NOW)
    fake.jpeg = JPEG
    client = Client("127.0.0.1", fake.port, "u", "p", tls=False, timeout=5)
    for part in (units[1].app.native_alerts, units[1].app.reports):
        part._client, part._sleep = client, lambda s: None
    read, file = "/api/netbotz-alerts", "/alert-file/nbFileSet_1/0"
    posts = [
        "/api/netbotz-alerts/resolve",
        *(f"/api/reports/{r}" for r in ("read", "save", "test")),
    ]
    for path in (read, file):
        assert call(f"/d/attic{path}", login=None)[0] == 401
        assert call(path)[0] == 404  # the overview is no unit
    for path in posts:
        assert call(f"/d/attic{path}", {}, "POST", login=None)[0] == 401
        assert call(path, {}, "POST")[0] == 404
    code, data = call(f"/d/attic{read}")
    assert code == 200 and data["alerts"][0]["id"] == "nbErrorCond_1"
    assert call(f"/d/attic{file}") == (200, JPEG)
    for bad in ("nbFileSet_1/2", "nbFileSet_1/x", "nbFileSet_9/0", "../config/0", "nbTemp/0"):
        assert call(f"/d/attic/alert-file/{bad}")[0] == 404
    clear = "/d/attic/api/netbotz-alerts/clear"
    assert call(clear, {"ids": ["nbErrorCond_2"]}, "POST", login=None)[0] == 401
    assert call(clear, {"ids": ["nbErrorCond_1"]}, "POST")[0] == 409
    assert call(clear, {}, "POST")[0] == 400
    assert call(clear, {"ids": ["nbErrorCond_2"]}, "POST")[0] == 200
    body = {"id": "nbErrorCond_1", "version": data["alerts"][0]["version"], "note": "ok"}
    call.site.config = dataclasses.replace(call.site.config, allow_config=False)
    for path in posts:
        assert call(f"/d/attic{path}", body, "POST")[0] == 403
    assert call(f"/d/attic{read}")[0] == 200 and not fake.writes  # looking is still fine
    call.site.config = dataclasses.replace(call.site.config, allow_config=True)
    assert call(f"/d/attic{posts[0]}", body, "POST")[1]["outcome"] == "confirmed"
    assert call(f"/d/attic{posts[0]}", body, "POST")[0] == 409
    assert "<string-val>me</string-val>" in fake.writes[0]  # the login that did it
    assert call("/d/attic/api/reports/read", {}, "POST")[0] == 200
    assert units[0].app.store.config_changes() == []
    assert not any("xmlWrite" in r for f in fakes for r in f.requests)
    fake.close()


def test_export_of_several_units(two):  # noqa: F811
    call, _, units, _ = two
    url = "/api/export-all.csv?sensor=nbTemp@main&sensor=nbTemp@attic&zone=utc&start=1&end="
    end = units[0].app.collector._now()
    url = url.replace("start=1", f"start={end - 60_000}") + str(end)
    code, data = call(url)
    rows = rows_of([data])
    assert code == 200 and {r[1] for r in rows[1:]} >= {"Attic"} and len({r[1] for r in rows}) == 3
    assert {r[3] for r in rows[1:]} == {"20.0", "30.0"}
    assert call(url, login=None)[0] == 401
    for bad in (url.replace("nbTemp@attic", "nbNone@attic"), url.replace("@attic", "@cellar")):
        assert call(bad)[0] == 404
    assert call(url + "&separator=x")[0] == 400
    assert call(url.split("sensor=")[0] + "start=1")[0] == 400


def test_a_download_ends_properly(two):  # noqa: F811
    """Without a goodbye from TLS, a browser takes the file for cut off."""
    call, _, units, _ = two
    end = units[0].app.collector._now()
    config = call.site.config
    context = ssl._create_unverified_context()
    context.options &= ~getattr(ssl, "OP_IGNORE_UNEXPECTED_EOF", 0)
    plain = socket.create_connection(("127.0.0.1", config.listen_port), 10)
    with context.wrap_socket(plain, suppress_ragged_eofs=False) as secure:
        login = base64.b64encode(b"me:pw").decode()
        path = f"/d/main/api/export-all.csv?sensor=nbTemp&start={end - 60_000}&end={end}"
        secure.sendall(f"GET {path} HTTP/1.0\r\nAuthorization: Basic {login}\r\n\r\n".encode())
        data = b""
        while part := secure.recv(4096):  # raises SSLEOFError if it just stops
            data += part
    assert data.startswith(b"HTTP/1.0 200") and b"nbTemp" in data
