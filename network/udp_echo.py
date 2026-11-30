"""Stage 13: a UDP echo probe, the gate's non-ICMP alternative to ping.

Run inside a Mininet node (node.cmd), standard library only:

    python3 udp_echo.py serve                          # responder; prints its pid
    python3 udp_echo.py probe -c 10 -i 0.05 -W 1 IP     # like `ping -q -n -c 10 ...`

Why a probe of our own: ICMP is often filtered or rate-limited in real
networks, so a reviewer asks whether the gate's safety depends on ping. UDP
datagrams are what data traffic looks like to a router. iperf3 (installed)
was the alternative, but it measures one-way loss at the server, so its
numbers would not compare with ping's round-trip loss; nc cannot count loss.

The probe prints the same two summary lines as `ping -q`, so
network.probes.parse_ping reads both, and every gate rule stays unchanged.
"""
import os
import select
import socket
import struct
import sys
import time

PORT = 7            # the standard echo port; nothing else listens in the namespaces
SIZE = 56           # ping's default payload, so both probes put the same bytes on a link
_HDR = struct.Struct("!4sId")    # run token, sequence number, send time


def serve(port=PORT):
    """Bind, then fork into the background and print the child's pid.

    The parent exits only after the bind succeeded, so the first probe can
    never hit a responder that is not listening yet (that would count as loss).
    Alternative: start with `&` and poll until it answers: a Python start per
    node per poll.
    """
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("0.0.0.0", port))
    pid = os.fork()
    if pid:
        print(pid, flush=True)
        os._exit(0)
    os.setsid()
    # Detach from the node's shell: a child writing to its pty would mix into
    # the output of the next node.cmd().
    null = os.open(os.devnull, os.O_RDWR)
    for fd in (0, 1, 2):
        os.dup2(null, fd)
    while True:
        data, addr = s.recvfrom(2048)
        s.sendto(data, addr)


def probe(ip, count=10, interval=0.05, wait_s=1.0, port=PORT):
    """Send `count` numbered datagrams `interval` s apart, then wait `wait_s`
    after the last one; count distinct replies that carry this run's token."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    token = os.urandom(4)
    sent_at, rtts = {}, {}
    nxt, i = time.monotonic(), 0
    deadline = None
    while True:
        now = time.monotonic()
        if i < count and now >= nxt:
            t = time.monotonic()
            pkt = _HDR.pack(token, i, t).ljust(SIZE, b"\0")
            try:
                s.sendto(pkt, (ip, port))
            except OSError:
                pass        # "network unreachable": counted as lost, like ping
            sent_at[i] = t
            i, nxt = i + 1, nxt + interval
            if i == count:
                deadline = t + wait_s
            continue
        end = nxt if i < count else deadline
        if now >= end:
            if i == count:
                break
            continue
        r, _, _ = select.select([s], [], [], end - now)
        if not r:
            continue
        try:
            data = s.recv(2048)
        except OSError:
            continue        # ICMP port/host unreachable surfaces here on Linux
        if len(data) < _HDR.size:
            continue
        tok, seq, t_sent = _HDR.unpack_from(data)
        if tok == token and seq in sent_at and seq not in rtts:
            rtts[seq] = (time.monotonic() - t_sent) * 1000
            if len(rtts) == count:
                break       # like ping: done once every reply is in, no idle wait
    got = sorted(rtts.values())
    print(f"{count} packets transmitted, {len(got)} received")
    if got:
        avg = sum(got) / len(got)
        print(f"rtt min/avg/max/mdev = {got[0]:.3f}/{avg:.3f}/{got[-1]:.3f}/0.000 ms")


def main(argv):
    if argv[:1] == ["serve"]:
        serve()
        return 0
    if argv[:1] == ["probe"]:
        opts = dict(zip(argv[1:-1:2], argv[2:-1:2]))
        probe(argv[-1], int(opts.get("-c", 10)), float(opts.get("-i", 0.05)),
              float(opts.get("-W", 1)))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
