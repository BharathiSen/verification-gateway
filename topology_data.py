r"""The topologies as plain data. stdlib only, no Mininet. Default: the diamond.

    hostA --- r1 --- r2 --- r4 --- hostB      primary path (r1-r2, r2-r4)
               \                /
                `---- r3 ------'              backup path  (r1-r3, r3-r4)

Why a file of its own: network/, telemetry/, gate/ and controller/ all need the
same paths, and agent/ must tell the LLM about them but may not import
network/ (CLAUDE.md rule 6). A data-only module at the repo root satisfies
both. Every other module derives its loops (which links, which routers, which
path names) from the tables below, so none of them hard-codes "primary/backup".

Three topologies exist; the environment variable VERIFIX_TOPOLOGY picks one for
the whole process (default "diamond"):

    diamond  4 routers, 2 disjoint paths (the original network, unchanged)
    mesh8    8 routers, 3 disjoint paths + a cross link (r2-r5) that adds a 4th
             path sharing r2 with p1 and r5 with p2, with different next hops
    grid16   4x4 grid of routers, 24 links, 4 paths picked by code

For mesh8/grid16 the paths are not typed in: they are found by code (all simple
paths from the ingress to the egress router, then a few that overlap least).
All routes are then derived from the paths, so a diamond edit cannot drift
from a grid edit.
"""
import os

HOST_A_IP, HOST_B_IP = "10.0.1.10", "10.0.2.10"
HOST_A_NET, HOST_B_NET = "10.0.1.0/24", "10.0.2.0/24"


def _rnum(router):
    return int(router[1:])          # r10 sorts after r9, not after r1


def _ip_on(links, link, node):
    a, ip_a, _, ip_b = links[link]
    return ip_a if node == a else ip_b


def _finish(name, links, ingress, egress, path_links):
    """Derive every table from the links and the named paths (hop lists)."""
    nodes = sorted({n for a, _, b, _ in links.values() for n in (a, b)})
    nodes = ["hostA", "hostB"] + sorted((n for n in nodes if not n.startswith("host")), key=_rnum)
    routers = nodes[2:]
    paths = {}
    for pname, hops in path_links.items():
        via, here = {}, ingress
        for i, link in enumerate(hops):
            a, _, b, _ = links[link]
            nxt = b if here == a else a
            # next hop towards hostB, and (for the router we arrive at) back towards hostA
            via.setdefault(here, {})[HOST_B_NET] = _ip_on(links, link, nxt)
            via.setdefault(nxt, {})[HOST_A_NET] = _ip_on(links, link, here)
            here = nxt
        paths[pname] = {"links": list(hops), "via": via}

    # A (router, destination) is a decision when the paths that use the router
    # disagree on its next hop; otherwise it never changes and is a fixed route.
    decision, fixed = {}, {"hostA": ["default via 10.0.1.1"], "hostB": ["default via 10.0.2.1"]}
    for r in routers:
        for dest in (HOST_A_NET, HOST_B_NET):
            hops = {p["via"][r][dest] for p in paths.values() if dest in p["via"].get(r, {})}
            if len(hops) > 1:
                decision.setdefault(r, []).append(dest)
            elif hops:
                fixed.setdefault(r, []).append(f"{dest} via {hops.pop()}")
    # Compatibility key `<router>_via` for routers with exactly one decision.
    for p in paths.values():
        for r, dests in decision.items():
            if len(dests) == 1 and r in p["via"]:
                p[f"{r}_via"] = p["via"][r][dests[0]]
    return {"NAME": name, "LINKS": links, "NODES": nodes, "ROUTERS": routers,
            "INGRESS": ingress, "EGRESS": egress, "DECISION_ROUTERS": decision,
            "PATHS": paths, "DEFAULT_PATH": next(iter(paths)),
            "ACCESS_LINKS": [f"hostA-{ingress}", f"{egress}-hostB"], "FIXED_ROUTES": fixed}


