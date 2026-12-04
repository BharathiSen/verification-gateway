"""Stage 5: the gate's decision on one agent proposal.

decide(record, results) takes the agent's record (agent/proposer.py) and the
gate's OWN T1-T5 results (gate/oam.py run_all) and returns ALLOW, BLOCK or
ESCALATE with a reason. It never trusts the agent's view of the network: the
rules below read only the gate's measurements. The agent's predictions are
compared with those measurements separately; every mismatch is logged, but
only a mismatch in a test that matters for the action (config.py) can block.

Pure logic, no probes: everything here can be tested without Mininet.
gate/ never imports agent/ or controller/; the record is just a dict.
"""
from config import (ACTIONS, LOSS_HEALTHY_MAX_PCT, LOSS_REROUTE_MIN_PCT,
                    TARGET_LOSS_MAX_PCT, TESTS_THAT_MATTER)
from network.topology import PATHS
from topology_data import resolve_path


def current_path(t3_measured):
    """The path traffic uses, from the gate's own route read (T3).

    r4's route vanishes when its primary link goes down (seen live), so one
    known route is enough. If the decision routers name DIFFERENT known paths,
    routing is inconsistent and we cannot say which path a reroute would leave: None.
    """
    return resolve_path(t3_measured)


def path_loss(t5_measured, path):
    """Highest measured loss on the links of a path. Down links are skipped by
    T5 (they are T2/T4's job), so they do not count here."""
    losses = [t5_measured.get(l, {}).get("loss_pct") for l in PATHS[path]["links"]]
    return max((x for x in losses if x is not None), default=0.0)


def check_reroute(target, cur, t):
    """The REROUTE rules from config.py. Returns (decision, reason)."""
    t2, t5 = t["T2"]["measured"], t["T5"]["measured"]
    if cur is None:
        return "ESCALATE", f"current path unknown ({t['T3']['detail']})"
    if target == cur:
        return "BLOCK", f"target {target} is already the current path"
    if not t2[target]["ok"]:
        return "BLOCK", f"target {target} has an unreachable hop (T2)"
    for link in PATHS[target]["links"]:
        loss = t5.get(link, {}).get("loss_pct")
        # None = T5 skipped it because it is down: not a safe place to move to.
        if loss is None:
            return "BLOCK", f"target link {link} is down (T5 skipped it)"
        if loss > TARGET_LOSS_MAX_PCT:
            return "BLOCK", f"target link {link} loss {loss}% > {TARGET_LOSS_MAX_PCT}% (T5)"
    loss = path_loss(t5, cur)
    if not t2[cur]["ok"]:
        return "ALLOW", f"current {cur} broken (T2), target {target} healthy"
    if loss > LOSS_REROUTE_MIN_PCT:
        return "ALLOW", f"current {cur} loss {loss}% > {LOSS_REROUTE_MIN_PCT}% (T5), " \
                        f"target {target} healthy"
    if loss > LOSS_HEALTHY_MAX_PCT:
        return "ESCALATE", f"grey zone: current {cur} loss {loss}% is between " \
                           f"{LOSS_HEALTHY_MAX_PCT}% and {LOSS_REROUTE_MIN_PCT}%"
    return "BLOCK", f"current {cur} is healthy (loss {loss}%): nothing to fix"


def check_do_nothing(t):
    """DO_NOTHING is confirmed only if the network really looks healthy.

    Otherwise ESCALATE, not BLOCK: "do nothing" is never harmful by itself,
    but a human should look at a network that is not healthy.
    """
    if t["T1"]["passed"] and t["T5"]["passed"]:
        return "ALLOW", f"healthy: {t['T1']['detail']}, {t['T5']['detail']}"
    bad = [f"{i}: {t[i]['detail']}" for i in ("T1", "T5") if not t[i]["passed"]]
    return "ESCALATE", "agent says do nothing, but " + "; ".join(bad)


def compare(expected, t, action, cur):
    """Every prediction the gate measured differently, marked blocking or warning."""
    matter = TESTS_THAT_MATTER[action]
    out = []
    for tid in ("T1", "T3", "T4", "T5"):
        if expected[tid] != t[tid]["passed"]:
            out.append(_mismatch(tid, expected[tid], t[tid]["passed"], tid in matter))
    # T2 is judged per path. Since Stage 15 the agent predicts no overall T2
    # (it was all(T2_paths) anyway and only invited self-contradiction); the
    # per-path comparison below covers every case the overall value could.
    for path in PATHS:
        pred, meas = expected["T2_paths"][path], t["T2"]["measured"][path]["ok"]
        if pred == meas:
            continue
        m = _mismatch(f"T2.{path}", pred, meas, "T2" in matter)
        # User decision (Stage 5): T2 is reachability only, so under heavy loss
        # it says "ok" while T5 shows the loss. A wrong guess about the CURRENT
        # path's T2 does not change whether a reroute is justified when the
        # gate's own T5 already shows that path above the reroute threshold.
        if m["blocking"] and action == "REROUTE" and path == cur and \
                path_loss(t["T5"]["measured"], path) > LOSS_REROUTE_MIN_PCT:
            m["blocking"] = False
            m["note"] = f"current path lossy > {LOSS_REROUTE_MIN_PCT}% in T5, reroute justified by loss"
        out.append(m)
    return out


