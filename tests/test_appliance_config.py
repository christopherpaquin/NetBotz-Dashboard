"""Changing settings, against a fake appliance that stores them."""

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
    AdminDenied,
    AdminGate,
    ApplianceConfig,
    ConfigRefused,
    Stale,
)
from netbotz_dashboard.client import ApplianceError, AuthError, Client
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
                for name, text in (("nbNTP", unit.ntp), ("nbDNS", unit.dns)):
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
                text = ET.tostring(new, encoding="unicode")
                if unit.mode in ("ok", "drop", "garbage"):
                    name = {"nbNTP": "ntp", "nbDNS": "dns"}.get(varid, "location")
                    setattr(unit, name, text)
                if unit.mode == "drop":
                    self.connection.close()
                    return None
                failed = ' result="general-error"' if unit.mode == "refuse" else ""
                result = (
                    f'<variable-write-results><variable-write-result varid="{varid}"{failed}/>'
                    '<variable-write-result op="transaction"/></variable-write-results>'
                )
                return self.answer(b"<html>" if unit.mode == "garbage" else result.encode())

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def unit(tmp_path):
    fake = Unit()
    fake.store = Store(tmp_path / "h.db")
    port = fake.server.server_address[1]
    client = Client("127.0.0.1", port, "u", "p", tls=False, timeout=5)
    fake.config = ApplianceConfig(client, fake.store, sleep=lambda s: None)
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


def test_a_change_is_confirmed_and_everything_else_is_sent_back_unchanged(unit):
    assert change(unit, "ntp", ntp1="time.example.org") == {"outcome": "confirmed"}
    (sent,) = unit.writes
    assert fields(sent) == {
        "ntp1": "time.example.org", "enable": "", "ntp3": "", "ntp2": "", "extra": "keep <me>",
    }  # fmt: skip
    assert sent.find(".//bool-val").get("val") == "true"
    variable = sent.find("variable-add/variable")
    assert variable.attrib == {
        "varid": "nbNTP", "class": "nbNTPSettings", "classpath": "/nbNTPSettings",
        "persistent": "yes",
    }  # fmt: skip
    log = unit.store.config_changes()[0]
    assert (log["before"]["ntp1"], log["wanted"]["ntp1"]) == ("192.0.2.1", "time.example.org")


def test_hidden_dns_fields_survive_and_servers_can_be_cleared(unit):
    change(unit, "dns", dns2="2001:DB8::7")
    change(unit, "dns", dns2="", domain="")
    sent = fields(unit.writes[-1])
    assert fields(unit.writes[0])["dns2"] == "2001:db8::7"
    assert sent["ipv6dns1"] == "2001:db8::1" and sent["dns2"] == "" and sent["domain"] == ""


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


@pytest.mark.parametrize(
    "extra", ["<password-val></password-val>", "<struct-val/>", "<u32-val>1</u32-val>"]
)
def test_settings_of_an_unknown_kind_are_refused(unit, extra):
    unit.ntp = struct(ntp1="", ntp2="", ntp3="", enable=True, secret=extra)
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


def test_gate():
    now = [0.0]
    gate = AdminGate("correct horse", clock=lambda: now[0])
    gate.check("correct horse")
    for wrong in ("", None, 5, "correct horsE", "\ud800"):
        with pytest.raises(AdminDenied, match="Wrong"):
            gate.check(wrong)
    with pytest.raises(AdminDenied, match="Too many") as caught:
        gate.check("correct horse")
    assert caught.value.status == 429
    now[0] = 301
    gate.check("correct horse")
    with pytest.raises(AdminDenied, match="turned off"):
        AdminGate("").check("")


def test_over_https(two):  # noqa: F811
    call, fakes, units, _ = two
    good = "correct horse"

    def form(given, **more):
        return {**more, "password": given}

    read, save = "/d/attic/api/config/read", "/d/attic/api/config/save"
    site_gate = AdminGate(good)
    assert call(read, form("x"), "POST")[0] == 403  # off unless set
    call.site.gate = site_gate
    assert call("/d/attic/api/status")[1]["config"] is True
    assert call(read, form(good), "POST", login=None)[0] == 401
    assert call(read, form("pw"), "POST")[0] == 403
    assert call(save, {"section": "ntp", "values": {}}, "POST")[0] == 403
    assert call("/api/config/read", form(good), "POST")[0] == 404
    assert call(read)[0] == 404  # never a GET, which could end up in logs
    code, data = call(read, form(good), "POST")
    assert code == 200 and "problem" in data["sections"]["ntp"]
    bad = form(good, section="ntp", version="", values={"a": 1})
    assert call(save, bad, "POST")[0] == 400
    units[1].app.store.end_config_change(
        units[1].app.store.begin_config_change(NOW, "location", '{"CITY": "Springfield"}', "{}"),
        "confirmed", None,
    )  # fmt: skip
    assert "Springfield" in json.dumps(call(read, form(good), "POST")[1])
    assert "Springfield" not in json.dumps(call("/d/attic/api/status")[1])
    for _ in range(3):
        call(read, form("wrong"), "POST")
    assert call(read, form(good), "POST")[0] == 429
    assert not any("xmlWrite" in r for f in fakes for r in f.requests)
