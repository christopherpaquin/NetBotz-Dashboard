from __future__ import annotations

import hashlib
import socket
import ssl
import subprocess
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

NOW = 1_800_000_000_000
JPEG = b"\xff\xd8\xff\xe0fake"


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def document(now: int, body: str) -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<!DOCTYPE variable-set PUBLIC "-//NetBotz Inc//nbData 0.1/EN" "/nbData.dtd">'
        f'<variable-set privset="nbPrivSet_admin" timestamp="{now}" now="{now}">{body}'
        "</variable-set>"
    ).encode()


def motion(samples, varid="nbOwlEnc_0_CMOT") -> str:
    """Newest first, as the appliance sends them."""
    values = "".join(f'<u32-val utc-msec="{t}">{v}</u32-val>' for t, v in reversed(samples))
    return (
        f'<variable varid="{varid}" classpath="/nbSensor/nbStateSensor/nbBoolSensor/nbCamMotSnr">'
        f"<u32-list-val>{values}</u32-list-val>"
        '<metadata slotid="nbLabel" isclassdef="yes">'
        '<nls-string-val raw="x">Camera Motion</nls-string-val></metadata>'
        '<metadata slotid="nbEncID"><varid-val>nbOwlEnc_0</varid-val></metadata>'
        '<metadata slotid="nbEnum"><nls-string-list-val>'
        '<nls-string-val raw="a">No Motion</nls-string-val>'
        '<nls-string-val raw="b">Motion Detected</nls-string-val>'
        "</nls-string-list-val></metadata></variable>"
    )


def temperature(samples) -> str:
    values = "".join(
        f'<double-val utc-msec="{t}" isnull="yes"/>'
        if v is None
        else f'<double-val utc-msec="{t}">{v:.6f}</double-val>'
        for t, v in reversed(samples)
    )
    return (
        '<variable varid="nbTemp" classpath="/nbSensor/nbNumSensor/nbTempSensor/nbAlinkTempSensor">'
        f"<double-list-val>{values}</double-list-val>"
        '<metadata slotid="nbLabel"><nls-string-val raw="x">Temperature</nls-string-val></metadata>'
        '<metadata slotid="nbUnitsID"><varid-val>nbUnits_DegC</varid-val></metadata></variable>'
    )


ALERTING = (
    '<variable varid="nbSensorSet_Alerting" classpath="/nbSensorSet"><varid-list-val>'
    "<varid-val>nbTemp</varid-val></varid-list-val></variable>"
)
CAMERA = (
    '<variable varid="nbOwlEnc_0_CAMERA" classpath="/nbCamera/nbMdgCamera"><struct-val/>'
    '<metadata slotid="nbLabel"><nls-string-val raw=""></nls-string-val></metadata>'
    '<metadata slotid="nbEncID"><varid-val>nbOwlEnc_0</varid-val></metadata>'
    '<metadata slotid="nbCameraModeRes"><string-list-val><string-val>640x480</string-val>'
    "<string-val>160x120</string-val></string-list-val></metadata></variable>"
    '<variable varid="nbOwlEnc_0" classpath="/nbEnclosure/nbUSBEnclosure/nbOwlEnc">'
    '<u32-val>2</u32-val><metadata slotid="nbLabel">'
    '<nls-string-val raw="x">Camera Pod</nls-string-val></metadata></variable>'
)


def action(varid, cls):
    return (
        f'<variable varid="{varid}" classpath="/nbAlertAction"><metadata slotid="nbLabel">'
        f'<nls-string-val raw="x">{varid} label</nls-string-val></metadata>'
        f'<metadata slotid="nbAlertActionCls"><varid-val>{cls}</varid-val></metadata></variable>'
    )


ACTIONS = action("beep", "nbAlertActCls_nbPlayAudioAlert") + action(
    "mail", "nbAlertActCls_nbSendEmail"
)
PRODUCT = (
    '<variable varid="nbBaseEnclosure" classpath="/nbEnclosure"><metadata slotid="nbProductData">'
    '<struct-val><struct-element fieldid="model"><string-val>NBRK0450</string-val></struct-element>'
    '<struct-element fieldid="fullmodel"><string-val>Rack Monitor 450</string-val></struct-element>'
    '<struct-element fieldid="appversion"><string-val>V4_6_4_20190208_1407</string-val>'
    "</struct-element></struct-val></metadata></variable>"
)


@pytest.fixture(scope="session")
def cert(tmp_path_factory):
    folder = tmp_path_factory.mktemp("tls")
    crt, key = folder / "c.crt", folder / "c.key"
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
         "-nodes", "-days", "2", "-subj", "/CN=test", "-keyout", key, "-out", crt],
        check=True, capture_output=True, timeout=30,
    )  # fmt: skip
    return crt, key


class Appliance:
    """A fake NetBotz that records what it is asked."""

    def __init__(self, crt, key):
        self.requests: list[str] = []
        self.status = 200
        self.body = document(NOW, "")
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                outer.requests.append(urllib.parse.unquote(self.path))
                body = JPEG if self.path.startswith("/images/") else outer.body
                if "nbCameraModeRes" in self.path:
                    body = document(NOW, CAMERA)
                elif "nbAlertActionCls" in self.path:
                    body = document(NOW, ACTIONS)
                elif "nbProductData" in self.path:
                    body = document(NOW, PRODUCT)
                self.send_response(outer.status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(crt, key)
        self.server.socket = context.wrap_socket(self.server.socket, server_side=True)
        self.port = self.server.server_address[1]
        der = ssl.PEM_cert_to_DER_cert(crt.read_text())
        self.fingerprint = hashlib.sha256(der).hexdigest()
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def appliance(cert):
    fake = Appliance(*cert)
    yield fake
    fake.server.shutdown()
    fake.server.server_close()
