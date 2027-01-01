import socket

import pytest

from netbotz_dashboard import snmp
from netbotz_dashboard.snmp import NetworkMonitor, Snmp, SnmpError, _encode_oid, _integer, _tlv


def answer(number, pairs, status=0):
    binds = b"".join(_tlv(0x30, _encode_oid(o) + v) for o, v in pairs)
    pdu = _tlv(snmp.RESPONSE, _integer(number) + _integer(status) + _integer(0) + _tlv(0x30, binds))
    return _tlv(0x30, _integer(0) + _tlv(4, b"c") + pdu)


def test_request_matches_known_bytes():
    # Checked against the packet that net-snmp's snmpget sends.
    packet = snmp.request(0, "public", snmp.GET, 1, ["1.3.6.1.2.1.1.3.0"])
    assert packet.hex() == (
        "302602010004067075626c6963a019020101020100020100300e300c06082b060102010103000500"
    )


def test_large_oid_parts_and_values_survive():
    oid = "1.3.6.1.4.1.5528.4294967295"
    data = answer(7, [(oid, _tlv(0x41, b"\x00\xff\xff\xff\xff")), ("1.3.6", _tlv(4, b"x" * 300))])
    assert snmp.parse(data, 7) == {oid: 2**32 - 1, "1.3.6": b"x" * 300}


@pytest.mark.parametrize("data", [b"", b"\x30", b"\x30\x84\xff\xff\xff\xff", b"\x00" * 40])
def test_garbage_is_an_error(data):
    with pytest.raises(SnmpError):
        snmp.parse(data, 1)


def test_wrong_number_and_error_status_are_refused():
    good = answer(7, [("1.3.6", _integer(1))])
    with pytest.raises(SnmpError):
        snmp.parse(good, 8)
    with pytest.raises(SnmpError):
        snmp.parse(answer(7, [("1.3.6", _integer(1))], status=2), 7)


def test_silence_times_out():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as quiet:
        quiet.bind(("127.0.0.1", 0))
        with pytest.raises(SnmpError, match="no SNMP answer"):
            Snmp("127.0.0.1", quiet.getsockname()[1], "c", 1, timeout=0.2).get(snmp.UPTIME)


class FakeSnmp:
    def __init__(self):
        self.uptime, self.rx, self.tx, self.down = 1000, 0, 0, False

    def column(self, oid):
        return {"1": b"lo", "3": b"eth0"}

    def get(self, *oids):
        if self.down:
            raise SnmpError("down")
        values = {snmp.UPTIME: self.uptime, snmp.IF_SPEED: 100_000_000, snmp.IF_OPER: 1}
        values.update({snmp.IF_IN: self.rx, snmp.IF_OUT: self.tx})
        return {o: values.get(o.removesuffix(".3") if o != snmp.UPTIME else o, 0) for o in oids}


@pytest.fixture
def net():
    clock = [0.0]
    fake = FakeSnmp()
    return clock, fake, NetworkMonitor(fake, clock=lambda: clock[0])


def run(net, seconds, rx_per_refresh, refresh=15, step=3):
    """Poll like the collector does, with counters that refresh in steps."""
    clock, fake, monitor = net
    found = []
    for _ in range(seconds // step):
        clock[0] += step
        fake.uptime += step * 100
        if clock[0] % refresh == 0:
            fake.rx = (fake.rx + rx_per_refresh) % 2**32
        found += [s.samples[0][1] for s in monitor.poll(int(clock[0] * 1000)) if "rec" in s.id]
    return found


def test_steady_traffic_gives_a_steady_rate_despite_slow_counters(net):
    rates = run(net, 300, 15_000)
    assert len(rates) >= 8 and all(r == 8000 for r in rates)


def test_counter_wrap(net):
    net[1].rx = 2**32 - 20_000
    assert all(r == 8000 for r in run(net, 120, 15_000))


def test_restart_and_silence_are_gaps_not_spikes(net):
    clock, fake, monitor = net
    run(net, 90, 15_000)
    fake.uptime, fake.rx = 0, 0
    after = run(net, 120, 15_000)
    assert after[0] is None and set(after[1:]) == {8000}
    fake.down = True
    assert run(net, 30, 0) == [None]
    assert monitor.status["ok"] is False
    fake.down = False
    assert set(run(net, 120, 15_000)) == {8000}


def test_stopped_traffic_becomes_zero_once_and_resumes(net):
    run(net, 90, 15_000)
    assert run(net, 180, 0) == [0]
    after = run(net, 120, 15_000)
    assert after and all(0 < r <= 8000 for r in after) and after[-1] == 8000


def test_idle_link_returns_to_zero_after_outage_and_after_restart(net):
    fake = net[1]
    run(net, 90, 15_000)
    assert run(net, 120, 0) == [0]
    fake.down = True
    assert run(net, 30, 0) == [None]
    fake.down = False
    assert run(net, 120, 0) == [0]
    fake.uptime = 0
    assert run(net, 120, 0) == [None, 0]
