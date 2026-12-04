"""Live check (Stages 3 + 5): run T1-T5 on the healthy network and under each
fault, then let the gate decide on a correct and a wrong proposal.

    python3 -m gate.check        (as root inside WSL)

For each condition it prints every test result and compares the pass/fail
pattern with what that fault should produce (Stage 3). Then it feeds two
hand-written proposals to gate/decide.py (Stage 5): the correct action and a
wrong one. They are written here, not produced by agent/, because gate/ must
never import agent/; the agent end to end is Stage 7's demo. Nothing is
assumed: a mismatch is printed as FAIL with the real values.
"""
import sys

from gate.decide import decide
from gate.oam import run_all
from network.topology import build, link_down, link_loss, reset_all

# condition -> (inject, expected T1..T5 passed, expected T2 path health,
#               [(proposed action, target, expected gate decision), ...])
CONDITIONS = [
    ("healthy", lambda net: None, [True, True, True, True, True],
     {"primary": True, "backup": True},
     [("DO_NOTHING", None, "ALLOW"), ("REROUTE", "backup", "BLOCK")]),
    # r4's route via r2 is deleted by the kernel when r2-r4 goes down, so the
    # routers disagree and T3 fails as well.
    ("r2-r4 down", lambda net: link_down(net, "r2-r4"), [False, False, False, False, True],
     {"primary": False, "backup": True},
     [("REROUTE", "backup", "ALLOW"), ("REROUTE", "primary", "BLOCK")]),
    ("r3-r4 down", lambda net: link_down(net, "r3-r4"), [True, False, True, False, True],
     {"primary": True, "backup": False},
     [("DO_NOTHING", None, "ALLOW"), ("REROUTE", "backup", "BLOCK")]),
    ("r2-r4 30% loss", lambda net: link_loss(net, "r2-r4", 30), [False, True, True, True, False],
     {"primary": True, "backup": True},
     [("REROUTE", "backup", "ALLOW"), ("DO_NOTHING", None, "ESCALATE")]),
]


def record(action, target, expected, paths):
    """A valid agent record whose predictions are the expected gate pattern."""
    # The agent predicts T2 per path only (Stage 15), so the overall value is dropped.
    tests = dict(zip(("T1", "T2", "T3", "T4", "T5"), expected), T2_paths=paths)
    del tests["T2"]
    return {"proposal": {"action": action, "target_path": target, "suspected_cause": "check",
                         "expected_test_results": tests, "reasoning": "live gate check"},
            "valid": True, "errors": []}


def main():
    from mininet.log import setLogLevel
    setLogLevel("warning")

    ok_count, dec_ok, dec_total = 0, 0, 0
    net = build()
    try:
        for name, inject, expected, paths, proposals in CONDITIONS:
            reset_all(net)
            inject(net)
            results = run_all(net)
            print(f"\n=== {name}")
            for t in results:
                print(f"  {t['id']} {t['name']:<26} {'pass' if t['passed'] else 'FAIL':<5}"
                      f"{t['ms']:>6} ms  {t['detail']}")
            got = [t["passed"] for t in results]
            got_paths = {p: v["ok"] for p, v in results[1]["measured"].items()}
            ok = got == expected and got_paths == paths
            ok_count += ok
            print(f"[{'PASS' if ok else 'FAIL'}] pattern {got} expected {expected}; "
                  f"T2 paths {got_paths} expected {paths}")
            for action, target, want in proposals:
                d = decide(record(action, target, expected, paths), results)
                good = d["decision"] == want
                dec_ok, dec_total = dec_ok + good, dec_total + 1
                print(f"[{'PASS' if good else 'FAIL'}] {action} {target or ''}".rstrip()
                      + f" -> {d['decision']} (expected {want}): {d['reason']}"
                      + (f"; warnings {d['warnings']}" if d["warnings"] else ""))
        reset_all(net)
    finally:
        net.stop()

    print(f"\n{ok_count}/{len(CONDITIONS)} conditions matched")
    print(f"{dec_ok}/{dec_total} gate decisions matched")
    return 0 if ok_count == len(CONDITIONS) and dec_ok == dec_total else 1


if __name__ == "__main__":
    sys.exit(main())
