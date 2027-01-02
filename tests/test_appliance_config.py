"""Changing settings, against a fake appliance that stores them."""

import dataclasses
import json
import urllib.parse
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import pytest
from conftest import NOW, document
from test_units import two  # noqa: F401 (a fixture)

from netbotz_dashboard.appliance_config import (
    SECTIONS,
    ApplianceConfig,
    ConfigRefused,
    Stale,
)
from netbotz_dashboard.client import ApplianceError, AuthError, Client
from netbotz_dashboard.snmp import SnmpChoice
from netbotz_dashboard.store import Store


def struct(**fields):
    def value(v):
        if isinstance(v, bool):
            return f'<bool-val val="{str(v).lower()}"/>'
        return v if v.startswith("<") else f"<string-val>{v}</string-val>"

    inner = "".join(
        f'<struct-element fieldid="{k}">{value(v)}</struct-element>' for k, v in fields.items()
    )
    return f"<struct-val>{inner}</struct-val>"


class Unit:
    """Keeps settings like an appliance, including what it does with errors."""

    def __init__(self):
        self.ntp = struct(
            ntp1="192.0.2.1", enable=True, ntp3="", ntp2="", extra="keep <![CDATA[<me>]]>"
        )
        self.dns = struct(
            dns1="192.0.2.5", dns2="", dns3="", domain=".lab", ipv6dns1="2001:db8::1", ipv6domain=""
        )
        self.location = struct(LOCATION="Here", ADDRESS1="Secret Street", UNKNOWN="x")
        self.snmp = struct(
            enabled=True, read_community="<password-val/>", read_write_community="<password-val/>",
            port="<u32-val>161</u32-val>",
            snmpv3ids="<varid-list-val><varid-val>nbUser_x</varid-val></varid-list-val>",
        )  # fmt: skip
        self.secrets = {"read_community": "oldread", "read_write_community": "oldwrite"}
        self.mode, self.writes, self.reads = "ok", [], 0
        unit = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def answer(self, body, status=200):
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                unit.reads += 1
                query = urllib.parse.unquote(self.path)
                body = ""
                for name, text in (
                    ("nbNTP", unit.ntp), ("nbDNS", unit.dns), ("nbSNMPAgent", unit.snmp),
                ):  # fmt: skip
                    if f'varid="{name}"' in query:
                        body = f'<variable varid="{name}">{text}</variable>'
                if "nbBaseEnclosure" in query:
                    place = f'<metadata slotid="nbLocationData">{unit.location}</metadata>'
                    body = (
                        '<variable varid="nbBaseEnclosure"><u32-val>2</u32-val>'
                        f"{place if unit.location is not None else ''}</variable>"
                    )
                if "nbIPInterface" in query:
                    net = struct(ip="192.0.2.9", usedhcp=False)
                    body = f'<variable varid="nbIPInterface_eth0">{net}</variable>'
                self.answer(document(NOW, body))

            def do_POST(self):
                raw = self.rfile.read(int(self.headers["Content-Length"])).decode()
                change = ET.fromstring(urllib.parse.parse_qs(raw)["WRITE"][0])
                unit.writes.append(change)
                if unit.mode == "denied":
                    return self.answer(b"", 401)
                target = change.find(".//*[@varid]")
                varid, new = target.get("varid"), change.find(".//struct-val")
                if unit.mode in ("ok", "drop", "garbage"):
                    name = {"nbNTP": "ntp", "nbDNS": "dns", "nbSNMPAgent": "snmp"}.get(varid)
                    if name is None:
                        unit.location = ET.tostring(new, encoding="unicode")
                    else:
                        assert change.find("variable-update").get("mergestruct") == "yes"
                        unit.merge(name, new)
                if unit.mode == "drop":
                    self.connection.close()
                    return None
                # The format allows both a missing result and an explicit success.
                failed = ' result="success"' if varid == "nbDNS" else ""
                failed = ' result="general-error"' if unit.mode == "refuse" else failed
                result = (
                    f'<variable-write-results><variable-write-result varid="{varid}"{failed}/>'
                    '<variable-write-result op="transaction"/></variable-write-results>'
                )
                return self.answer(b"<html>" if unit.mode == "garbage" else result.encode())

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        Thread(target=self.server.serve_forever, daemon=True).start()

    def merge(self, name, new):
        """Keep what is not mentioned, and hide passwords, like the real one."""
        kept = ET.fromstring(getattr(self, name))
        for element in new:
            old = kept.find(f"struct-element[@fieldid='{element.get('fieldid')}']")
            if element[0].tag == "password-val":
                self.secrets[element.get("fieldid")] = element[0].text or ""
                continue
            old[:] = list(element)
        setattr(self, name, ET.tostring(kept, encoding="unicode"))


