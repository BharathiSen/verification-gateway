"""The gate's own OAM tests, T1-T5.

The gate never reuses the agent's view of the network: each test sends its
own probes or reads the routers itself, at the moment the gate runs. Every
test returns the same shape:

    {"id", "name", "passed", "measured", "detail", "ms"}

where "passed" means "this looks healthy". Deciding what a result means for
a proposed fix is Stage 5's job, not this file's.
"""
import time

from config import LOSS_HEALTHY_MAX_PCT as LOSS_OK_PCT
from network.probes import ping, udp_probe, udp_responders
from network.topology import DECISION_ROUTERS, HOST_B_IP, LINKS, NODES, PATHS, link_intfs
from telemetry.state import intf_up, read_route_text, route_path
from topology_data import path_in_use

# "passed" in T1/T5 means loss at or below the healthy threshold from config.
# T5 reports the raw per-link loss too, so the Stage 5 decision can apply the
# stricter TARGET_LOSS_MAX_PCT to the path we would reroute onto.


def _result(tid, name, passed, measured, detail, t0):
    return {"id": tid, "name": name, "passed": bool(passed), "measured": measured,
            "detail": detail, "ms": round((time.monotonic() - t0) * 1000)}


# Stage 13: which gate runs. "full" = T1-T5 with ping (VeriFix); the two
# baselines: "t1" = only the end-to-end ping decides; "udp" = T1-T5 with the
# probing tests (T1, T2, T5) sent as UDP echo instead of ICMP.
GATES = ("full", "t1", "udp")
PROBES = {"icmp": ping, "udp": udp_probe}


def _hop_ping(net, link, count, interval, probe="icmp"):
    """Probe across one link, from its first node to the far end's address."""
    a, _, _, ip_b = LINKS[link]
    return PROBES[probe](net[a], ip_b, count=count, interval=interval)


def t1_end_to_end(net, count=10, probe="icmp"):
    """T1: can hostA reach hostB right now, and with how much loss?"""
    t0 = time.monotonic()
    r = PROBES[probe](net["hostA"], HOST_B_IP, count=count, interval=0.05)
    ok = r["loss_pct"] <= LOSS_OK_PCT
    return _result("T1", "end-to-end " + ("ping" if probe == "icmp" else probe), ok,
                   {"loss_pct": r["loss_pct"], "avg_ms": r["avg_ms"]},
                   f"hostA->hostB loss {r['loss_pct']}%", t0)


def t2_per_hop(net, count=10, probe="icmp"):
    """T2: is every hop of EVERY path reachable? (reachability, not quality)

    Checking the path we are NOT on is the point: a reroute is only safe if
    the target path works before traffic is moved onto it.
    No ARP wait is involved: network.topology pins permanent neighbour entries
    (a 0/10 on a working lossy hop came from address resolution, Stage 12).
    """
    t0 = time.monotonic()
    measured = {}
    for path, p in PATHS.items():
        hops = {}
        for link in p["links"]:
            r = _hop_ping(net, link, count, 0.05, probe)
            hops[link] = {"received": r["received"], "sent": r["sent"]}
        measured[path] = {"hops": hops, "ok": all(h["received"] > 0 for h in hops.values())}
    detail = ", ".join(f"{k}={'ok' if v['ok'] else 'BROKEN'}" for k, v in measured.items())
    return _result("T2", f"per-hop {'ping' if probe == 'icmp' else probe}, " + ("both paths" if len(PATHS) == 2 else "all paths"), all(v["ok"] for v in measured.values()),
                   measured, detail, t0)


def t3_route(net):
    """T3: which path do the decision routers actually use, and do they all agree?

    If they disagree (or one has no route) traffic cannot make a round trip.
    """
    t0 = time.monotonic()
    used = {r: route_path(read_route_text(net, r), r) for r in DECISION_ROUTERS}
    # strict: every decision router on the path in use must name it (routers off
    # that path may hold stale routes and are ignored). Same function telemetry
    # uses for the agent's path_in_use (Stage 15), so the two cannot drift.
    ok = path_in_use(used) is not None
    return _result("T3", "route check " + "/".join(used), ok, used,
                   " ".join(f"{r}={p}" for r, p in used.items()), t0)


def t4_link_state(net):
    """T4: is every link up at both ends?"""
    t0 = time.monotonic()
    measured = {l: all(intf_up(net[n], i) for n, i in link_intfs(l)) for l in LINKS}
    down = [l for l, up in measured.items() if not up]
    return _result("T4", "link state", not down, measured,
                   f"down: {', '.join(down)}" if down else "all links up", t0)


def t5_loss(net, count=50, probe="icmp"):
    """T5: measure loss on every link that is up (down links are T4's job).

    Many fast pings per link, because a 30% loss is invisible to a handful
    of probes but obvious over 50.
    """
    t0 = time.monotonic()
    measured = {}
    for link in LINKS:
        if not all(intf_up(net[n], i) for n, i in link_intfs(link)):
            measured[link] = {"skipped": "down"}
            continue
        r = _hop_ping(net, link, count, 0.02, probe)
        measured[link] = {"loss_pct": r["loss_pct"]}
    lossy = [l for l, m in measured.items() if m.get("loss_pct", 0) > LOSS_OK_PCT]
    detail = ", ".join(f"{l} {measured[l]['loss_pct']}%" for l in lossy) or "no lossy links"
    return _result("T5", "per-link loss", not lossy, measured, detail, t0)


def run_all(net, probe="icmp"):
    """Run T1-T5 in order and return the list of results."""
    return [t1_end_to_end(net, probe=probe), t2_per_hop(net, probe=probe), t3_route(net),
            t4_link_state(net), t5_loss(net, probe=probe)]


def run_gate(net, gate="full"):
    """The tests the chosen gate reads, and nothing more, so its measured time
    is its real cost. The udp gate starts its responders for this run only."""
    if gate == "t1":
        return [t1_end_to_end(net)]
    if gate == "udp":
        with udp_responders(net, NODES):
            return run_all(net, probe="udp")
    if gate != "full":
        raise ValueError(f"unknown gate {gate!r}; choose from {GATES}")
    return run_all(net)