def _diamond():
    links = {
        "hostA-r1": ("hostA", "10.0.1.10", "r1", "10.0.1.1"),
        "r1-r2": ("r1", "10.1.12.1", "r2", "10.1.12.2"),
        "r2-r4": ("r2", "10.1.24.2", "r4", "10.1.24.4"),
        "r1-r3": ("r1", "10.1.13.1", "r3", "10.1.13.3"),
        "r3-r4": ("r3", "10.1.34.3", "r4", "10.1.34.4"),
        "r4-hostB": ("r4", "10.0.2.1", "hostB", "10.0.2.10"),
    }
    return _finish("diamond", links, "r1", "r4",
                   {"primary": ["r1-r2", "r2-r4"], "backup": ["r1-r3", "r3-r4"]})


def _candidate_paths(edges, ingress, egress, extra):
    """All simple router paths ingress -> egress up to `extra` hops longer than
    the shortest one, as router lists. Sorted: shorter first, then by number."""
    adj = {}
    for a, b in edges:
        adj.setdefault(a, set()).add(b)
        adj.setdefault(b, set()).add(a)
    dist, queue = {ingress: 0}, [ingress]        # breadth-first: hops from the ingress
    for r in queue:
        for n in adj[r]:
            if n not in dist:
                dist[n] = dist[r] + 1
                queue.append(n)
    limit, found = dist[egress] + extra, []

    def walk(route):
        if len(route) - 1 > limit:
            return
        if route[-1] == egress:
            found.append(route)
            return
        for n in sorted(adj[route[-1]], key=_rnum):
            if n not in route:
                walk(route + [n])
    walk([ingress])
    return sorted(found, key=lambda r: (len(r), [_rnum(x) for x in r]))


def _pick(candidates, k):
    """First = the shortest; then repeatedly the candidate sharing the fewest
    links with those already picked (ties: shorter, then lower numbers).
    Why: the first k shortest grid paths all share most links, so one link
    fault would break every candidate and the agent could never reroute."""
    def edges(route):
        return {frozenset(e) for e in zip(route, route[1:])}
    chosen, used = [candidates[0]], edges(candidates[0])
    while len(chosen) < min(k, len(candidates)):
        best = min((c for c in candidates if c not in chosen),
                   key=lambda c: (len(edges(c) & used), len(c), [_rnum(x) for x in c]))
        chosen.append(best)
        used |= edges(best)
    return chosen


def _from_graph(name, edges, ingress, egress, k, extra):
    """Build a topology from router-router edges: one /24 per link (10.2.<n>.0)."""
    links = {"hostA-" + ingress: ("hostA", HOST_A_IP, ingress, "10.0.1.1")}
    for n, (a, b) in enumerate(edges, 1):
        links[f"{a}-{b}"] = (a, f"10.2.{n}.1", b, f"10.2.{n}.2")
    links[f"{egress}-hostB"] = (egress, "10.0.2.1", "hostB", HOST_B_IP)
    names = {frozenset(e): f"{e[0]}-{e[1]}" for e in edges}
    routes = _pick(_candidate_paths(edges, ingress, egress, extra), k)
    path_links = {f"p{i}": [names[frozenset(e)] for e in zip(r, r[1:])]
                  for i, r in enumerate(routes, 1)}
    return _finish(name, links, ingress, egress, path_links)


def _mesh8():
    edges = [("r1", "r2"), ("r2", "r3"), ("r3", "r8"),      # p1
             ("r1", "r4"), ("r4", "r5"), ("r5", "r8"),      # p2
             ("r1", "r6"), ("r6", "r7"), ("r7", "r8"),      # p3
             ("r2", "r5")]                                  # cross link
    return _from_graph("mesh8", edges, "r1", "r8", k=4, extra=2)


def _grid16():
    edges = []
    for row in range(4):
        for col in range(4):
            r = row * 4 + col + 1
            if col < 3:
                edges.append((f"r{r}", f"r{r + 1}"))
            if row < 3:
                edges.append((f"r{r}", f"r{r + 4}"))
    return _from_graph("grid16", edges, "r1", "r16", k=4, extra=2)


TOPOLOGIES = {"diamond": _diamond(), "mesh8": _mesh8(), "grid16": _grid16()}

_name = os.environ.get("VERIFIX_TOPOLOGY", "diamond")
if _name not in TOPOLOGIES:
    raise ValueError(f"VERIFIX_TOPOLOGY={_name!r}; choose one of {sorted(TOPOLOGIES)}")