@pytest.fixture
def unit(tmp_path):
    fake = Unit()
    fake.store = Store(tmp_path / "h.db")
    port = fake.server.server_address[1]
    client = Client("127.0.0.1", port, "u", "p", tls=False, timeout=5)
    # What the dashboard was told, and how many writes there were at that time
    fake.changed, fake.done, fake.probes = [], [], []

    def probe(community, port):
        fake.probes.append((community, port))
        on = 'fieldid="enabled"><bool-val val="true"' in fake.snmp
        return on and community in fake.secrets.values()

    fake.config = ApplianceConfig(
        client,
        fake.store,
        probe,
        lambda *a: fake.changed.append((*a, len(fake.writes))),
        fake.done.append,
        sleep=lambda s: None,
    )
    yield fake
    fake.server.shutdown()
    fake.server.server_close()


def change(unit, name, **new):
    shown = unit.config.read()["sections"][name]
    return unit.config.save(name, shown["version"], {**shown["values"], **new})


def outcomes(unit):
    return [c["outcome"] for c in unit.store.config_changes()]


def fields(struct_element):
    return {e.get("fieldid"): e[0].text or "" for e in struct_element.iter("struct-element")}


def test_only_the_changed_field_is_sent_and_the_rest_survives(unit):
    assert change(unit, "ntp", ntp1="time.example.org") == {"outcome": "confirmed"}
    (sent,) = unit.writes
    assert fields(sent) == {"ntp1": "time.example.org"}
    variable = sent.find("variable-update/variable")
    assert variable.attrib == {
        "varid": "nbNTP", "class": "nbNTPSettings", "classpath": "/nbNTPSettings",
        "persistent": "yes",
    }  # fmt: skip
    assert fields(ET.fromstring(unit.ntp))["extra"] == "keep <me>"
    log = unit.store.config_changes()[0]
    assert (log["before"]["ntp1"], log["wanted"]["ntp1"]) == ("192.0.2.1", "time.example.org")


def test_servers_can_be_cleared(unit):
    change(unit, "dns", dns2="2001:DB8::7")
    change(unit, "dns", dns2="", domain="")
    assert fields(unit.writes[0]) == {"dns2": "2001:db8::7"}
    assert fields(unit.writes[1]) == {"dns2": "", "domain": ""}
    assert fields(ET.fromstring(unit.dns))["ipv6dns1"] == "2001:db8::1"


def test_snmp_communities_are_kept_unless_given(unit):
    shown = unit.config.read()["sections"]["snmp"]
    assert shown["restarts"] and shown["values"]["read_community"] == ""
    assert change(unit, "snmp", port="1161") == {"outcome": "confirmed"}
    assert fields(unit.writes[0]) == {"port": "1161"} and unit.probes == []
    assert unit.secrets == {"read_community": "oldread", "read_write_community": "oldwrite"}
    assert unit.changed == [(None, 1161, 0)] and unit.done == [True]


def test_a_new_community_is_tried_out(unit):
    assert change(unit, "snmp", read_community="new!read")["outcome"] == "confirmed"
    assert fields(unit.writes[0]) == {"read_community": "new!read"}
    assert unit.probes == [("new!read", 161)]
    assert unit.changed == [("new!read", 161, 0)]  # noted before anything was sent
    unit.mode = "ignore"
    assert change(unit, "snmp", read_community="lost")["outcome"] == "not confirmed"
    assert unit.changed[-1] == ("lost", 161, 1) and unit.done == [True, True]


def test_a_new_write_community_does_not_change_what_the_dashboard_uses(unit):
    assert change(unit, "snmp", read_write_community="w")["outcome"] == "confirmed"
    assert unit.changed == [(None, 161, 0)]


def test_snmp_off_and_a_new_community_together_are_refused(unit):
    with pytest.raises(ConfigRefused, match="while SNMP is on"):
        change(unit, "snmp", enabled=False, read_community="x")
    assert change(unit, "snmp", enabled=False)["outcome"] == "confirmed"
    assert change(unit, "snmp", enabled=True)["outcome"] == "confirmed"


def test_lost_answer_to_an_snmp_change_is_passed_on(unit):
    unit.mode = "drop"
    assert change(unit, "snmp", read_community="new")["outcome"] == "unknown"
    assert unit.changed == [("new", 161, 0)] and unit.done == [True]
    assert len(unit.writes) == 1


def test_refused_snmp_change_leaves_the_dashboard_alone(unit):
    unit.mode = "refuse"
    assert change(unit, "snmp", port="162")["outcome"] == "rejected"
    assert unit.done == [False]


