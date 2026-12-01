r"""Diamond topology, route switching and fault injection.

    hostA --- r1 --- r2 --- r4 --- hostB      primary path (r1-r2, r2-r4)
               \                /
                `---- r3 ------'              backup path  (r1-r3, r3-r4)

Routers are plain Mininet hosts (Linux network namespaces) with ip_forward=1
and static routes. There are no switches, so no OpenFlow controller is
involved: every behaviour comes from standard Linux tools (ip, tc).

Mininet is imported inside build() only, so this module can be imported and
unit-tested on a machine without Mininet.
"""

# The tables live in topology_data.py (no Mininet import) so agent/ can read
# the same data. Re-exported here: the rest of the code keeps importing them
# from network.topology.
from topology_data import (ACCESS_LINKS, DECISION_ROUTERS, DEFAULT_PATH,  # noqa: F401,E402
                           FIXED_ROUTES, HOST_A_IP, HOST_A_NET, HOST_B_IP,
                           HOST_B_NET, LINKS, NODES, PATHS, ROUTERS, path_routes)


def intf(node, peer):
    """Interface name on `node` facing `peer`, e.g. r1-r2. Readable in `ip a`."""
    return f"{node}-{peer}"


def link_intfs(link):
    """Both interface names of a link, as (node, ifname) pairs."""
    a, _, b, _ = LINKS[link]
    return [(a, intf(a, b)), (b, intf(b, a))]


def build():
    """Create and start the network. Caller must call net.stop()."""
    from mininet.link import Link
    from mininet.net import Mininet

    # ip=None stops Mininet from assigning its default 10.0.0.x/8 addresses;
    # we assign our own per-link /24s below.
    net = Mininet(controller=None, link=Link, autoSetMacs=True)
    for name in NODES:
        net.addHost(name, ip=None)
    for a, _, b, _ in LINKS.values():
        net.addLink(a, b, intfName1=intf(a, b), intfName2=intf(b, a))
    net.start()

    for a, ip_a, b, ip_b in LINKS.values():
        for node, ifname, ip in ((a, intf(a, b), ip_a), (b, intf(b, a), ip_b)):
            net[node].cmd(f"ip addr flush dev {ifname}")
            net[node].cmd(f"ip addr add {ip}/24 dev {ifname}")
    for r in ROUTERS:
        net[r].cmd("sysctl -qw net.ipv4.ip_forward=1")
    pin_neighbours(net)
    install_routes(net, DEFAULT_PATH)
    return net


def pin_neighbours(net):
    """Permanent ARP entries on both ends of every link (user decision, Stage 12).

    Why: with dynamic ARP, the first probe across a lossy link must resolve the
    peer's MAC over that same link; the request is lost ~half the time at 30%
    loss each way, the kernel retries only after ~1 s, and a 10-ping probe can
    end with 0 replies on a link that works (measured live: T2 BROKEN in 3/20
    cold trials, also with one retry). Pinned entries take address resolution
    out of every probe (T2, T5, telemetry, post-check), so results do not depend
    on cache state. A stated simplification: real networks resolve dynamically.
    """
    for a, ip_a, b, ip_b in LINKS.values():
        for node, peer, peer_ip in ((a, b, ip_b), (b, a, ip_a)):
            mac = net[peer].cmd(f"cat /sys/class/net/{intf(peer, node)}/address").strip()
            net[node].cmd(f"ip neigh replace {peer_ip} lladdr {mac} "
                          f"dev {intf(node, peer)} nud permanent")


def install_routes(net, path):
    """(Re)install every static route. `replace` makes this safe to repeat."""
    for node, routes in FIXED_ROUTES.items():
        for route in routes:
            net[node].cmd(f"ip route replace {route}")
    set_path(net, path)


def set_path(net, path):
    """Point every decision router at `path`. Returns the command outputs (empty = ok).

    This is the building block the controller uses to execute a REROUTE;
    network/ itself never decides when to call it.
    """
    # Every decision route on this path, in both directions (a router in the
    # middle of a grid needs a forward and a return route).
    out = [net[r].cmd(f"ip route replace {dest} via {via}")
           for r, dest, via in path_routes(path)]
    return "".join(out).strip()


# ---------------------------------------------------------------- faults

def link_down(net, link):
    """Take both ends of a link down, as if the cable were pulled."""
    a, _, b, _ = LINKS[link]
    net.configLinkStatus(a, b, "down")


def router_links(router):
    """Every link that touches `router`, in table order."""
    return [l for l, (a, _, b, _) in LINKS.items() if router in (a, b)]


def node_down(net, router):
    """Router failure = every link of the router down, so its neighbours lose
    carrier, as with a crashed box. Limit: the router's own namespace keeps
    running, so telemetry can still read its (now empty or stale) routes; a
    really dead router would not answer at all. reset_all brings it back."""
    for link in router_links(router):
        link_down(net, link)


def link_loss(net, link, pct):
    """Drop `pct`% of packets in EACH direction of the link (tc netem).

    Because a ping crosses the link twice, the expected round-trip loss is
    1 - (1 - pct/100)^2, e.g. about 51% for pct=30.
    """
    for node, ifname in link_intfs(link):
        net[node].cmd(f"tc qdisc replace dev {ifname} root netem loss {pct}%")


def reset_all(net):
    """Undo every fault and go back to the state build() leaves: decision
    routes only on the default path.

    Bringing a link down makes the kernel delete static routes that used it,
    and bringing it up again does not restore them, so routes are reinstalled.
    Decision routes are deleted first: routers OFF the default path otherwise
    kept the previous scenario's reroute (seen live on mesh8 in Stage 12: r5
    was "none" in H0 but "p2" after S1), so a scenario's telemetry and path
    resolution depended on which scenario ran before it.
    Neighbour (ARP) caches are flushed and the permanent entries pinned again:
    taking a link down can drop its entries, and any learned ones would make the
    next scenario's start state depend on the previous one (see pin_neighbours).
    """
    for link in LINKS:
        a, _, b, _ = LINKS[link]
        net.configLinkStatus(a, b, "up")
        for node, ifname in link_intfs(link):
            net[node].cmd(f"tc qdisc del dev {ifname} root 2>/dev/null")
            net[node].cmd(f"ip neigh flush dev {ifname}")
    for r, dests in DECISION_ROUTERS.items():
        for d in dests:
            net[r].cmd(f"ip route del {d} 2>/dev/null")
    pin_neighbours(net)
    install_routes(net, DEFAULT_PATH)
