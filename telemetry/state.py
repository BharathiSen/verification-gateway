"""Collect live network state, and fingerprint it for the controller re-check.

collect_state(net) reads the network the way an operator's monitoring would:
interface state per link, an end-to-end ping, and the active routes on the
routers that choose the path (DECISION_ROUTERS). It does NOT read tc/netem settings: loss is only
visible through measurement, as it would be on a real network.
"""
import hashlib
import json
import time
from datetime import datetime, timezone

from network.probes import ping
from network.topology import DECISION_ROUTERS, HOST_B_IP, LINKS, PATHS, link_intfs
from topology_data import route_labels, split_routes


def intf_up(node, ifname):
    """True if the interface is administratively up AND has carrier.

    Reads the flags (<...,UP,LOWER_UP>) rather than the UP/DOWN state column:
    the kernel updates that column with a delay, so right after the network
    starts it can still say DOWN while traffic already flows (seen live).
    LOWER_UP also drops when the peer end of the link is taken down.
    """
    out = node.cmd(f"ip -br link show dev {ifname}").split()
    flags = next((t for t in out if t.startswith("<")), "<>")
    flags = set(flags.strip("<>").split(","))
    return "UP" in flags and "LOWER_UP" in flags


def _vias(route_text, dests):
    """{destination: next hop} from `ip route show` lines. With one decision
    destination the line's first word is not needed (and not checked), as before."""
    found = {}
    for line in route_text.splitlines():
        parts = line.split()
        if "via" in parts:
            dest = dests[0] if len(dests) == 1 else parts[0]
            found.setdefault(dest, parts[parts.index("via") + 1])
    return found


def route_path(route_text, router):
    """Label what a router's decision route(s) say, e.g. '10.0.2.0/24 via
    10.1.12.2 dev r1-r2' -> 'primary'.

    The label is the name of every path whose next hops match, joined by "+"
    when several do (two paths can share a next hop at a router and differ
    further on, e.g. on mesh8). "none" = no route at all, "unknown" = a route
    that fits no path. With two paths the label is always a single name.
    """
    dests = DECISION_ROUTERS[router]
    found = _vias(route_text, dests)
    if not found:
        return "none"
    fits = [name for name, p in PATHS.items() if router in p["via"]
            and all(found.get(d) == p["via"][router][d] for d in dests)]
    return "+".join(fits) or "unknown"


def read_route_text(net, router):
    """The router's decision routes as `ip route show` text (one line per destination)."""
    return "\n".join(net[router].cmd(f"ip route show {d}").strip()
                     for d in DECISION_ROUTERS[router]).strip()


def read_links_routes(net):
    """Link up/down and the decision routers' routes only: no probes, a few milliseconds.

    The controller's re-check needs only these discrete facts, so it calls
    this directly instead of collect_state, which would also spend seconds on an
    end-to-end ping and widen the gap between the re-check and the execution.
    """
    links = {}
    for link in LINKS:
        # A link is up only if both ends are up; one end down already breaks it.
        links[link] = {"up": all(intf_up(net[n], i) for n, i in link_intfs(link))}
    routes = {}
    for router in DECISION_ROUTERS:
        raw = read_route_text(net, router)
        routes[router] = {"raw": raw, "path": route_path(raw, router)}
    return {
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "links": links,
        "routes": routes,
    }


def collect_state(net, ping_count=50):
    """Return one JSON-serialisable dict describing the network right now.

    Stage 15: 50 end-to-end pings (was 10), as many as the gate's T5. Under L1
    the 10-ping loss ranged 10-100% against T5's 46-58%, so probe noise was
    mixed into the agent's accuracy. Costs ~8 s more per run under loss, ~1 s
    when healthy. Alternative: keep 10: comparable with batch v2, but noisy.
    """
    t0 = time.monotonic()
    lr = read_links_routes(net)
    e2e = ping(net["hostA"], HOST_B_IP, count=ping_count)
    # Stage 15: the agent sees which path is in use by the gate's own T3 rule,
    # and the routers off that path in a field of their own (topology_data.
    # split_routes says why). Only the agent's view changes: the snapshot digest
    # reads the labels of all decision routers from both fields (relevant_fields).
    in_use, on_path, off_path = split_routes(lr["routes"])
    return {
        "timestamp": lr["timestamp"],
        "links": lr["links"],
        "end_to_end": {"src": "hostA", "dst": HOST_B_IP, "loss_pct": e2e["loss_pct"],
                       "avg_ms": e2e["avg_ms"], "sent": e2e["sent"],
                       "received": e2e["received"]},
        "path_in_use": in_use,
        "routes": on_path,
        "off_path_routes": off_path,
        "collect_ms": round((time.monotonic() - t0) * 1000),
    }


def relevant_fields(state, links=None):
    """The discrete facts a fix depends on: link up/down and the chosen paths.

    Latency, loss and timestamps are left out on purpose: they change on every
    measurement, so including them would make every re-check look "changed".
    `links` narrows the comparison to the links a particular fix depends on.
    """
    chosen = links if links is not None else list(state["links"])
    labels = route_labels(state)
    return {
        "links": {l: state["links"][l]["up"] for l in sorted(chosen)},
        # Both route fields: the split is for the agent's eyes only, so a
        # collect_state snapshot and a read_links_routes re-check digest the
        # same facts.
        "routes": {r: labels[r] for r in DECISION_ROUTERS},
    }


def digest(fields):
    """Short, deterministic hash of the fields (sorted-key JSON -> sha256)."""
    canon = json.dumps(fields, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode()).hexdigest()[:12]


def take_snapshot(state, links=None):
    """Freeze the failure-time state together with its fields and digest."""
    fields = relevant_fields(state, links)
    return {"taken_at": state["timestamp"], "fields": fields,
            "digest": digest(fields), "state": state}
