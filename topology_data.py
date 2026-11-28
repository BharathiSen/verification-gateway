r"""The topology as plain data (default: the diamond). No Mininet, no other imports.

    hostA --- r1 --- r2 --- r4 --- hostB      primary path (r1-r2, r2-r4)
               \                /
                `---- r3 ------'              backup path  (r1-r3, r3-r4)

Why a file of its own: network/, telemetry/, gate/ and controller/ all need the
same paths, and agent/ must tell the LLM about them but may not import
network/ (CLAUDE.md rule 6). A data-only module at the repo root satisfies
both, and there is one place to edit to get a bigger network. Every other
module derives its loops (which links, which routers, which path names) from
the tables below, so none of them hard-codes "primary/backup" or "r1/r4".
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
ROUTERS = [n for n in NODES if not n.startswith("host")]
HOST_A_IP, HOST_B_IP = "10.0.1.10", "10.0.2.10"
HOST_A_NET, HOST_B_NET = "10.0.1.0/24", "10.0.2.0/24"

# Decision routers: the routers whose route depends on the chosen path, with
# the subnet each one routes. A reroute changes exactly these routes; every
# other router always knows both host subnets (FIXED_ROUTES), so a path works
# the moment the decision routers point at it.
DECISION_ROUTERS = {"r1": HOST_B_NET, "r4": HOST_A_NET}

# Named paths: `links` is the ordered hop list from hostA's side; `<router>_via`
# is the next-hop address that router uses while this path is active (one per
# decision router).
PATHS = {
    "primary": {"links": ["r1-r2", "r2-r4"], "r1_via": "10.1.12.2", "r4_via": "10.1.24.2"},
    "backup": {"links": ["r1-r3", "r3-r4"], "r1_via": "10.1.13.3", "r4_via": "10.1.34.3"},
}
DEFAULT_PATH = "primary"

# On every path, so no reroute can avoid them (a failure here means ESCALATE).
ACCESS_LINKS = ["hostA-r1", "r4-hostB"]

FIXED_ROUTES = {
    "hostA": ["default via 10.0.1.1"],
    "hostB": ["default via 10.0.2.1"],
    "r2": [f"{HOST_A_NET} via 10.1.12.1", f"{HOST_B_NET} via 10.1.24.4"],
    "r3": [f"{HOST_A_NET} via 10.1.13.1", f"{HOST_B_NET} via 10.1.34.4"],
}
