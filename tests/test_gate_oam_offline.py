"""Stage 3 offline tests: T1-T5 against a fake diamond (no Mininet needed).

The fake answers each command from a tiny model: a set of down links, a dict
of lossy links, and the path r1/r4 use. That is enough to check that every
test reads the right thing and reports healthy/unhealthy correctly.
"""
from gate.oam import run_all, t2_per_hop, t3_route, t5_loss
from network.topology import HOST_B_IP, LINKS, PATHS

FAR_END = {ip_b: link for link, (_, _, _, ip_b) in LINKS.items()}


def ping_out(sent, received):
    rtt = "rtt min/avg/max/mdev = 0.1/0.2/0.3/0.0 ms\n" if received else ""
    return f"{sent} packets transmitted, {received} received\n{rtt}"


class FakeNode:
    def __init__(self, net, name):
        self.net, self.name = net, name

    def cmd(self, command):
        n = self.net
        if command.startswith("ip -br link show dev "):
            ifname = command.split()[-1]
            down = any(ifname in (f"{a}-{b}", f"{b}-{a}")
                       for l, (a, _, b, _) in LINKS.items() if l in n.down)
            flags = "<BROADCAST,MULTICAST>" if down else "<BROADCAST,MULTICAST,UP,LOWER_UP>"
            return f"{ifname}@if2  X  aa:bb:cc:dd:ee:ff {flags}\n"
        if command.startswith("ip route show"):
            p = PATHS[n.path]
            via = p["r1_via"] if self.name == "r1" else p["r4_via"]
            return f"x via {via} dev y\n"
        if command.startswith("ping"):
            parts = command.split()
            count, dst = int(parts[parts.index("-c") + 1]), parts[-1]
            # Only hostA's ping to hostB crosses a path; every other ping is one hop.
            e2e = self.name == "hostA" and dst == HOST_B_IP
            links = PATHS[n.path]["links"] if e2e else [FAR_END[dst]]
            if any(l in n.down for l in links):
                return ping_out(count, 0)
            if any(l in n.lossy for l in links):
                return ping_out(count, count // 2)
            return ping_out(count, count)
        raise AssertionError(command)


class FakeNet:
    def __init__(self, down=(), lossy=(), path="primary"):
        self.down, self.lossy, self.path = set(down), set(lossy), path

    def __getitem__(self, name):
        return FakeNode(self, name)


def passed(net):
    return [t["passed"] for t in run_all(net)]


def test_healthy_all_pass():
    assert passed(FakeNet()) == [True] * 5


def test_primary_down():
    # T1 fails (traffic on primary), T2 fails, T4 fails; T5 skips the down link.
    assert passed(FakeNet(down={"r2-r4"})) == [False, False, True, False, True]
    t2 = t2_per_hop(FakeNet(down={"r2-r4"}))["measured"]
    assert t2["primary"]["ok"] is False and t2["backup"]["ok"] is True


def test_backup_down_primary_fine():
    assert passed(FakeNet(down={"r3-r4"})) == [True, False, True, False, True]


def test_primary_lossy():
    # Reachable (T2 ok), links up (T4 ok), but T1 and T5 see the loss.
    assert passed(FakeNet(lossy={"r2-r4"})) == [False, True, True, True, False]
    assert t5_loss(FakeNet(lossy={"r2-r4"}))["measured"]["r2-r4"]["loss_pct"] == 50.0


def test_route_check_reports_backup():
    t3 = t3_route(FakeNet(path="backup"))
    assert t3["passed"] and t3["measured"] == {"r1": "backup", "r4": "backup"}


def test_result_shape():
    for t in run_all(FakeNet()):
        assert set(t) == {"id", "name", "passed", "measured", "detail", "ms"}


# ---------------------------------------------------------------- Stage 13
# Baseline gates. UdpNet wraps a fake net: the UDP probe command is answered
# by the fake's ping model (same network, same loss), responder start/stop is
# recorded, and any direct ping is recorded too, so a test can prove the udp
# gate sent no ICMP at all.
import socket  # noqa: E402
import threading  # noqa: E402

import pytest  # noqa: E402

from gate.oam import GATES, run_gate  # noqa: E402
from network import udp_echo  # noqa: E402
from network.probes import parse_ping  # noqa: E402
from network.topology import NODES  # noqa: E402


class UdpNode:
    def __init__(self, node, log):
        self.node, self.log, self.name = node, log, node.name

    def cmd(self, command):
        if "udp_echo.py serve" in command:
            self.log.append(("serve", self.name))
            return "4242\n"
        if command.startswith("kill "):
            self.log.append(("kill", self.name))
            return ""
        if "udp_echo.py probe" in command:
            self.log.append(("probe", self.name))
            return self.node.cmd("ping -q -n " + command.split(" probe ", 1)[1])
        if command.startswith("ping"):
            self.log.append(("icmp", self.name))
        return self.node.cmd(command)


class UdpNet:
    def __init__(self, net):
        self.net, self.log = net, []

    def __getitem__(self, name):
        return UdpNode(self.net[name], self.log)

    def __getattr__(self, attr):          # configLinkStatus etc. go to the fake
        return getattr(self.net, attr)


def kinds(log, kind):
    return [n for k, n in log if k == kind]


def test_gate_names():
    assert GATES == ("full", "t1", "udp")
    with pytest.raises(ValueError):
        run_gate(FakeNet(), "tcp")


def test_t1_gate_runs_only_t1():
    res = run_gate(FakeNet(down={"r2-r4"}), "t1")
    assert [r["id"] for r in res] == ["T1"] and res[0]["passed"] is False


def test_udp_gate_same_verdicts_as_ping_and_no_icmp_sent():
    for down, lossy in (((), ()), ({"r2-r4"}, ()), ((), {"r2-r4"})):
        net = UdpNet(FakeNet(down=down, lossy=lossy))
        res = run_gate(net, "udp")
        assert [r["passed"] for r in res] == passed(FakeNet(down=down, lossy=lossy))
        assert res[0]["name"] == "end-to-end udp" and res[1]["name"].startswith("per-hop udp")
        assert not kinds(net.log, "icmp")                       # every probe was UDP
        assert sorted(kinds(net.log, "serve")) == sorted(NODES)  # a responder on every node
        assert sorted(kinds(net.log, "kill")) == sorted(NODES)   # and all stopped


def test_udp_responders_stopped_even_if_a_test_crashes(monkeypatch):
    import gate.oam

    def boom(*a, **kw):
        raise RuntimeError("probe crashed")
    monkeypatch.setattr(gate.oam, "t2_per_hop", boom)
    net = UdpNet(FakeNet())
    with pytest.raises(RuntimeError):
        run_gate(net, "udp")
    assert sorted(kinds(net.log, "kill")) == sorted(NODES)


def test_responder_that_does_not_start_is_an_error_not_silent_loss():
    class Broken(UdpNet):
        def __getitem__(self, name):
            node = super().__getitem__(name)
            node.cmd = lambda c: "OSError: [Errno 98] Address already in use" \
                if "serve" in c else UdpNode.cmd(node, c)
            return node
    with pytest.raises(RuntimeError, match="did not start"):
        run_gate(Broken(FakeNet()), "udp")


def echo_server(drop_every=0):
    """A thread answering UDP echo on 127.0.0.1 (a free port); optionally drops
    every n-th datagram so the probe's loss count can be checked."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    s.settimeout(3)

    def loop():
        n = 0
        try:
            while True:
                data, addr = s.recvfrom(2048)
                n += 1
                if drop_every and n % drop_every == 0:
                    continue
                s.sendto(data, addr)
        except OSError:
            pass
    threading.Thread(target=loop, daemon=True).start()
    return s


@pytest.mark.parametrize("drop_every, received", [(0, 10), (2, 5)])
def test_udp_probe_counts_real_replies_on_localhost(capsys, drop_every, received):
    s = echo_server(drop_every)
    udp_echo.probe("127.0.0.1", count=10, interval=0.01, wait_s=0.5, port=s.getsockname()[1])
    s.close()
    r = parse_ping(capsys.readouterr().out)
    assert (r["sent"], r["received"]) == (10, received)
    assert r["loss_pct"] == 100.0 * (10 - received) / 10 and r["avg_ms"] is not None


def test_udp_probe_stops_once_every_reply_is_in(capsys):
    """No idle wait after a complete answer (ping does the same): otherwise
    the udp gate's latency would include wait_s per probe for nothing."""
    import time
    s = echo_server()
    t0 = time.monotonic()
    udp_echo.probe("127.0.0.1", count=5, interval=0.01, wait_s=2, port=s.getsockname()[1])
    took = time.monotonic() - t0
    s.close()
    assert parse_ping(capsys.readouterr().out)["received"] == 5 and took < 1


def test_udp_probe_with_nobody_listening_is_total_loss(capsys):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()                                  # the port is now closed
    udp_echo.probe("127.0.0.1", count=3, interval=0.01, wait_s=0.2, port=port)
    r = parse_ping(capsys.readouterr().out)
    assert (r["sent"], r["received"], r["loss_pct"]) == (3, 0, 100.0)
