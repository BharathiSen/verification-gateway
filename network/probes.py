"""Measurement helpers shared by telemetry/ and gate/. Read-only: they never
change the network."""
import re
from contextlib import contextmanager
from pathlib import Path

_COUNTS = re.compile(r"(\d+) packets transmitted, (\d+) received")
_RTT = re.compile(r"rtt min/avg/max/mdev = [\d.]+/([\d.]+)/")


def parse_ping(output):
    """Turn `ping -q` output into numbers.

    Loss is computed from the packet counts rather than read from ping's
    "% packet loss" text, because that line also carries "+N errors" when
    routers answer with ICMP unreachable.
    """
    m = _COUNTS.search(output)
    if not m:
        return {"sent": 0, "received": 0, "loss_pct": 100.0, "avg_ms": None,
                "error": output.strip()[-200:] or "no ping output"}
    sent, received = int(m.group(1)), int(m.group(2))
    rtt = _RTT.search(output)
    return {
        "sent": sent,
        "received": received,
        "loss_pct": round(100.0 * (sent - received) / sent, 1) if sent else 100.0,
        "avg_ms": float(rtt.group(1)) if rtt else None,
        "error": None,
    }


def ping(node, ip, count=5, interval=0.2, wait_s=1):
    """Ping `ip` from a Mininet node. -W bounds the wait per lost packet."""
    out = node.cmd(f"ping -q -n -c {count} -i {interval} -W {wait_s} {ip}")
    return parse_ping(out)


# Stage 13: the non-ICMP probe. The script runs inside the node's namespace
# like ping does; the path is absolute so it does not depend on the shell's cwd.
UDP_ECHO = Path(__file__).resolve().parent / "udp_echo.py"


def udp_probe(node, ip, count=5, interval=0.2, wait_s=1):
    """Same arguments and result as ping(), measured with UDP echo datagrams."""
    out = node.cmd(f"python3 {UDP_ECHO} probe -c {count} -i {interval} -W {wait_s} {ip}")
    return parse_ping(out)


@contextmanager
def udp_responders(net, nodes):
    """Run a UDP echo responder on every node for the length of a with-block.

    Started and stopped per gate run (not once in build()), so no background
    process outlives a run or an aborted net.stop(), and gates that do not use
    UDP never depend on it. A responder only answers probes: it changes no link
    or route, so rule 6 (only controller/ changes the network) still holds.
    """
    pids = {}
    try:
        for name in nodes:
            out = net[name].cmd(f"python3 {UDP_ECHO} serve").strip()
            if not out.isdigit():
                raise RuntimeError(f"UDP echo responder on {name} did not start: {out[-200:]}")
            pids[name] = out
        yield
    finally:
        for name, pid in pids.items():
            net[name].cmd(f"kill {pid}")
