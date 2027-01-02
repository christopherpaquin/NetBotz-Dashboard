"""Every setting on the page must have an explanation."""

import re
from pathlib import Path

from netbotz_dashboard.appliance_alerting import ACTIONS, EXTRAS, THRESHOLDS
from netbotz_dashboard.appliance_config import SECTIONS
from netbotz_dashboard.appliance_devices import WORDS
from netbotz_dashboard.appliance_reports import WORDS as REPORT_WORDS

STATIC = Path(__file__).parent.parent / "netbotz_dashboard" / "static"
HELP = dict(re.findall(r'^  "([^"]+)": "([^"]*)"', (STATIC / "help.js").read_text(), re.M))

# What a Rack Monitor 450 describes for the kinds that can be changed here
FIELDS = {
    "threshold": "enabled min max duration incsize decsize timewin within error notify profile"
    " rtndelay sched sev cameras user_url user_resp_desc manual_rtn",
    "action": "notify incerrornotify nortn minhdrs picseqexp sms_subj sms_body max_len dual_fmt"
    " target community portnum inform_uid authpwd authproto encproto encpwd url_0 url_uid_0"
    " url_passwd_0 url_1 url_uid_1 url_passwd_1 cust_url_0 cust_url_1 secopt inc_xmlalert dopost"
    " userarg units hostname_0 userid_0 password_0 path_0 fname_0 hostname_1 userid_1 password_1"
    " path_1 fname_1 custom_txt output volume customclip customcliprtn switchid switchval"
    " switchvalrtn",
}


def test_everything_is_explained():
    wanted = {f"{what}.{name}" for what, names in FIELDS.items() for name in names.split()}
    wanted |= {f"kind.{name}" for name in ACTIONS | THRESHOLDS}
    wanted |= {f"action.{name}" for name in EXTRAS}
    wanted |= {f"config.{n}.{f.key}" for n, s in SECTIONS.items() for f in s.fields}
    wanted |= set(re.findall(r'data-help="([^"]+)"', (STATIC / "index.html").read_text()))
    wanted |= {f"device.{name}" for name in (*WORDS, "alarms")}
    wanted |= {f"report.{re.sub(r'_[01]$', '', name)}" for name in REPORT_WORDS}
    groups = "threshold|action|profile|step|mail|edit|messages|alerts|live|device"
    for name in ("alerting.js", "app.js", "alerts.js"):
        wanted |= set(re.findall(rf'"((?:{groups})\.[a-z_]+)"', (STATIC / name).read_text()))
    # Made from "threshold" or "action" in the page's code
    wanted |= {f"{w}.{n}" for w in ("threshold", "action") for n in ("name", "type")}
    assert wanted - HELP.keys() == set()
    assert HELP.keys() - wanted == set()  # nothing left over from a setting that is gone


def test_every_setting_of_the_page_has_a_mark():
    """Each label in the page that holds a control names its explanation."""
    page = (STATIC / "index.html").read_text()
    labels = re.findall(r"<label([^>]*)>[^<]*<(?:input|select)", page)
    assert len(labels) > 10
    assert [x for x in labels if "data-help" not in x] == []


def test_explanations_are_short_sentences():
    for key, text in HELP.items():
        assert 15 < len(text) < 300 and text[0].isupper() and text.rstrip()[-1] in ".", key
