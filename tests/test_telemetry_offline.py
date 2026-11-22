"""Stage 2 offline tests: telemetry against a fake network (no Mininet needed)."""
from network.topology import LINKS, link_intfs
from telemetry.state import collect_state, digest, relevant_fields, route_path, take_snapshot

PING_OK = "5 packets transmitted, 5 received, 0% packet loss\nrtt min/avg/max/mdev = 0.1/0.2/0.3/0.0 ms\n"
PING_DEAD = "5 packets transmitted, 0 received, +5 errors, 100% packet loss\n"


class FakeNode:
    def __init__(self, net, name):
        self.net, self.name = net, name

    def cmd(self, command):
        if command.startswith("ip -br link show dev "):
            ifname = command.split()[-1]
            if ifname in self.net.down_intfs:
                return f"{ifname}@if2  DOWN  aa:bb:cc:dd:ee:ff <BROADCAST,MULTICAST>\n"
            # State column lags at startup (seen live): it may still say DOWN
            # while the flags already show UP,LOWER_UP. Simulate that here.
            col = "DOWN" if self.net.lagging else "UP"
            return f"{ifname}@if2  {col}  aa:bb:cc:dd:ee:ff <BROADCAST,MULTICAST,UP,LOWER_UP>\n"
        if command.startswith("ip route show"):
            return self.net.routes[self.name]
        if command.startswith("ping"):
            return PING_DEAD if self.net.down_intfs else PING_OK
        raise AssertionError(f"unexpected command: {command}")


class FakeNet:
    def __init__(self, lagging=False):
        self.down_intfs = set()
        self.lagging = lagging
        self.routes = {"r1": "10.0.2.0/24 via 10.1.12.2 dev r1-r2\n",
                       "r4": "10.0.1.0/24 via 10.1.24.2 dev r4-r2\n"}

    def __getitem__(self, name):
        return FakeNode(self, name)

    def take_down(self, link):
        self.down_intfs |= {i for _, i in link_intfs(link)}


def test_healthy_state():
    s = collect_state(FakeNet(), ping_count=5)
    assert all(v["up"] for v in s["links"].values())
    assert set(s["links"]) == set(LINKS)
    assert s["routes"]["r1"]["path"] == "primary" and s["routes"]["r4"]["path"] == "primary"
    assert s["end_to_end"]["loss_pct"] == 0.0


def test_links_up_even_when_state_column_lags():
    # Regression for the live Stage 2 failure: digest must not depend on timing.
    lag = take_snapshot(collect_state(FakeNet(lagging=True)))
    settled = take_snapshot(collect_state(FakeNet()))
    assert all(v["up"] for v in lag["state"]["links"].values())
    assert lag["digest"] == settled["digest"]


def test_link_down_changes_state_and_digest():
    net = FakeNet()
    healthy = take_snapshot(collect_state(net))
    net.take_down("r2-r4")
    broken = take_snapshot(collect_state(net))
    assert broken["state"]["links"]["r2-r4"]["up"] is False
    assert broken["state"]["end_to_end"]["loss_pct"] == 100.0
    assert healthy["digest"] != broken["digest"]


def test_digest_ignores_latency_and_timestamp():
    a = collect_state(FakeNet())
    b = dict(a, timestamp="later", end_to_end=dict(a["end_to_end"], avg_ms=9.9))
    assert digest(relevant_fields(a)) == digest(relevant_fields(b))


def test_digest_on_subset_ignores_other_links():
    net = FakeNet()
    before = collect_state(net)
    net.take_down("r2-r4")
    after = collect_state(net)
    backup = ["r1-r3", "r3-r4"]
    assert digest(relevant_fields(before, backup)) == digest(relevant_fields(after, backup))


def test_route_path_names():
    assert route_path("10.0.2.0/24 via 10.1.13.3 dev r1-r3", "r1") == "backup"
    assert route_path("10.0.2.0/24 via 10.9.9.9 dev x", "r1") == "unknown"
    assert route_path("", "r1") == "none"
