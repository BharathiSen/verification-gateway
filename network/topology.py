r"""Diamond topology, route switching and fault injection.

    hostA --- r1 --- r2 --- r4 --- hostB      primary path (r1-r2, r2-r4)
               \                /
                `---- r3 ------'              backup path  (r1-r3, r3-r4)

Routers are plain Mininet hosts (Linux network namespaces) with ip_forward=1
and static routes. There are no switches, so no OpenFlow controller is
involved: every behaviour comes from standard Linux tools (ip, tc).

Mininet is imported inside build() only, so the data tables below can be
imported and unit-tested on a machine without Mininet.
"""

# link name -> (node_a, ip_a, node_b, ip_b); every link is its own /24.
LINKS = {
    "hostA-r1": ("hostA", "10.0.1.10", "r1", "10.0.1.1"),
    "r1-r2": ("r1", "10.1.12.1", "r2", "10.1.12.2"),
    "r2-r4": ("r2", "10.1.24.2", "r4", "10.1.24.4"),
    "r1-r3": ("r1", "10.1.13.1", "r3", "10.1.13.3"),
    "r3-r4": ("r3", "10.1.34.3", "r4", "10.1.34.4"),
    "r4-hostB": ("r4", "10.0.2.1", "hostB", "10.0.2.10"),
}
NODES = ["hostA", "hostB", "r1", "r2", "r3", "r4"]
HOST_A_IP, HOST_B_IP = "10.0.1.10", "10.0.2.10"
HOST_A_NET, HOST_B_NET = "10.0.1.0/24", "10.0.2.0/24"

# Only r1 and r4 decide which path is used, so a reroute changes exactly
# two routes. r2 and r3 always know both host subnets (FIXED_ROUTES), which
# means either path works the moment r1 and r4 point at it.
PATHS = {
    "primary": {"links": ["r1-r2", "r2-r4"], "r1_via": "10.1.12.2", "r4_via": "10.1.24.2"},
    "backup": {"links": ["r1-r3", "r3-r4"], "r1_via": "10.1.13.3", "r4_via": "10.1.34.3"},
}
DEFAULT_PATH = "primary"

FIXED_ROUTES = {
    "hostA": ["default via 10.0.1.1"],
    "hostB": ["default via 10.0.2.1"],
    "r2": [f"{HOST_A_NET} via 10.1.12.1", f"{HOST_B_NET} via 10.1.24.4"],
    "r3": [f"{HOST_A_NET} via 10.1.13.1", f"{HOST_B_NET} via 10.1.34.4"],
}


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
    for r in ("r1", "r2", "r3", "r4"):
        net[r].cmd("sysctl -qw net.ipv4.ip_forward=1")
    install_routes(net, DEFAULT_PATH)
    return net


def install_routes(net, path):
    """(Re)install every static route. `replace` makes this safe to repeat."""
    for node, routes in FIXED_ROUTES.items():
        for route in routes:
            net[node].cmd(f"ip route replace {route}")
    set_path(net, path)


def set_path(net, path):
    """Point r1 and r4 at `path`. Returns the command outputs (empty = ok).

    This is the building block the controller uses to execute a REROUTE;
    network/ itself never decides when to call it.
    """
    p = PATHS[path]
    out_r1 = net["r1"].cmd(f"ip route replace {HOST_B_NET} via {p['r1_via']}")
    out_r4 = net["r4"].cmd(f"ip route replace {HOST_A_NET} via {p['r4_via']}")
    return (out_r1 + out_r4).strip()


# ---------------------------------------------------------------- faults

def link_down(net, link):
    """Take both ends of a link down, as if the cable were pulled."""
    a, _, b, _ = LINKS[link]
    net.configLinkStatus(a, b, "down")


def link_loss(net, link, pct):
    """Drop `pct`% of packets in EACH direction of the link (tc netem).

    Because a ping crosses the link twice, the expected round-trip loss is
    1 - (1 - pct/100)^2, e.g. about 51% for pct=30.
    """
    for node, ifname in link_intfs(link):
        net[node].cmd(f"tc qdisc replace dev {ifname} root netem loss {pct}%")


def reset_all(net):
    """Undo every fault and restore the primary path.

    Bringing a link down makes the kernel delete static routes that used it,
    and bringing it up again does not restore them, so routes are reinstalled.
    """
    for link in LINKS:
        a, _, b, _ = LINKS[link]
        net.configLinkStatus(a, b, "up")
        for node, ifname in link_intfs(link):
            net[node].cmd(f"tc qdisc del dev {ifname} root 2>/dev/null")
    install_routes(net, DEFAULT_PATH)
