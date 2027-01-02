"""A fake appliance that keeps variables and carries out changes to them."""

import copy
import re
import urllib.parse
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread


def val(value):
    if isinstance(value, bool):
        return f'<bool-val val="{str(value).lower()}"/>'
    if isinstance(value, dict):
        return struct(**value)
    if isinstance(value, float):
        return f"<double-val>{value:.6f}</double-val>"
    if isinstance(value, int):
        return f"<i32-val>{value}</i32-val>"
    return value if value.startswith("<") else f"<string-val>{value}</string-val>"


def u32(value):
    return f"<u32-val>{value}</u32-val>"


def ref(varid):
    return f"<varid-val>{varid}</varid-val>"


def nls(text):
    return f'<nls-string-val raw="{text}">{text}</nls-string-val>'


def enum(*labels):
    return f"<nls-string-list-val>{''.join(map(nls, labels))}</nls-string-list-val>"


def struct(**fields):
    inner = "".join(
        f'<struct-element fieldid="{k}">{val(v)}</struct-element>' for k, v in fields.items()
    )
    return f"<struct-val>{inner}</struct-val>"


def variable(varid, path, value, **slots):
    details = "".join(f'<metadata slotid="{k}">{val(v)}</metadata>' for k, v in slots.items())
    return f'<variable varid="{varid}" classpath="{path}">{value}{details}</variable>'


def parms(*pairs):
    return {f"parm_{n}": {"id": k, "setting": v} for n, (k, v) in enumerate(pairs)}


def described(*fields):
    """Parameters of a kind: (id, type, default, extras)"""
    return {
        f"parm_{n}": {"id": i, "type": t, "default": d, "label": nls(i.title()), **extra}
        for n, (i, t, d, extra) in enumerate(fields)
    }


COMMON = (
    ("sev", "i32", 2, {"enum": enum("Info", "Warning", "Error"), "min_val": 0, "max_val": 2}),
    ("sched", "string", "0 0 0 0 0 0 0", {"subtype": "timesched"}),
    ("notify", "string", "", {"subtype": "notifytable"}),
    ("locale", "string", "", {"subtype": "localelist"}),
    ("profile", "string", "nbAlertProfile_default", {"subtype": "singlesel:nbAlertProfile"}),
    ("cameras", "string", "", {"subtype": "multisel:nbCamera"}),
)
ON = ("enabled", "bool", True, {})
FROM = {"range_from_input": "input"}
THRESHOLD = "/nbPolicyClass/nbSimpleThreshPolicyClass"


def kind(name, needs, *fields):
    source = {"id": "input", "class_req": needs}
    text = struct(inp_0=source, **described(ON, *fields, *COMMON))
    return variable(f"nbPlcyCls_nb{name}Thresh", THRESHOLD, text, nbLabel=nls(name))


def action_kind(name, pictures, *fields):
    text = struct(canincpix=pictures, canincgraph=pictures, **described(*fields))
    return variable(f"nbAlertActCls_nb{name}", "/nbAlertActionClass", text, nbLabel=nls(name))


def threshold(varid, name, sensor, label, *pairs):
    cls = f"nbPlcyCls_nb{name}Thresh"
    source = {"id": "input", "variable_id": ref(sensor)}
    text = struct(**{"class": ref(cls)}, inp_0=source, **parms(*pairs))
    return variable(varid, "/nbPolicyBlock", text, nbLabel=nls(label), nbPolicyBlockCls=ref(cls))


def action(varid, name, label, *pairs):
    cls = f"nbAlertActCls_nb{name}"
    severities = "<string-list-val><string-val>err</string-val></string-list-val>"
    top = {"class": ref(cls), "sevlist": severities, "sched": "0 0 0 0 0 0 0"}
    text = struct(**top, incpix=u32(10), incgraph=False, **parms(*pairs))
    return variable(varid, "/nbAlertAction", text, nbLabel=nls(label), nbAlertActionCls=ref(cls))


def step(label, *actions, **more):
    listed = "".join(map(ref, actions))
    return {
        "label": nls(label), "Tstart": u32(10), "Tperiod": u32(120), "Nrepeats": u32(3),
        "actlist": f"<varid-list-val>{listed}</varid-list-val>", "enab_sched": "0 0 0 0 0 0 0",
        "isdefault": False, "cappix": u32(1), "capgraph": u32(1), "capmap": u32(1), **more,
    }  # fmt: skip


def profile(varid, label, *steps, **more):
    text = struct(**{f"sched_{n}": s for n, s in enumerate(steps)}, **more)
    return variable(varid, "/nbAlertProfile", text, nbLabel=nls(label), nbOther="kept")


