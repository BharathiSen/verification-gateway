"""Stage 1 live check. Run inside WSL from the repo root:

    sudo python3 -m network.check
    sudo VERIFIX_TOPOLOGY=mesh8 python3 -m network.check     (or grid16)

The faulted links come from the topology tables (the default path's last link,
and the last link of the first other path that avoids it), so the same seven
steps run on every topology; on the diamond they are r2-r4 and r3-r4 as before.

Every PASS/FAIL below is computed from a ping that actually ran.
Exit code is 0 only if every step passed.
"""
import sys
import time

from network.probes import ping
from network.topology import (DEFAULT_PATH, HOST_B_IP, HOST_B_NET, PATHS, ROUTERS, build,
                              link_down, link_loss, reset_all, set_path)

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

    first = DEFAULT_PATH
    broken = PATHS[first]["links"][-1]
    second = next(p for p in PATHS if p != first and broken not in PATHS[p]["links"])
    broken2 = PATHS[second]["links"][-1]
    ingress = ROUTERS[0]
    net = build()
    try:
        show = lambda: print(f"{ingress} route:", net[ingress].cmd(f"ip route show {HOST_B_NET}").strip())
        show()
        step("1 healthy network", net, lambda loss: loss == 0)

        link_down(net, broken)
        step(f"2 {broken} down ({first} broken)", net, lambda loss: loss == 100)

        # Preview of S1: the fix the controller will later make.
        set_path(net, second)
        show()
        step(f"3 {broken} down + reroute to {second}", net, lambda loss: loss == 0)

        reset_all(net)
        show()
        step(f"4 reset_all -> {first} again", net, lambda loss: loss == 0)

        link_down(net, broken2)
        step(f"5 {broken2} down ({second} broken, {first} ok)", net, lambda loss: loss == 0)
        reset_all(net)

        # Partial loss: expected round-trip loss is about 51% for 30% each way.
        # Random, so we only require "some but not all" packets lost.
        link_loss(net, broken, 30)
        step(f"6 {broken} 30% loss each way (50 pings)", net,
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
