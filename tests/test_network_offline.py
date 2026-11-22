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
