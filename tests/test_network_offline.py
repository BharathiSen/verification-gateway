"""Stage 1 offline tests: topology tables and ping parsing (no Mininet needed)."""
from network.probes import parse_ping
from network.topology import FIXED_ROUTES, LINKS, NODES, PATHS, intf, link_intfs


def test_interface_names_fit_linux_limit():
    # Linux interface names are at most 15 characters.
    for link in LINKS:
        for _, ifname in link_intfs(link):
            assert len(ifname) <= 15


def test_link_endpoints_share_a_subnet():
    for a, ip_a, b, ip_b in LINKS.values():
        assert a in NODES and b in NODES
        assert ip_a.rsplit(".", 1)[0] == ip_b.rsplit(".", 1)[0]


def test_path_next_hops_are_neighbours():
    # r1's next hop must be on a link of that path, and the same for r4.
    ips = {ip: node for a, ip_a, b, ip_b in LINKS.values() for node, ip in ((a, ip_a), (b, ip_b))}
    for p in PATHS.values():
        assert all(link in LINKS for link in p["links"])
        assert ips[p["r1_via"]] in ("r2", "r3")
        assert ips[p["r4_via"]] in ("r2", "r3")


def test_middle_routers_know_both_host_subnets():
    for r in ("r2", "r3"):
        assert len(FIXED_ROUTES[r]) == 2


def test_intf_name():
    assert intf("r1", "r2") == "r1-r2"


HEALTHY = """PING 10.0.2.10 (10.0.2.10) 56(84) bytes of data.

--- 10.0.2.10 ping statistics ---
5 packets transmitted, 5 received, 0% packet loss, time 815ms
rtt min/avg/max/mdev = 0.051/0.083/0.140/0.031 ms
"""

UNREACHABLE = """PING 10.0.2.10 (10.0.2.10) 56(84) bytes of data.

--- 10.0.2.10 ping statistics ---
5 packets transmitted, 0 received, +5 errors, 100% packet loss, time 812ms
"""

PARTIAL = """--- 10.0.2.10 ping statistics ---
50 packets transmitted, 24 received, 52% packet loss, time 9800ms
rtt min/avg/max/mdev = 0.040/0.090/0.200/0.030 ms
"""


def test_parse_healthy():
    r = parse_ping(HEALTHY)
    assert (r["sent"], r["received"], r["loss_pct"], r["avg_ms"]) == (5, 5, 0.0, 0.083)


def test_parse_unreachable_with_errors():
    r = parse_ping(UNREACHABLE)
    assert r["loss_pct"] == 100.0 and r["avg_ms"] is None


def test_parse_partial_loss():
    assert parse_ping(PARTIAL)["loss_pct"] == 52.0


def test_parse_garbage_is_total_loss_with_error():
    r = parse_ping("connect: Network is unreachable")
    assert r["loss_pct"] == 100.0 and "unreachable" in r["error"]


# ---------------------------------------------------------------- Stage 11: topologies
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from topology_data import (HOST_A_NET, HOST_B_NET, TOPOLOGIES, path_decision_routers,
                           path_routes, resolve_path)

ROOT = Path(__file__).resolve().parent.parent


def _owner(topo):
    """ip -> (node, link name)."""
    return {ip: (n, link) for link, (a, ia, b, ib) in topo["LINKS"].items()
            for n, ip in ((a, ia), (b, ib))}


def _walk(topo, tables, start, dest):
    """Follow next hops from `start` until the destination subnet is local.
    Returns the links crossed; fails on a missing route or a loop."""
    here, crossed, seen = start, [], set()
    owner = _owner(topo)
    local = {HOST_B_NET: topo["EGRESS"], HOST_A_NET: topo["INGRESS"]}[dest]
    while here != local:
        assert here not in seen, f"loop at {here}"
        seen.add(here)
        via = tables[here].get(dest)
        assert via, f"{here} has no route to {dest}"
        here, link = owner[via]
        crossed.append(link)
    return crossed


def _tables(topo):
    t = {r: {} for r in topo["ROUTERS"]}
    for r, lines in topo["FIXED_ROUTES"].items():
        for line in lines:
            if r in t:
                dest, _, via = line.split()
                t[r][dest] = via
    return t


