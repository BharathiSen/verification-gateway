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
            n.pings.append(links)
            # A "cold" link loses its first probe entirely (ARP not resolved yet).
            if not e2e and links[0] in n.cold:
                n.cold.discard(links[0])
                return ping_out(count, 0)
            if any(l in n.down for l in links):
                return ping_out(count, 0)
            if any(l in n.lossy for l in links):
                return ping_out(count, count // 2)
            return ping_out(count, count)
        raise AssertionError(command)


class FakeNet:
    def __init__(self, down=(), lossy=(), path="primary", cold=()):
        self.down, self.lossy, self.path = set(down), set(lossy), path
        self.cold, self.pings = set(cold), []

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


def test_t2_retries_a_silent_hop_once():
    # Stage 12: a lossy hop whose first probe got 0/10 (cold ARP) is retried
    # and counts as reachable; the retry and the first count are logged.
    net = FakeNet(lossy={"r3-r4"}, cold={"r3-r4"})
    t2 = t2_per_hop(net)
    hop = t2["measured"]["backup"]["hops"]["r3-r4"]
    assert t2["passed"] and hop == {"received": 5, "sent": 10, "retried": True, "first_received": 0}
    assert sum(p == ["r3-r4"] for p in net.pings) == 2
    # Hops that answered at once are pinged once.
    assert sum(p == ["r1-r3"] for p in net.pings) == 1
    assert t2["measured"]["backup"]["hops"]["r1-r3"]["retried"] is False


def test_t2_down_hop_still_broken_after_retry():
    t2 = t2_per_hop(FakeNet(down={"r2-r4"}))
    hop = t2["measured"]["primary"]["hops"]["r2-r4"]
    assert not t2["passed"] and hop["retried"] and hop["received"] == 0


def test_route_check_reports_backup():
    t3 = t3_route(FakeNet(path="backup"))
    assert t3["passed"] and t3["measured"] == {"r1": "backup", "r4": "backup"}


def test_result_shape():
    for t in run_all(FakeNet()):
        assert set(t) == {"id", "name", "passed", "measured", "detail", "ms"}
