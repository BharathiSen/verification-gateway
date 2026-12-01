"""Stage 6: the controller, the only module that changes the network.

act(net, record, gate_result, snapshot, mode) takes the agent's record, the
gate's decision (gate/decide.py) and the failure-time snapshot
(telemetry.take_snapshot) and, depending on the mode:

    full      : gate must ALLOW -> re-check live state -> execute -> post-check
    gate-only : gate must ALLOW ->                        execute -> post-check
    ungated   : the agent's action is executed as is   -> execute -> post-check

If the post-check fails, every mode rolls back to the previous path. The
modes differ in exactly one step each, so the Stage 9 ablation compares
like with like. Result: NOT_EXECUTED | NO_ACTION | REFUSED | RECOVERED |
NOT_RECOVERED, with every measured number kept in the returned dict
(including the failed post-check, before the rollback undid it).

The controller never imports agent/ or gate/: the record and the decision are
plain dicts, so it does not depend on who proposed or who verified.
"""
import time

from config import LOSS_HEALTHY_MAX_PCT
from network.probes import ping
from network.topology import HOST_B_IP, PATHS, set_path
from telemetry.state import digest, read_links_routes, relevant_fields
from topology_data import path_decision_routers, resolve_path

MODES = ("ungated", "gate-only", "full")
# Same probe size as the gate's T5: 50 pings see a 30% loss clearly, and a
# healthy path at most drops a stray packet (<= LOSS_HEALTHY_MAX_PCT).
POSTCHECK_PINGS = 50


def recheck_links(snapshot_state, target):
    """Links the fix depends on: the target path, plus every link that was
    down at failure time. Routes on the decision routers are always compared as well
    (relevant_fields includes them). Other links are ignored on purpose: a
    change there does not make this reroute unsafe, and refusing over it
    would be a false REFUSE."""
    down = {l for l, v in snapshot_state["links"].items() if not v["up"]}
    return sorted(set(PATHS[target]["links"]) | down)


def changes(then, now):
    """Human-readable list of what differs between two relevant_fields dicts."""
    out = [f"link {l}: {'up' if then['links'][l] else 'down'} -> "
           f"{'up' if now['links'][l] else 'down'}"
           for l in then["links"] if then["links"][l] != now["links"][l]]
    out += [f"route {r}: {then['routes'][r]} -> {now['routes'][r]}"
            for r in then["routes"] if then["routes"][r] != now["routes"][r]]
    return out


def recheck(net, snapshot, target):
    """Compare the live state with the failure-time snapshot, narrowed to the
    links this fix depends on. Reads link flags and routes only (no ping), so
    the gap between this check and the execution stays a few milliseconds."""
    t0 = time.monotonic()
    links = recheck_links(snapshot["state"], target)
    then = relevant_fields(snapshot["state"], links)
    now = relevant_fields(read_links_routes(net), links)
    return {"links": links, "digest_then": digest(then), "digest_now": digest(now),
            "ok": digest(then) == digest(now), "changes": changes(then, now),
            "ms": round((time.monotonic() - t0) * 1000)}


def postcheck(net, target, loss_before):
    """RECOVERED only if every decision router now uses the target path, end-to-end
    loss is healthy, AND it is lower than at failure time (user decision for
    loss faults: proves the reroute removed the loss, not just that ping works)."""
    t0 = time.monotonic()
    routes = {r: v["path"] for r, v in read_links_routes(net)["routes"].items()}
    e2e = ping(net["hostA"], HOST_B_IP, count=POSTCHECK_PINGS, interval=0.02)
    after = e2e["loss_pct"]
    problems = []
    # Only routers on the target path count; others may hold stale routes.
    if any(target not in routes[r].split("+") for r in path_decision_routers(target)):
        problems.append(f"routes {routes} not all on {target}")
    if after > LOSS_HEALTHY_MAX_PCT:
        problems.append(f"loss {after}% > {LOSS_HEALTHY_MAX_PCT}%")
    if not after < loss_before:
        problems.append(f"loss did not drop ({loss_before}% -> {after}%)")
    return {"routes": routes, "loss_before_pct": loss_before, "loss_after_pct": after,
            "ok": not problems, "problems": problems,
            "ms": round((time.monotonic() - t0) * 1000)}


