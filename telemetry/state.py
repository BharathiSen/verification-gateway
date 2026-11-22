"""Collect live network state, and fingerprint it for the controller re-check.

collect_state(net) reads the network the way an operator's monitoring would:
interface state per link, an end-to-end ping, and the active routes on the two
routers that choose the path. It does NOT read tc/netem settings: loss is only
visible through measurement, as it would be on a real network.
"""
import hashlib
import json
import time
from datetime import datetime, timezone

from network.probes import ping
from network.topology import HOST_A_NET, HOST_B_IP, HOST_B_NET, LINKS, PATHS, link_intfs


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


def route_path(route_line, router):
    """Map a route like '10.0.2.0/24 via 10.1.12.2 dev r1-r2' to a path name."""
    parts = route_line.split()
    if "via" not in parts:
        return "none"
    via = parts[parts.index("via") + 1]
    for name, p in PATHS.items():
        if p[f"{router}_via"] == via:
            return name
    return "unknown"


def read_links_routes(net):
    """Link up/down and the r1/r4 routes only: no probes, a few milliseconds.

    The controller's re-check needs only these discrete facts, so it calls
    this directly instead of collect_state, which would also spend ~2 s on an
    end-to-end ping and widen the gap between the re-check and the execution.
    """
    links = {}
    for link in LINKS:
        # A link is up only if both ends are up; one end down already breaks it.
        links[link] = {"up": all(intf_up(net[n], i) for n, i in link_intfs(link))}
    r1_route = net["r1"].cmd(f"ip route show {HOST_B_NET}").strip()
    r4_route = net["r4"].cmd(f"ip route show {HOST_A_NET}").strip()
    return {
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "links": links,
        "routes": {
            "r1": {"raw": r1_route, "path": route_path(r1_route, "r1")},
            "r4": {"raw": r4_route, "path": route_path(r4_route, "r4")},
        },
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
        "routes": {r: state["routes"][r]["path"] for r in ("r1", "r4")},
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
