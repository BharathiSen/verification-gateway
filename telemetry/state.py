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
    this directly instead of collect_state, which would also spend ~2 s on an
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


def collect_state(net, ping_count=10):
    """Return one JSON-serialisable dict describing the network right now."""
    t0 = time.monotonic()
    lr = read_links_routes(net)
    e2e = ping(net["hostA"], HOST_B_IP, count=ping_count)
    # Same key order as before the split, so the JSON the agent sees in its
    # prompt is unchanged from earlier stages.
    return {
        "timestamp": lr["timestamp"],
        "links": lr["links"],
        "end_to_end": {"src": "hostA", "dst": HOST_B_IP, "loss_pct": e2e["loss_pct"],
                       "avg_ms": e2e["avg_ms"], "sent": e2e["sent"],
                       "received": e2e["received"]},
        "routes": lr["routes"],
        "collect_ms": round((time.monotonic() - t0) * 1000),
    }


def relevant_fields(state, links=None):
    """The discrete facts a fix depends on: link up/down and the chosen paths.

    Latency, loss and timestamps are left out on purpose: they change on every
    measurement, so including them would make every re-check look "changed".
    `links` narrows the comparison to the links a particular fix depends on.
    """
    chosen = links if links is not None else list(state["links"])
    return {
        "links": {l: state["links"][l]["up"] for l in sorted(chosen)},
        "routes": {r: state["routes"][r]["path"] for r in DECISION_ROUTERS},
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