_t = TOPOLOGIES[_name]

# The active topology as module constants (what the rest of the code imports).
NAME, LINKS, NODES, ROUTERS = _t["NAME"], _t["LINKS"], _t["NODES"], _t["ROUTERS"]
INGRESS, EGRESS = _t["INGRESS"], _t["EGRESS"]
# Decision routers: router -> the destination subnets whose next hop depends on
# the chosen path. A reroute changes exactly these routes; every other route is
# fixed (FIXED_ROUTES) and works the moment the decision routes point at a path.
DECISION_ROUTERS = _t["DECISION_ROUTERS"]
# Named paths: `links` = ordered hop list from hostA's side; `via` = router ->
# {destination: next-hop address} while the path is active (every router on it).
PATHS = _t["PATHS"]
DEFAULT_PATH = _t["DEFAULT_PATH"]
# On every path, so no reroute can avoid them (a failure here means ESCALATE).
ACCESS_LINKS = _t["ACCESS_LINKS"]
FIXED_ROUTES = _t["FIXED_ROUTES"]


# ---- pure helpers on the tables above (shared by network/, gate/, agent/ ...)

def path_routes(path, topo=None):
    """The routes a reroute to `path` installs: [(router, destination, next hop)].
    Only decision routes on the path itself; routers off the path keep whatever
    they had, because no traffic reaches them."""
    t = topo or _t
    via = t["PATHS"][path]["via"]
    return [(r, d, via[r][d]) for r, dests in t["DECISION_ROUTERS"].items()
            if r in via for d in dests]


def path_decision_routers(path, topo=None):
    """Decision routers that lie on `path`."""
    return sorted({r for r, _, _ in path_routes(path, topo)}, key=_rnum)


def resolve_path(labels, strict=False, topo=None):
    """Which path do the routers' route labels say traffic uses? Name or None.

    `labels` = {router: label}; a label is a path name, several names joined by
    "+" (the router's next hop fits more than one path), "none" or "unknown".
    A path is in use when every decision router ON it carries a label naming it;
    routers off the path are ignored (their routes may be stale).
    strict=False also tolerates "none" on some routers, as long as one names the
    path: r4 loses its route when its link goes down (seen live), and one known
    route is enough to say which path a reroute would leave.
    More or fewer than one candidate -> None.
    """
    t = topo or _t
    found = []
    for p in t["PATHS"]:
        on = path_decision_routers(p, t)
        named = [p in labels.get(r, "").split("+") for r in on]
        if strict:
            ok = all(named)
        else:
            ok = any(named) and all(n or labels.get(r) == "none" for n, r in zip(named, on))
        if ok:
            found.append(p)
    return found[0] if len(found) == 1 else None


def path_in_use(labels, topo=None):
    """The gate's T3 rule (gate/oam.py t3_route), shared so telemetry shows the
    agent exactly what T3 measures: the one path whose decision routers ALL
    name it (strict), else None."""
    return resolve_path(labels, strict=True, topo=topo)


def split_routes(routes, topo=None):
    """(path_in_use, on-path routes, off-path routes) from {router: {"path", ...}}.

    Stage 15: on mesh8 the off-path router r5 shows "none", and Claude read that
    as a T3 failure (160/173 mesh8 misses cite r5) although the prompt said to
    ignore such routers. A separate, labelled field is structure instead of an
    instruction. With no path in use, every router stays in "on-path": we cannot
    say which routers are off it. Alternative: hide off-path routers entirely:
    simpler, but N2 (a failed off-path router) would lose information.
    """
    t = topo or _t
    cur = path_in_use({r: v["path"] for r, v in routes.items()}, t)
    on = set(path_decision_routers(cur, t)) if cur else set(routes)
    return (cur, {r: v for r, v in routes.items() if r in on},
            {r: v for r, v in routes.items() if r not in on})


def route_labels(state):
    """{router: label} for every decision router, from a telemetry state whether
    its routes are split (collect_state) or not (read_links_routes)."""
    return {r: v["path"] for r, v in {**state["routes"], **state.get("off_path_routes", {})}.items()}
