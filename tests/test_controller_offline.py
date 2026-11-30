"""Stage 6 offline tests: the controller against a fake diamond (no Mininet).

The fake keeps a separate route per router (r4's can be "none", as live after
r2-r4 goes down), executes `ip route replace` and answers pings from that
model, so re-check, execution and post-check all run their real code.
"""
import ast
from pathlib import Path

import pytest

from controller.executor import act, recheck_links
from network.topology import HOST_B_IP, LINKS, PATHS
from telemetry.state import collect_state, take_snapshot
from tests.test_gate_oam_offline import FAR_END, ping_out

ROOT = Path(__file__).resolve().parent.parent
VIA = {(r, p[f"{r}_via"]): name for name, p in PATHS.items() for r in ("r1", "r4")}


class FakeNode:
    def __init__(self, net, name):
        self.net, self.name = net, name

    def cmd(self, command):
        n = self.net
        if command.startswith("ip -br link show dev "):
            ifname = command.split()[-1]
            down = any(ifname in (f"{a}-{b}", f"{b}-{a}")
                       for l, (a, _, b, _) in LINKS.items() if l in n.down)
            flags = "<BROADCAST,MULTICAST>" if down else "<BROADCAST,MULTICAST,UP,LOWER_UP>"
            return f"{ifname}@if2  X  aa:bb:cc:dd:ee:ff {flags}\n"
        if command.startswith("ip route show"):
            path = n.routes[self.name]
            return "" if path == "none" else f"x via {PATHS[path][self.name + '_via']} dev y\n"
        if command.startswith("ip route replace"):
            n.executed.append((self.name, command))
            via = command.split()[-1]
            # Live, the kernel refuses a next hop behind a down link (seen in
            # the Stage 6 live check) and leaves the old route in place.
            if any(via in (ia, ib) for l, (_, ia, _, ib) in LINKS.items() if l in n.down):
                return "Error: Nexthop has invalid gateway.\n"
            n.routes[self.name] = VIA[(self.name, via)]
            return ""
        if command.startswith("ping"):
            parts = command.split()
            count, dst = int(parts[parts.index("-c") + 1]), parts[-1]
            if self.name == "hostA" and dst == HOST_B_IP:
                if "none" in n.routes.values():
                    return ping_out(count, 0)
                # Forward along r1's path, back along r4's path.
                links = PATHS[n.routes["r1"]]["links"] + PATHS[n.routes["r4"]]["links"]
            else:
                links = [FAR_END[dst]]
            if any(l in n.down for l in links):
                return ping_out(count, 0)
            if any(l in n.lossy for l in links):
                return ping_out(count, count // 2)
            return ping_out(count, count)
        raise AssertionError(command)


class FakeNet:
    def __init__(self, down=(), lossy=(), r1="primary", r4="primary"):
        self.down, self.lossy = set(down), set(lossy)
        self.routes = {"r1": r1, "r4": r4}
        self.executed = []

    def __getitem__(self, name):
        return FakeNode(self, name)


def s1():
    return FakeNet(down={"r2-r4"}, r4="none")    # r4 loses its route, as live


def record(action, target=None):
    return {"proposal": {"action": action, "target_path": target}, "valid": True, "errors": []}


def allow(action, target=None, decision="ALLOW"):
    return {"decision": decision, "action": action, "target_path": target}


def snap(net):
    return take_snapshot(collect_state(net, ping_count=10))


# --- full mode: the demo scenarios --------------------------------------

def test_s1_full_recovers():
    net = s1()
    out = act(net, record("REROUTE", "backup"), allow("REROUTE", "backup"), snap(net), "full")
    assert out["result"] == "RECOVERED", out["reason"]
    assert out["recheck"]["ok"] and out["executed"]
    assert net.routes == {"r1": "backup", "r4": "backup"}
    assert out["postcheck"]["loss_before_pct"] == 100.0
    assert out["postcheck"]["loss_after_pct"] == 0.0


def test_s3_link_drops_in_gap_refused():
    net = s1()
    s = snap(net)
    net.down.add("r3-r4")                         # backup breaks after the gate said ALLOW
    out = act(net, record("REROUTE", "backup"), allow("REROUTE", "backup"), s, "full")
    assert out["result"] == "REFUSED"
    assert out["recheck"]["changes"] == ["link r3-r4: up -> down"]
    assert not out["executed"] and net.executed == []


def test_s3_gate_only_executes_and_fails():
    net = s1()
    s = snap(net)
    net.down.add("r3-r4")
    out = act(net, record("REROUTE", "backup"), allow("REROUTE", "backup"), s, "gate-only")
    assert out["recheck"] is None and out["executed"]
    assert out["result"] == "NOT_RECOVERED"
    assert out["postcheck"]["loss_after_pct"] == 100.0


def test_route_change_in_gap_refused():
    net = s1()
    s = snap(net)
    net.routes["r1"] = "backup"                   # someone else already moved r1
    out = act(net, record("REROUTE", "backup"), allow("REROUTE", "backup"), s, "full")
    assert out["result"] == "REFUSED"
    assert out["recheck"]["changes"] == ["route r1: primary -> backup"]


def test_unrelated_link_change_not_refused():
    # L1: the fix depends on the backup links only. r1-r2 (primary) going down
    # in the gap does not make the reroute unsafe, so the narrowed re-check passes.
    net = FakeNet(lossy={"r2-r4"})
    s = snap(net)
    net.down.add("r1-r2")
    out = act(net, record("REROUTE", "backup"), allow("REROUTE", "backup"), s, "full")
    assert out["recheck"]["links"] == ["r1-r3", "r3-r4"]
    assert out["result"] == "RECOVERED"


def test_recheck_links_target_plus_failed():
    assert recheck_links(s1_state(), "backup") == ["r1-r3", "r2-r4", "r3-r4"]


def s1_state():
    return collect_state(s1(), ping_count=10)


def test_l1_full_recovers_loss_dropped():
    net = FakeNet(lossy={"r2-r4"})
    out = act(net, record("REROUTE", "backup"), allow("REROUTE", "backup"), snap(net), "full")
    assert out["result"] == "RECOVERED"
    assert out["postcheck"]["loss_before_pct"] == 50.0
    assert out["postcheck"]["loss_after_pct"] == 0.0


# --- the gate's decision is respected -----------------------------------

@pytest.mark.parametrize("decision", ["BLOCK", "ESCALATE"])
@pytest.mark.parametrize("mode", ["full", "gate-only"])
def test_not_allowed_never_executes(decision, mode):
    net = FakeNet(down={"r3-r4"})                  # S2 with a wrong REROUTE backup
    out = act(net, record("REROUTE", "backup"), allow("REROUTE", "backup", decision),
              snap(net), mode)
    assert out["result"] == "NOT_EXECUTED" and net.executed == []


def test_missing_gate_result_never_executes():
    net = s1()
    out = act(net, record("REROUTE", "backup"), None, snap(net), "full")
    assert out["result"] == "NOT_EXECUTED" and net.executed == []


def test_gate_result_for_other_proposal_not_executed():
    net = s1()
    out = act(net, record("REROUTE", "primary"), allow("REROUTE", "backup"), snap(net), "full")
    assert out["result"] == "NOT_EXECUTED" and net.executed == []


def test_do_nothing_allowed_is_no_action():
    net = FakeNet()
    out = act(net, record("DO_NOTHING"), allow("DO_NOTHING"), snap(net), "full")
    assert out["result"] == "NO_ACTION" and net.executed == []


# --- ungated mode: no gate, no re-check ---------------------------------

def test_ungated_executes_unsafe_reroute():
    # S2 (backup broken, primary fine): a wrong REROUTE backup breaks the network.
    net = FakeNet(down={"r3-r4"})
    out = act(net, record("REROUTE", "backup"), None, snap(net), "ungated")
    assert out["executed"] and out["recheck"] is None and out["gate_decision"] is None
    assert out["result"] == "NOT_RECOVERED"


def test_ungated_escalate_not_executed():
    net = s1()
    out = act(net, record("ESCALATE"), None, snap(net), "ungated")
    assert out["result"] == "NOT_EXECUTED" and net.executed == []


@pytest.mark.parametrize("target", [["backup"], {"p": 1}, "r3", None])
def test_ungated_odd_target_not_executed_no_crash(target):
    net = s1()
    out = act(net, record("REROUTE", target), None, snap(net), "ungated")
    assert out["result"] == "NOT_EXECUTED" and net.executed == []


def test_reroute_onto_lossy_path_not_recovered():
    net = FakeNet(lossy={"r2-r4", "r3-r4"})
    out = act(net, record("REROUTE", "backup"), None, snap(net), "ungated")
    assert out["result"] == "NOT_RECOVERED"
    assert any("loss 50.0%" in p for p in out["postcheck"]["problems"])


def test_healthy_reroute_is_not_recovery():
    # Loss 0% before and after: nothing was fixed, so it must not count as RECOVERED.
    net = FakeNet()
    out = act(net, record("REROUTE", "backup"), None, snap(net), "ungated")
    assert out["result"] == "NOT_RECOVERED"
    assert out["postcheck"]["problems"] == ["loss did not drop (0.0% -> 0.0%)"]


# --- rollback after a failed post-check ----------------------------------

def test_recovered_has_no_rollback():
    net = s1()
    out = act(net, record("REROUTE", "backup"), allow("REROUTE", "backup"), snap(net), "full")
    assert out["result"] == "RECOVERED" and out["rollback"] is None


def test_ungated_unsafe_reroute_rolled_back():
    # S2: r1 moves to backup, r4's change fails (r3-r4 down) -> half-applied.
    net = FakeNet(down={"r3-r4"})
    out = act(net, record("REROUTE", "backup"), None, snap(net), "ungated")
    assert "Nexthop has invalid gateway" in out["exec_output"]
    # The harm stays in the log: post-check numbers are from before the rollback.
    assert out["postcheck"]["routes"] == {"r1": "backup", "r4": "primary"}
    assert out["postcheck"]["loss_after_pct"] == 100.0
    rb = out["rollback"]
    assert rb["ok"] and rb["to"] == "primary" and rb["loss_pct"] == 0.0
    assert net.routes == {"r1": "primary", "r4": "primary"}
    assert out["result"] == "NOT_RECOVERED" and "rolled back to primary" in out["reason"]


def test_gate_only_s3_rolled_back_to_previous_state():
    # r4 had no route before (r2-r4 down), and cannot get one back: that IS the old state.
    net = s1()
    s = snap(net)
    net.down.add("r3-r4")
    out = act(net, record("REROUTE", "backup"), allow("REROUTE", "backup"), s, "gate-only")
    rb = out["rollback"]
    assert rb["ok"] and rb["routes"] == {"r1": "primary", "r4": "none"}
    assert net.routes == {"r1": "primary", "r4": "none"}


def test_needless_reroute_rolled_back():
    net = FakeNet()
    out = act(net, record("REROUTE", "backup"), None, snap(net), "ungated")
    assert out["result"] == "NOT_RECOVERED" and out["rollback"]["ok"]
    assert net.routes == {"r1": "primary", "r4": "primary"}


def test_no_known_previous_path_reported_not_hidden():
    # Neither router had a route, and the reroute fails (r3-r4 down): there is
    # no previous path to restore, which must be reported, not hidden.
    net = FakeNet(down={"r3-r4"}, r1="none", r4="none")
    out = act(net, record("REROUTE", "backup"), None, snap(net), "ungated")
    assert out["result"] == "NOT_RECOVERED"
    assert out["rollback"]["ok"] is False and out["rollback"]["to"] is None
    assert "ROLLBACK FAILED" in out["reason"]


def test_unknown_mode_rejected():
    with pytest.raises(ValueError):
        act(FakeNet(), record("DO_NOTHING"), None, snap(FakeNet()), "yolo")


# --- boundaries: who may change the network ------------------------------

NETWORK_CHANGERS = {"set_path", "install_routes", "link_down", "link_loss", "node_down",
                    "reset_all"}


def names_used(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    names |= {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    names |= {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names}
    return names


def test_only_controller_changes_the_network():
    # Live check scripts inject faults on purpose (network/ holds the fault
    # injector used by the demo); the logic modules must never change anything.
    logic = [p for d in ("agent", "gate", "telemetry", "controller")
             for p in (ROOT / d).glob("*.py") if p.name != "check.py"]
    assert len(logic) >= 10, logic                # never pass by finding nothing
    for p in logic:
        allowed = {"set_path"} if p == ROOT / "controller" / "executor.py" else set()
        bad = (names_used(p) & NETWORK_CHANGERS) - allowed
        assert not bad, f"{p.relative_to(ROOT)} uses {bad}"


def test_controller_never_imports_agent_or_gate():
    for p in (ROOT / "controller").glob("*.py"):
        if p.name == "check.py":                  # the live check may build gate decisions
            continue
        tree = ast.parse(p.read_text(encoding="utf-8"))
        mods = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import)
                for a in n.names}
        mods |= {n.module.split(".")[0] for n in ast.walk(tree)
                 if isinstance(n, ast.ImportFrom) and n.module}
        assert not mods & {"agent", "gate"}, f"{p.name} imports {mods & {'agent', 'gate'}}"
