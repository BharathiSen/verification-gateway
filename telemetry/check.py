"""Stage 2 live check. Run inside WSL from the repo root:

    sudo python3 -m telemetry.check

Prints the collected state for healthy, r2-r4 down and r2-r4 30% loss, with
digests. Every PASS/FAIL is computed from state that was actually collected.
"""
import json
import sys

from network.topology import build, link_down, link_loss, reset_all
from telemetry.state import collect_state, take_snapshot

results = []


def report(name, ok, detail=""):
    results.append(ok)
    print(f"[{'PASS' if ok else 'FAIL'}] {name}  {detail}")


def show(label, snap):
    s = snap["state"]
    print(f"\n--- {label}  digest={snap['digest']}  collect={s['collect_ms']} ms")
    print(json.dumps({k: s[k] for k in ("timestamp", "links", "end_to_end",
                                       "path_in_use", "routes", "off_path_routes")}, indent=2))


def main():
    from mininet.log import setLogLevel
    setLogLevel("warning")

    net = build()
    try:
        healthy = take_snapshot(collect_state(net))
        show("HEALTHY", healthy)
        again = take_snapshot(collect_state(net))
        report("healthy digest is stable across two collections",
               healthy["digest"] == again["digest"], f"{healthy['digest']} vs {again['digest']}")

        link_down(net, "r2-r4")
        down = take_snapshot(collect_state(net))
        show("r2-r4 DOWN", down)
        s = down["state"]
        report("r2-r4 reported down", s["links"]["r2-r4"]["up"] is False)
        report("end-to-end loss is 100%", s["end_to_end"]["loss_pct"] == 100.0,
               f"loss={s['end_to_end']['loss_pct']}%")
        report("digest differs from healthy", down["digest"] != healthy["digest"],
               f"{healthy['digest']} -> {down['digest']}")
        reset_all(net)

        link_loss(net, "r2-r4", 30)
        lossy = take_snapshot(collect_state(net, ping_count=50))
        show("r2-r4 30% LOSS", lossy)
        s = lossy["state"]
        report("all links still reported up", all(v["up"] for v in s["links"].values()))
        report("end-to-end loss is partial", 0 < s["end_to_end"]["loss_pct"] < 100,
               f"loss={s['end_to_end']['loss_pct']}%")
        # By design the digest holds only discrete facts (links, routes), so a
        # loss fault leaves it unchanged; loss is the gate's T5 job.
        report("digest equals healthy (loss is not in the digest)",
               lossy["digest"] == healthy["digest"])
        reset_all(net)
    finally:
        net.stop()

    print(f"\n{sum(results)}/{len(results)} checks passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