@pytest.mark.parametrize("name,routers,links,npaths", [
    ("diamond", 4, 4, 2), ("mesh8", 8, 10, 4), ("grid16", 16, 24, 4)])
def test_topology_shape(name, routers, links, npaths):
    t = TOPOLOGIES[name]
    assert len(t["ROUTERS"]) == routers and len(t["PATHS"]) == npaths
    assert len(t["LINKS"]) == links + 2          # + the two access links
    assert t["DEFAULT_PATH"] == next(iter(t["PATHS"]))
    for a, ip_a, b, ip_b in t["LINKS"].values():
        assert ip_a.rsplit(".", 1)[0] == ip_b.rsplit(".", 1)[0]
        assert a in t["NODES"] and b in t["NODES"]
        assert len(f"{a}-{b}") <= 15             # Linux interface names: at most 15 chars
    on_paths = {l for p in t["PATHS"].values() for l in p["links"]}
    assert set(t["ACCESS_LINKS"]) | on_paths <= set(t["LINKS"])
    for p in t["PATHS"].values():                # contiguous hops from ingress to egress
        here = t["INGRESS"]
        for link in p["links"]:
            a, _, b, _ = t["LINKS"][link]
            assert here in (a, b)
            here = b if here == a else a
        assert here == t["EGRESS"]
    ips = [ip for _, ia, _, ib in t["LINKS"].values() for ip in (ia, ib)]
    assert len(ips) == len(set(ips))


def test_diamond_decisions_are_r1_and_r4_only():
    t = TOPOLOGIES["diamond"]
    assert t["DECISION_ROUTERS"] == {"r1": [HOST_B_NET], "r4": [HOST_A_NET]}
    assert t["PATHS"]["backup"]["r1_via"] == "10.1.13.3"
    assert t["PATHS"]["backup"]["r4_via"] == "10.1.34.3"


def test_mesh8_has_three_disjoint_paths_and_a_cross_link():
    t = TOPOLOGIES["mesh8"]
    sets = [set(t["PATHS"][p]["links"]) for p in ("p1", "p2", "p3")]
    assert not (sets[0] & sets[1] or sets[0] & sets[2] or sets[1] & sets[2])
    cross = set(t["LINKS"]) - set().union(*sets, t["ACCESS_LINKS"])
    assert cross == {"r2-r5"} and "r2-r5" in t["PATHS"]["p4"]["links"]
    # The open Stage 10 case: p1 and p4 share r1's next hop but differ at r2.
    assert t["PATHS"]["p1"]["via"]["r1"] == t["PATHS"]["p4"]["via"]["r1"]
    assert "r2" in t["DECISION_ROUTERS"]
    assert t["PATHS"]["p1"]["via"]["r2"] != t["PATHS"]["p4"]["via"]["r2"]


def test_grid16_is_a_4x4_grid_with_diverse_paths():
    t = TOPOLOGIES["grid16"]
    inner = [l for l in t["LINKS"] if l not in t["ACCESS_LINKS"]]
    assert len(inner) == 24
    p = t["PATHS"]
    assert all(len(v["links"]) == 6 for v in p.values())      # shortest paths here
    assert not set(p["p1"]["links"]) & set(p["p2"]["links"])   # first two share nothing
    assert len(t["DECISION_ROUTERS"]) > 4


@pytest.mark.parametrize("name", ["diamond", "mesh8", "grid16"])
def test_every_path_works_after_any_sequence_of_reroutes(name):
    """Pure routing check: install the fixed routes, then switch through the
    paths in several orders (stale routes stay behind, as on the live kernel).
    After each switch the packet must follow exactly that path, both ways,
    without loops."""
    t = TOPOLOGIES[name]
    tables = _tables(t)
    names = list(t["PATHS"])
    for path in names + names[::-1] + names[1:] + names[:1]:
        for r, dest, via in path_routes(path, t):
            tables[r][dest] = via
        fwd = _walk(t, tables, t["INGRESS"], HOST_B_NET)
        back = _walk(t, tables, t["EGRESS"], HOST_A_NET)
        assert fwd == t["PATHS"][path]["links"], (path, fwd)
        assert back == t["PATHS"][path]["links"][::-1], (path, back)


