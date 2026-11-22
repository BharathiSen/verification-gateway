"""Stage 3 live check: run T1-T5 on the healthy network and under each fault.

    python3 -m gate.check        (as root inside WSL)

For each condition it prints every test result, then compares the pass/fail
pattern with what that fault should produce. Nothing is assumed: a mismatch
is printed as FAIL with the real values.
"""
import sys

from gate.oam import run_all
from network.topology import build, link_down, link_loss, reset_all

# condition -> (inject, expected T1..T5 passed, expected T2 path health)
CONDITIONS = [
    ("healthy", lambda net: None, [True, True, True, True, True],
     {"primary": True, "backup": True}),
    # r4's route via r2 is deleted by the kernel when r2-r4 goes down, so the
    # routers disagree and T3 fails as well.
    ("r2-r4 down", lambda net: link_down(net, "r2-r4"), [False, False, False, False, True],
     {"primary": False, "backup": True}),
    ("r3-r4 down", lambda net: link_down(net, "r3-r4"), [True, False, True, False, True],
     {"primary": True, "backup": False}),
    ("r2-r4 30% loss", lambda net: link_loss(net, "r2-r4", 30), [False, True, True, True, False],
     {"primary": True, "backup": True}),
]


def main():
    from mininet.log import setLogLevel
    setLogLevel("warning")

    ok_count = 0
    net = build()
    try:
        for name, inject, expected, paths in CONDITIONS:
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
        reset_all(net)
    finally:
        net.stop()

    print(f"\n{ok_count}/{len(CONDITIONS)} conditions matched")
    return 0 if ok_count == len(CONDITIONS) else 1


if __name__ == "__main__":
    sys.exit(main())