SERVER = {"hostname": "192.0.2.25", "port": u32(25), "user": "me", "usessl": u32(0)}
NUMBER = "/nbSensor/nbNumSensor"
WORLD = (
    variable("nbPod", "/nbEnclosure", u32(2), nbLabel=nls("Pod"),
             nbEncUnplugProfile=ref("nbAlertProfile_unplug")),
    variable("nbTemp", f"{NUMBER}/nbTempSensor", val(21.0), nbLabel=nls("Temperature"),
             nbUnitsID=ref("nbUnits_DegC"), nbMinVal=0.0, nbMaxVal=85.0, nbEncID=ref("nbPod")),
    variable("nbDoor", "/nbSensor/nbStateSensor/nbDoorSensor", u32(1), nbLabel=nls("Door"),
             nbEnum=enum("Open", "Closed"), nbEncID=ref("nbPod")),
    variable("nbCam_1", "/nbCamera", u32(1), nbEncID=ref("nbPod")),
    variable("nbCam_2", "/nbCamera", u32(1), nbLabel=nls("Second")),
    kind("Range", "nbNumSensor", ("min", "double", 0.0, FROM), ("max", "double", 0.0, FROM)),
    kind("IncRate", "nbNumSensor", ("incsize", "double", 1.0, {**FROM, "subtype": "rate"}),
         ("timewin", "double", 60.0, {"min_val": 60.0, "max_val": 7200.0})),
    kind("StateMatch", "nbStateSensor", ("error", "i32", 0, FROM)),
    kind("StateMatchDoorSequence", "nbAlinkRADoorSensor", ("error", "i32", 0, FROM)),
    action_kind("SendEmail", True, ("notify", "string", "", {"subtype": "notifytable"}),
                ("locale", "string", "", {"subtype": "localelist"})),
    action_kind("SendFTPAlert", True, ("hostname_0", "string", "", {"subtype": "hostname"}),
                ("password_0", "password", "<password-val/>", {})),
    action_kind("SendSNMPV1Trap", False, ("target", "string", "", {"subtype": "hostname"}),
                ("community", "string", "public", {}),
                ("portnum", "i32", 162, {"min_val": 1, "max_val": 65535})),
    action_kind("SetBeaconSwitch", False,
                ("switchid", "string", "", {"subtype": "singlesel:nbBeacon"})),
    action_kind("SendRpduShutdownV1", False, ("host", "string", "", {})),
    threshold("nbHigh", "Range", "nbTemp", "High", ("sched", "0 0 0 0 0 0 0"),
              ("min", 9.444466), ("max", 25.55559), ("enabled", True), ("odd", "keep me")),
    threshold("nbOpen", "StateMatch", "nbDoor", "Default", ("error", 0), ("enabled", False)),
    threshold("nbForced", "StateMatchDoorSequence", "nbDoor", "Forced", ("error", 0)),
    action("nbMail", "SendEmail", "Mail", ("notify", "a@example.com,b@example.com"),
           ("locale", "en_US,de_DE")),
    action("nbFtp", "SendFTPAlert", "FTP", ("hostname_0", "192.0.2.1"),
           ("password_0", "<password-val/>")),
    action("nbTrap", "SendSNMPV1Trap", "Trap", ("target", "192.0.2.2"), ("community", "secret1")),
    action("nbLight", "SetBeaconSwitch", "Beacon", ("switchid", "nbGone")),
    action("nbPdu", "SendRpduShutdownV1", "Cut the power", ("host", "192.0.2.3")),
    profile("nbAlertProfile_default", "Usual", step("First", "nbMail"), step("Second", "nbPdu"),
            future="keep me too"),
    profile("nbAlertProfile_unplug", "Unplugged", step("One", "nbMail")),
    profile("nbAlertProfile_free", "Unused"),
    variable("nbSMTP", "/nbSMTPSettings", struct(
        **{"from": "netbotz@example.com"}, mail_0={**SERVER, "password": "<password-val/>"},
        mail_1={"hostname": "", "port": u32(4294967295), "user": "", "usessl": u32(1)})),
)  # fmt: skip


def merge(old, new):
    """What mergestruct="yes" does in a real one, at every depth."""
    for element in new:
        have = old.find(f"struct-element[@fieldid='{element.get('fieldid')}']")
        if have is None:
            old.append(copy.deepcopy(element))
        elif have[0].tag == element[0].tag == "struct-val":
            merge(have[0], element[0])
        else:
            have[:] = [copy.deepcopy(element[0])]