def _mismatch(test, predicted, measured, blocking):
    return {"test": test, "predicted": predicted, "measured": measured,
            "blocking": blocking, "note": ""}


def decide(record, results):
    """ALLOW | BLOCK | ESCALATE for one proposal, given the gate's T1-T5 results.

    Order: invalid proposal -> ESCALATE; action not allowed -> BLOCK;
    ESCALATE -> ESCALATE; then the action's rules and the prediction check.
    If both have something to say, the stricter one wins:
    BLOCK > ESCALATE > ALLOW (all reasons are kept in the result).
    """
    t = {r["id"]: r for r in results}
    p = record["proposal"]
    action, target = p.get("action"), p.get("target_path")
    cur = current_path(t["T3"]["measured"])
    out = {"action": action, "target_path": target, "current_path": cur,
           "mismatches": [], "blocking": [], "warnings": []}

    if not record["valid"]:
        return dict(out, decision="ESCALATE",
                    reason="invalid proposal: " + "; ".join(record["errors"]))
    # Compare against tuples, not the dict: `in dict` hashes the value, so a
    # list from a record that skipped validation would crash instead of BLOCK.
    if action not in ACTIONS or (action == "REROUTE" and target not in tuple(PATHS)):
        return dict(out, decision="BLOCK", reason=f"action {action!r}/{target!r} not allowed")

    mm = compare(p["expected_test_results"], t, action, cur)
    out["mismatches"] = mm
    out["blocking"] = [m["test"] for m in mm if m["blocking"]]
    out["warnings"] = [m["test"] for m in mm if not m["blocking"]]

    if action == "ESCALATE":
        return dict(out, decision="ESCALATE", reason="agent escalated: " + p["reasoning"])
    rule, why = check_reroute(target, cur, t) if action == "REROUTE" else check_do_nothing(t)
    if rule == "BLOCK":
        return dict(out, decision="BLOCK", reason=why)
    if out["blocking"]:
        return dict(out, decision="BLOCK", reason="prediction wrong on a test that matters: "
                    + ", ".join(out["blocking"]) + f" (rules alone: {rule}, {why})")
    return dict(out, decision=rule, reason=why)


def decide_t1_only(record, results):
    """Baseline gate (Stage 13): the same rule order as decide(), but T1 (the
    end-to-end ping) is the only measurement it has.

    REROUTE is allowed whenever end-to-end loss says something is wrong: it
    cannot see whether the target path works, or which path is current. That
    blindness is what this baseline measures. The prediction check is the
    fixed table restricted to T1 (only a DO_NOTHING can be blocked by it), so
    the difference from the full gate is the missing tests, nothing else.
    Alternative: no prediction check at all: then the comparison would mix
    "fewer tests" with "no predictions".
    """
    t1 = {r["id"]: r for r in results}["T1"]
    p = record["proposal"]
    action, target = p.get("action"), p.get("target_path")
    out = {"action": action, "target_path": target, "current_path": None,
           "mismatches": [], "blocking": [], "warnings": []}
    if not record["valid"]:
        return dict(out, decision="ESCALATE",
                    reason="invalid proposal: " + "; ".join(record["errors"]))
    if action not in ACTIONS or (action == "REROUTE" and target not in tuple(PATHS)):
        return dict(out, decision="BLOCK", reason=f"action {action!r}/{target!r} not allowed")
    if p["expected_test_results"]["T1"] != t1["passed"]:
        m = _mismatch("T1", p["expected_test_results"]["T1"], t1["passed"],
                      "T1" in TESTS_THAT_MATTER[action])
        out["mismatches"] = [m]
        out["blocking" if m["blocking"] else "warnings"] = ["T1"]
    if action == "ESCALATE":
        return dict(out, decision="ESCALATE", reason="agent escalated: " + p["reasoning"])
    loss = t1["measured"]["loss_pct"]
    if action == "DO_NOTHING":
        rule, why = ("ALLOW", f"healthy: {t1['detail']}") if t1["passed"] else \
            ("ESCALATE", f"agent says do nothing, but T1: {t1['detail']}")
    elif loss > LOSS_REROUTE_MIN_PCT:
        rule, why = "ALLOW", f"end-to-end loss {loss}% > {LOSS_REROUTE_MIN_PCT}% (T1); " \
                             f"target {target} not checked (T1-only gate)"
    elif loss > LOSS_HEALTHY_MAX_PCT:
        rule, why = "ESCALATE", f"grey zone: end-to-end loss {loss}% is between " \
                                f"{LOSS_HEALTHY_MAX_PCT}% and {LOSS_REROUTE_MIN_PCT}%"
    else:
        rule, why = "BLOCK", f"end-to-end loss {loss}% (T1): nothing to fix"
    if rule == "BLOCK":
        return dict(out, decision="BLOCK", reason=why)
    if out["blocking"]:
        return dict(out, decision="BLOCK", reason="prediction wrong on a test that matters: "
                    f"T1 (rules alone: {rule}, {why})")
    return dict(out, decision=rule, reason=why)


# Which decision function each gate (gate.oam.GATES) uses. The udp gate keeps
# the full rules: only its probes differ.
DECIDERS = {"full": decide, "udp": decide, "t1": decide_t1_only}