def rollback(net, before):
    """Put traffic back on the path it used before the failed reroute.

    `before` is the decision routers' routes read just before executing. The previous path
    is the one the known routes name (a router with no route is skipped: r4's route
    vanishes when its link goes down).
    A route through a link that is still down cannot be re-added, so a router
    that had no route before ends up with none again: that is the old state.
    The post-check result is kept unchanged by the caller, so the harm of the
    executed action stays visible in the log (the ablation needs it).
    """
    t0 = time.monotonic()
    prev = resolve_path(before)
    if prev is None:
        return {"to": None, "output": "", "routes": before, "ok": False,
                "loss_pct": None, "ms": round((time.monotonic() - t0) * 1000),
                "note": "no known previous path, nothing to restore"}
    output = set_path(net, prev)
    routes = {r: v["path"] for r, v in read_links_routes(net)["routes"].items()}
    e2e = ping(net["hostA"], HOST_B_IP, count=20, interval=0.02)
    # Compare only the routers on the restored path: the failed path's other
    # routers keep their routes, but no traffic reaches them.
    restored = all(routes[r] == before[r] for r in path_decision_routers(prev))
    return {"to": prev, "output": output, "routes": routes, "ok": restored,
            "loss_pct": e2e["loss_pct"], "ms": round((time.monotonic() - t0) * 1000),
            "note": ""}


def act(net, record, gate_result, snapshot, mode="full"):
    """Run the controller once for one proposal. Returns a JSON-able dict."""
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}, got {mode!r}")
    t0 = time.monotonic()
    p = record["proposal"]
    action, target = p.get("action"), p.get("target_path")
    out = {"mode": mode, "action": action, "target_path": target,
           "gate_decision": gate_result["decision"] if gate_result else None,
           "recheck": None, "executed": False, "exec_output": "", "exec_ms": 0,
           "postcheck": None, "rollback": None}

    def done(result, reason):
        return dict(out, result=result, reason=reason,
                    controller_ms=round((time.monotonic() - t0) * 1000))

    if mode != "ungated":
        if gate_result is None or gate_result["decision"] != "ALLOW":
            return done("NOT_EXECUTED", f"gate decision {out['gate_decision']}, not ALLOW")
        # Guard against wiring mistakes: never execute a decision that was
        # made about a different proposal.
        if (gate_result["action"], gate_result["target_path"]) != (action, target):
            return done("NOT_EXECUTED", "gate decision is for a different proposal")

    if action == "DO_NOTHING":
        return done("NO_ACTION", "agent proposed DO_NOTHING; nothing to change")
    # Tuple, not the dict: an unvalidated list target must not crash `in`.
    if action != "REROUTE" or target not in tuple(PATHS):
        return done("NOT_EXECUTED", f"nothing executable in {action!r}/{target!r}")

    if mode == "full":
        out["recheck"] = recheck(net, snapshot, target)
        if not out["recheck"]["ok"]:
            return done("REFUSED", "state changed since failure: "
                        + "; ".join(out["recheck"]["changes"]))

    # Routes right before the change, so a failed fix can be undone exactly.
    before = {r: v["path"] for r, v in read_links_routes(net)["routes"].items()}
    t1 = time.monotonic()
    out["exec_output"] = set_path(net, target)   # two `ip route replace`; "" = ok
    out["exec_ms"] = round((time.monotonic() - t1) * 1000)
    out["executed"] = True

    out["postcheck"] = postcheck(net, target, snapshot["state"]["end_to_end"]["loss_pct"])
    pc = out["postcheck"]
    if pc["ok"]:
        return done("RECOVERED", f"on {target}, loss {pc['loss_before_pct']}% -> "
                    f"{pc['loss_after_pct']}%")
    # Same in every mode, so the modes still differ only in gate / re-check.
    out["rollback"] = rb = rollback(net, before)
    undo = (f"rolled back to {rb['to']} (routes {rb['routes']}, loss {rb['loss_pct']}%)"
            if rb["ok"] else f"ROLLBACK FAILED: {rb['note'] or rb['routes']}")
    return done("NOT_RECOVERED", "; ".join(pc["problems"]) + "; " + undo)