def test_location_can_be_added_cleared_and_keeps_unknown_fields(unit):
    change(unit, "location", NOTES="a & b <c> ]]>", LOCATION="")
    sent = fields(unit.writes[0])
    assert sent == {"ADDRESS1": "Secret Street", "UNKNOWN": "x", "NOTES": "a & b <c> ]]>"}
    assert unit.writes[0].find("meta-add/metadata").get("slotid") == "nbLocationData"


@pytest.mark.parametrize(
    "name,new",
    [("ntp", {"ntp1": "bad host"}), ("ntp", {"ntp1": "999.1.1.1"}), ("ntp", {"enable": "true"}),
     ("ntp", {"ntp1": ""}), ("ntp", {"ntp1": "<x/>"}), ("dns", {"dns1": "dns.example.org"}),
     ("dns", {"dns1": 5}), ("dns", {"domain": "a b"}), ("location", {"NOTES": "a\nb"}),
     ("snmp", {"port": "0"}), ("snmp", {"port": "65536"}), ("snmp", {"port": ""}),
     ("snmp", {"read_community": "two words"}), ("snmp", {"read_community": "é"}), ("snmp", {}),
     ("location", {"NOTES": "x" * 201}), ("location", {"NEW": "x"}), ("ntp", {})],
)  # fmt: skip
def test_bad_or_empty_changes_are_never_sent(unit, name, new):
    with pytest.raises(ConfigRefused):
        change(unit, name, **new)
    assert unit.writes == [] and outcomes(unit) == []


def test_unknown_section_and_missing_fields(unit):
    for name, values in (
        ("users", {}),
        (None, {}),
        (["ntp"], {}),
        ("ntp", None),
        ("ntp", {"ntp1": "x"}),
    ):
        with pytest.raises(ConfigRefused):
            unit.config.save(name, "x", values)


def test_time_servers_can_be_turned_off_without_any(unit):
    assert change(unit, "ntp", enable=False, ntp1="")["outcome"] == "confirmed"


def test_a_page_that_is_out_of_date_is_refused_even_for_hidden_fields(unit):
    shown = unit.config.read()["sections"]["dns"]
    unit.dns = unit.dns.replace("2001:db8::1", "2001:db8::2")
    with pytest.raises(Stale):
        unit.config.save("dns", shown["version"], {**shown["values"], "dns1": "192.0.2.6"})
    assert unit.writes == []


@pytest.mark.parametrize("odd", ["<password-val/>", "<struct-val/>", "<u32-val>1</u32-val>"])
def test_a_field_of_an_unknown_kind_is_refused(unit, odd):
    unit.ntp = struct(ntp1=odd, ntp2="", ntp3="", enable=True)
    sections = unit.config.read()["sections"]
    assert "problem" in sections["ntp"] and "values" in sections["dns"]
    with pytest.raises(ConfigRefused):
        unit.config.save("ntp", "", {"ntp1": "", "ntp2": "", "ntp3": "", "enable": False})
    assert unit.writes == []


@pytest.mark.parametrize(
    "odd", ["<string-val>x</string-val>", "<password-val/>", "", struct(CITY="x") + "<null-val/>"]
)
def test_location_of_an_unknown_kind_is_refused(unit, odd):
    unit.location = odd
    assert "problem" in unit.config.read()["sections"]["location"]
    empty = dict.fromkeys((f.key for f in SECTIONS["location"].fields), "")
    with pytest.raises(ConfigRefused):
        unit.config.save("location", "", {**empty, "CITY": "y"})
    assert unit.writes == []


def test_location_that_was_never_set_can_be_created(unit):
    unit.location = None
    assert change(unit, "location", CITY="y") == {"outcome": "confirmed"}
    assert fields(unit.writes[0]) == {"CITY": "y"}


def test_missing_setting(unit):
    unit.ntp = ""
    assert "does not have" in unit.config.read()["sections"]["ntp"]["problem"]


@pytest.mark.parametrize(
    "mode,outcome",
    [
        ("refuse", "rejected"),
        ("drop", "unknown"),
        ("garbage", "unknown"),
        ("ignore", "not confirmed"),
    ],
)
def test_every_outcome_is_honest_logged_and_sent_only_once(unit, mode, outcome):
    unit.mode = mode
    assert change(unit, "dns", dns1="192.0.2.6") == {"outcome": outcome}
    assert len(unit.writes) == 1 and outcomes(unit) == [outcome]


def test_rejected_login_is_not_sent_again(unit):
    unit.mode = "denied"
    with pytest.raises(AuthError):
        change(unit, "dns", dns1="192.0.2.6")
    with pytest.raises(AuthError):
        unit.config.read()
    assert len(unit.writes) == 1 and outcomes(unit) == ["not sent"]


def test_nothing_is_sent_if_it_cannot_be_logged(unit, monkeypatch):
    def broken(*args):
        raise OSError("disk full")

    monkeypatch.setattr(unit.store, "begin_config_change", broken)
    with pytest.raises(OSError):
        change(unit, "dns", dns1="192.0.2.6")
    assert unit.writes == []