class AlertingUnit:
    def __init__(self, world=WORLD, now=1_800_000_000_000):
        self.variables = {}
        for text in world:
            element = ET.fromstring(text) if isinstance(text, str) else text
            self.variables[element.get("varid")] = element
        self.now, self.mode = now, "ok"
        self.writes, self.tests, self.secrets, self.jpeg = [], [], [], b""
        self.captures, self.captured = [], {}
        self.streams = self.left = 0
        self.film = lambda: iter(())
        unit = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def answer(self, body):
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                path = urllib.parse.unquote(self.path)
                if path.startswith("/images/") and unit.jpeg:
                    return self.answer(unit.jpeg)
                if path.startswith("/imgstreams/"):
                    return self.stream()
                if path.startswith("/capture/"):
                    unit.captures.append(path)
                    return self.answer(unit.captured.get(path.split("/")[2], unit.jpeg))
                if "QUERY=" not in path:
                    unit.tests.append(path)
                    return self.answer(b"OK")
                return self.answer(unit.query(path.split("QUERY=")[1]))

            def stream(self):
                self.send_response(200)
                kind = "multipart/x-mixed-replace;boundary=NetBotzBoundary"
                self.send_header("Content-Type", kind)
                self.end_headers()
                unit.streams += 1
                try:
                    for picture in unit.film():
                        head = b"--NetBotzBoundary\r\nContent-type: image/jpeg\r\n\r\n"
                        self.wfile.write(head + picture + b"\r\n")
                    self.wfile.write(b"--NetBotzBoundary--")
                except OSError:
                    unit.left += 1

            def do_POST(self):
                raw = self.rfile.read(int(self.headers["Content-Length"])).decode()
                text = urllib.parse.parse_qs(raw)["WRITE"][0]
                unit.writes.append(text)
                if unit.mode == "refuse":
                    return self.answer(unit.results([("nbX", "general-error")]))
                answer = unit.write(ET.fromstring(text))
                if unit.mode == "drop":
                    self.connection.close()
                    return None
                return self.answer(answer)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        Thread(target=self.server.serve_forever, daemon=True).start()

    def query(self, text):
        names = re.findall(r'type-class-query class="([^"]*)"', text)
        ids = re.findall(r'id-query varid="([^"]*)"', text)
        found = [
            ET.tostring(v, encoding="unicode") for k, v in self.variables.items()
            if k in ids or any(n in v.get("classpath", "").split("/") for n in names)
        ]  # fmt: skip
        return f'<variable-set now="{self.now}">{"".join(found)}</variable-set>'.encode()

    def results(self, done):
        inner = "".join(f'<variable-write-result varid="{v}" result="{r}"/>' for v, r in done)
        last = '<variable-write-result op="transaction"/>'
        return f"<variable-write-results>{inner}{last}</variable-write-results>".encode()

    def write(self, change):
        done = []
        for part in change:
            target = part if part.get("varid") else part[0]
            varid, have = target.get("varid"), self.variables.get(target.get("varid"))
            self.hide(part)
            if part.tag == "variable-add" and (have is None or part.get("updateifexists")):
                # Like a real one: class and persistent are not reported back
                new = ET.Element("variable", varid=varid, classpath=target.get("classpath"))
                new.extend(copy.deepcopy(list(target)))
                self.variables[varid] = new
            elif part.tag == "variable-update" and have is not None:
                assert part.get("mergestruct") == "yes"
                merge(have.find("struct-val"), target.find("struct-val"))
                self.end_alert(have)
            elif part.tag == "meta-add" and have is not None:
                for detail in part:
                    old = have.find(f"metadata[@slotid='{detail.get('slotid')}']")
                    if old is not None:
                        have.remove(old)
                    have.append(copy.deepcopy(detail))
                self.plug(varid, part)
            elif part.tag == "meta-delete" and have is not None:
                old = have.find(f"metadata[@slotid='{part.get('slotid')}']")
                if old is None or part.get("type") != "struct":
                    return self.results([(varid, "does-not-exist")])
                have.remove(old)
                self.plug(varid, part)
            elif part.tag == "variable-delete" and have is not None:
                del self.variables[varid]
            else:
                return self.results([(varid, "general-error")])
            done.append((varid, "success"))
        return self.results(done)

    def end_alert(self, alert):
        """Marked as resolved by someone, an alert is over at once."""
        mark = alert.find("struct-val/struct-element[@fieldid='manual_resolve']/bool-val")
        if mark is None or mark.get("val") != "true":
            return
        alert.find("metadata[@slotid='nbErrorResolved']")[0].set("val", "true")
        ended = struct(resolvetime=f"<utc-msec-val>{self.now}</utc-msec-val>")
        merge(alert.find("struct-val"), ET.fromstring(ended))

    def plug(self, port, part):
        """A new definition of a port deletes the sensor that was in it, along with
        its thresholds, and makes a new one."""
        slots = [part.get("slotid"), *(d.get("slotid") for d in part)]
        if "nbDINSensorDef" not in slots:
            return
        gone = {
            k for k, v in self.variables.items()
            if (e := v.find("metadata[@slotid='nbPortID']/*")) is not None and e.text == port
        }  # fmt: skip
        gone |= {
            k for k, v in self.variables.items()
            if (e := v.find("metadata[@slotid='nbSensorID']/*")) is not None and e.text in gone
        }  # fmt: skip
        for varid in gone:
            del self.variables[varid]
        if part.tag == "meta-add":
            text = variable(f"{port}_new", "/nbSensor/nbStateSensor", u32(0), nbPortID=ref(port),
                            nbLabel=nls("New sensor"), nbHistoryTime=u32(28800))  # fmt: skip
            self.variables[f"{port}_new"] = ET.fromstring(text)

    def hide(self, part):
        for element in part.iter("password-val"):
            self.secrets.append(element.text or "")
            element.text = None

    def close(self):
        self.server.shutdown()
        self.server.server_close()
