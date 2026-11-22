"""Stage 1 live check. Run inside WSL from the repo root:

    sudo python3 -m network.check

Every PASS/FAIL below is computed from a ping that actually ran.
Exit code is 0 only if every step passed.
"""
import sys
import time

from network.probes import ping
from network.topology import HOST_B_IP, build, link_down, link_loss, reset_all, set_path

results = []


def step(name, net, expect, count=5):
    """Ping hostA -> hostB, print one line, and record whether `expect` held."""
    t0 = time.monotonic()
    r = ping(net["hostA"], HOST_B_IP, count=count)
    ms = (time.monotonic() - t0) * 1000
    ok = expect(r["loss_pct"])
    results.append(ok)
    rtt = f"{r['avg_ms']:.3f} ms" if r["avg_ms"] is not None else "-"
    print(f"[{'PASS' if ok else 'FAIL'}] {name:<44} loss={r['loss_pct']:5.1f}% "
          f"({r['received']}/{r['sent']})  rtt={rtt}  took={ms:.0f} ms")
    return r


def main():
    from mininet.log import setLogLevel
    setLogLevel("warning")

    net = build()
    try:
        r1 = net["r1"]
        print("r1 route:", r1.cmd("ip route show 10.0.2.0/24").strip())
        step("1 healthy network", net, lambda loss: loss == 0)

        link_down(net, "r2-r4")
        step("2 r2-r4 down (primary broken)", net, lambda loss: loss == 100)

        # Preview of S1: the fix the controller will later make.
        set_path(net, "backup")
        print("r1 route:", r1.cmd("ip route show 10.0.2.0/24").strip())
        step("3 r2-r4 down + reroute to backup", net, lambda loss: loss == 0)

        reset_all(net)
        print("r1 route:", r1.cmd("ip route show 10.0.2.0/24").strip())
        step("4 reset_all -> primary again", net, lambda loss: loss == 0)

        link_down(net, "r3-r4")
        step("5 r3-r4 down (backup broken, primary ok)", net, lambda loss: loss == 0)
        reset_all(net)

        # Partial loss: expected round-trip loss is about 51% for 30% each way.
        # Random, so we only require "some but not all" packets lost.
        link_loss(net, "r2-r4", 30)
        step("6 r2-r4 30% loss each way (50 pings)", net,
             lambda loss: 0 < loss < 100, count=50)

        reset_all(net)
        step("7 reset_all after loss", net, lambda loss: loss == 0)
    finally:
        net.stop()

    passed = sum(results)
    print(f"\n{passed}/{len(results)} steps passed")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