def test_resolve_path_ignores_stale_routers_and_ambiguous_labels():
    t = TOPOLOGIES["mesh8"]
    # p2 in use; r2 still holds p1's old route, which is off p2 and ignored.
    assert resolve_path({"r1": "p2", "r2": "p1", "r5": "p2", "r8": "p2"}, True, t) == "p2"
    # p1 and p4 both leave r1 via r2: r1's label alone cannot tell them apart.
    assert resolve_path({"r1": "p1+p4", "r2": "p1", "r5": "none", "r8": "p1"}, True, t) == "p1"
    assert resolve_path({"r1": "p1+p4", "r2": "p4", "r5": "p4", "r8": "p4"}, True, t) == "p4"
    assert resolve_path({"r1": "p1+p4", "r2": "none", "r5": "none", "r8": "none"}, False, t) is None
    # One known route on the path is enough when the others are "none" (lenient only).
    assert resolve_path({"r1": "p3", "r2": "none", "r5": "none", "r8": "none"}, False, t) == "p3"
    assert resolve_path({"r1": "p3", "r2": "none", "r5": "none", "r8": "none"}, True, t) is None
    # A router on the path naming another path contradicts it.
    assert resolve_path({"r1": "p3", "r2": "none", "r5": "none", "r8": "p2"}, False, t) is None


LIVE_FAKE = r'''
import json
from gate.oam import t3_route
from network.topology import FIXED_ROUTES, NODES, PATHS, ROUTERS, reset_all, set_path
from telemetry.state import read_links_routes
from topology_data import DEFAULT_PATH, NAME, path_decision_routers, resolve_path

class Node:
    def __init__(self): self.routes = {}
    def cmd(self, c):
        if c.startswith("ip route replace"):
            _, _, _, dest, _, via = c.split(); self.routes[dest] = via; return ""
        if c.startswith("ip route del"):
            self.routes.pop(c.split()[3], None); return ""
        if c.startswith("ip route show"):
            dest = c.split()[-1]; v = self.routes.get(dest)
            return f"{dest} via {v} dev x\n" if v else ""
        return "x UP <BROADCAST,MULTICAST,UP,LOWER_UP>"
class Net(dict):
    def configLinkStatus(self, a, b, status): pass
net = Net({n: Node() for n in NODES})
for r in ROUTERS:
    for line in FIXED_ROUTES.get(r, []):
        net[r].cmd("ip route replace " + line)
out = {"name": NAME, "paths": {}, "after_reset": {}}
for p in list(PATHS) + list(PATHS)[::-1]:
    set_path(net, p)
    labels = {r: v["path"] for r, v in read_links_routes(net)["routes"].items()}
    out["paths"].setdefault(p, []).append([resolve_path(labels, strict=True), t3_route(net)["passed"]])
    # reset_all after every path must give the same start state (no stale routes).
    reset_all(net)
    labels = {r: v["path"] for r, v in read_links_routes(net)["routes"].items()}
    out["after_reset"][p] = labels
out["default"], out["on_default"] = DEFAULT_PATH, path_decision_routers(DEFAULT_PATH)
print(json.dumps(out))
'''


@pytest.mark.parametrize("name", ["diamond", "mesh8", "grid16"])
def test_real_code_reads_the_path_it_installed(name):
    """The real set_path -> read_links_routes -> T3 -> resolve_path chain on a fake
    kernel, with VERIFIX_TOPOLOGY choosing the topology in a fresh process."""
    env = dict(os.environ, VERIFIX_TOPOLOGY=name)
    r = subprocess.run([sys.executable, "-c", LIVE_FAKE], cwd=ROOT, env=env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["name"] == name
    for path, runs in out["paths"].items():
        assert all(run == [path, True] for run in runs), (path, runs)
    # Stage 12: after reset_all, whatever ran before, off-default routers have no
    # decision route and the default path's routers name it (= the state build() leaves).
    states = list(out["after_reset"].values())
    assert all(s == states[0] for s in states), states
    for r, label in states[0].items():
        if r in out["on_default"]:
            assert out["default"] in label.split("+"), (r, label)
        else:
            assert label == "none", (r, label)


def test_unknown_topology_name_is_an_error():
    env = dict(os.environ, VERIFIX_TOPOLOGY="ring")
    r = subprocess.run([sys.executable, "-c", "import topology_data"], cwd=ROOT, env=env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode != 0 and "choose one of" in r.stderr
