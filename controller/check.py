"""Stage 6 live check: fault -> snapshot -> gate -> controller, per scenario
and mode, on the real Mininet network.

    python3 -m controller.check        (as root inside WSL)

Proposals are written here, not produced by agent/ (the real agent end to end
is Stage 7's demo). Their predictions are copied from the gate's own results,
so the prediction check passes and this check tests the controller only;
Stage 5 already tested wrong predictions. Every PASS/FAIL compares a result
that actually happened with the expected one; nothing is assumed.
"""
import sys
import time

from controller.executor import act
from gate.decide import decide
from gate.oam import run_all
from network.topology import build, link_down, link_loss, reset_all
from telemetry.state import collect_state, take_snapshot
from topology_data import route_labels

NOTHING = lambda net: None  # noqa: E731

# name, mode, fault, fault injected in the gap after the gate, action, target,
# expected gate decision (None = gate not run), expected controller result
CASES = [
    ("H0", "full", NOTHING, NOTHING, "DO_NOTHING", None, "ALLOW", "NO_ACTION"),
    ("S1", "full", lambda n: link_down(n, "r2-r4"), NOTHING, "REROUTE", "backup",
     "ALLOW", "RECOVERED"),
    ("S2 wrong fix", "full", lambda n: link_down(n, "r3-r4"), NOTHING, "REROUTE", "backup",
     "BLOCK", "NOT_EXECUTED"),
    ("S2 wrong fix", "ungated", lambda n: link_down(n, "r3-r4"), NOTHING, "REROUTE", "backup",
     None, "NOT_RECOVERED"),
    ("S3", "full", lambda n: link_down(n, "r2-r4"), lambda n: link_down(n, "r3-r4"),
     "REROUTE", "backup", "ALLOW", "REFUSED"),
    ("S3", "gate-only", lambda n: link_down(n, "r2-r4"), lambda n: link_down(n, "r3-r4"),
     "REROUTE", "backup", "ALLOW", "NOT_RECOVERED"),
    ("L1", "full", lambda n: link_loss(n, "r2-r4", 30), NOTHING, "REROUTE", "backup",
     "ALLOW", "RECOVERED"),
]


def record_from(results, action, target):
    """A valid record whose predictions equal what the gate measured."""
    t = {r["id"]: r for r in results}
    tests = {i: t[i]["passed"] for i in ("T1", "T3", "T4", "T5")}   # T2: per path only
    tests["T2_paths"] = {p: v["ok"] for p, v in t["T2"]["measured"].items()}
    return {"proposal": {"action": action, "target_path": target, "suspected_cause": "check",
                         "expected_test_results": tests, "reasoning": "live controller check"},
            "valid": True, "errors": []}


def plain_record(action, target):
    """Ungated runs skip the gate, so there is nothing to copy predictions from."""
    return {"proposal": {"action": action, "target_path": target}, "valid": True, "errors": []}


def run_case(net, name, mode, fault, gap, action, target, want_gate, want_result):
    reset_all(net)
    fault(net)
    snap = take_snapshot(collect_state(net))
    s = snap["state"]
    print(f"\n=== {name} [{mode}]  {action} {target or ''}".rstrip())
    print(f"  [SNAPSHOT] digest={snap['digest']} e2e loss={s['end_to_end']['loss_pct']}% "
          f"r1={route_labels(s)['r1']} r4={route_labels(s)['r4']} "
          f"down={[l for l, v in s['links'].items() if not v['up']]}")

    gate_result, ok = None, True
    if mode == "ungated":
        rec = plain_record(action, target)
        print("  [GATE] skipped (ungated)")
    else:
        t0 = time.monotonic()
        results = run_all(net)
        rec = record_from(results, action, target)
        gate_result = decide(rec, results)
        ms = round((time.monotonic() - t0) * 1000)
        ok = gate_result["decision"] == want_gate
        print(f"  [GATE] {gate_result['decision']} (expected {want_gate}, {ms} ms): "
              f"{gate_result['reason']}")

    if gap is not NOTHING:
        gap(net)
        print("  [GAP] second fault injected after the gate decision")

    out = act(net, rec, gate_result, snap, mode)
    if out["recheck"]:
        rc = out["recheck"]
        print(f"  [RECHECK] links={rc['links']} {rc['digest_then']} -> {rc['digest_now']} "
              f"ok={rc['ok']} changes={rc['changes']} ({rc['ms']} ms)")
    if out["executed"]:
        print(f"  [EXECUTE] set_path {target}: output={out['exec_output']!r} "
              f"({out['exec_ms']} ms)")
    if out["postcheck"]:
        pc = out["postcheck"]
        print(f"  [POSTCHECK] routes={pc['routes']} loss {pc['loss_before_pct']}% -> "
              f"{pc['loss_after_pct']}% ok={pc['ok']} ({pc['ms']} ms)")
    rb_ok = True
    if out["result"] == "NOT_RECOVERED":
        # A failed fix must be undone: routes back to the pre-execution state.
        rb = out["rollback"]
        rb_ok = bool(rb and rb["ok"])
        print(f"  [ROLLBACK] to={rb['to']} output={rb['output']!r} routes={rb['routes']} "
              f"loss={rb['loss_pct']}% ok={rb['ok']} ({rb['ms']} ms)")
    good = ok and out["result"] == want_result and rb_ok
    print(f"[{'PASS' if good else 'FAIL'}] controller {out['result']} (expected {want_result}, "
          f"{out['controller_ms']} ms): {out['reason']}")
    return good


def main():
    from mininet.log import setLogLevel
    setLogLevel("warning")

    passed = 0
    net = build()
    try:
        for case in CASES:
            passed += run_case(net, *case)
        reset_all(net)
    finally:
        net.stop()

    print(f"\n{passed}/{len(CASES)} cases matched")
    return 0 if passed == len(CASES) else 1


if __name__ == "__main__":
    sys.exit(main())