def test_a_crash_after_sending_leaves_an_unknown_outcome(unit, monkeypatch):
    def broken(*args):
        raise OSError("disk full")

    monkeypatch.setattr(unit.store, "end_config_change", broken)
    assert change(unit, "dns", dns1="192.0.2.6") == {"outcome": "confirmed"}
    assert outcomes(unit) == ["unknown"]


def test_unreachable_appliance(unit):
    unit.server.shutdown()
    unit.server.server_close()
    with pytest.raises(ApplianceError):
        unit.config.read()


def test_over_https(two):  # noqa: F811
    call, fakes, units, _ = two
    read, save = "/d/attic/api/config/read", "/d/attic/api/config/save"
    assert call("/d/attic/api/status")[1]["config"] is True
    assert call(read, {}, "POST", login=None)[0] == 401
    assert call(save, {}, "POST", login=None)[0] == 401
    assert call("/api/config/read", {}, "POST")[0] == 404  # the overview is no unit
    assert call(read)[0] == 404
    units[1].app.store.end_config_change(
        units[1].app.store.begin_config_change(NOW, "location", '{"CITY": "Springfield"}', "{}"),
        "confirmed", None,
    )  # fmt: skip
    code, data = call(read, {}, "POST")
    assert code == 200 and "problem" in data["sections"]["ntp"]
    assert "Springfield" in json.dumps(data) and "read_community" in data["known"]
    assert "Springfield" not in json.dumps(call("/d/attic/api/status")[1])
    bad = {"section": "ntp", "version": "", "values": {"a": 1}}
    assert call(save, bad, "POST")[0] == 400
    call.site.config = dataclasses.replace(call.site.config, allow_config=False)
    assert call("/d/attic/api/status")[1]["config"] is False
    assert call(read, {}, "POST")[0] == 403 and call(save, bad, "POST")[0] == 403
    assert not any("xmlWrite" in r for f in fakes for r in f.requests)


def test_dashboard_uses_new_snmp_settings_once_they_work(two, monkeypatch):  # noqa: F811
    _, _, units, _ = two
    main, attic = units[0].app, units[1].app
    working = {("first", 161)}

    def changed(community, port):
        attic.snmp.expect(community, port)
        attic._snmp_done(True)

    monkeypatch.setattr(attic.snmp, "_probe", lambda c, p: (c, p) in working)
    assert attic.collector.network is None
    changed("first", 161)  # starts reading although .env had none
    reader = attic.collector.network
    assert reader is not None and main.collector.network is None
    changed(None, 161)
    assert attic.collector.network is reader  # nothing new, so no interruption

    changed("second", 1161)  # the unit restarts, or never did it
    assert (attic.snmp.community, attic.snmp.port) == ("first", 161)
    assert attic.collector.network is reader
    after_restart = SnmpChoice(attic.store, "", 161, lambda c, p: False)
    assert after_restart.pending == ("second", 1161)

    reader.status = {"ok": False, "error": "no answer"}
    attic.collector._settle_network(10**9)
    assert attic.snmp.port == 161
    working.add(("second", 1161))
    attic.collector._settle_network(10**9 + 1000)  # not yet due again
    assert attic.snmp.port == 161
    attic.collector._settle_network(10**9 + 31_000)
    assert (attic.snmp.community, attic.snmp.port) == ("second", 1161)
    assert attic.collector.network is not reader and attic.snmp.pending is None
    again = SnmpChoice(attic.store, "", 161, lambda c, p: False)
    assert (again.community, again.port) == ("second", 1161)
    edited = SnmpChoice(attic.store, "from env", 161, lambda c, p: False)
    assert (edited.community, edited.port, edited.pending) == ("from env", 161, None)


def test_pending_snmp_settings_are_not_lost(two, monkeypatch):  # noqa: F811
    store = two[2][1].app.store
    working = {("old", 161)}

    def start():
        return SnmpChoice(store, "old", 161, lambda c, p: (c, p) in working)

    choice = start()
    choice.expect("new", 161)  # the dashboard stops here, right after sending
    choice = start()
    assert choice.pending == ("new", 161) and not choice.settle()
    choice.expect(None, 161)  # only the write community, or on and off
    assert choice.pending == ("new", 161)
    choice.expect(None, 1161)
    assert choice.pending == ("new", 1161)
    choice.expect("other", 99)
    choice.forget()  # the unit refused that one
    assert choice.pending == ("new", 1161)
    working.add(("new", 1161))
    choice = start()
    assert choice.settle() and (choice.community, choice.port) == ("new", 1161)
    choice.expect("old", 161)
    assert choice.settle() and start().community == "old"
