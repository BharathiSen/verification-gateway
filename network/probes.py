"""Measurement helpers shared by telemetry/ and gate/. Read-only: they never
change the network."""
import re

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
