"""Stage 7 offline tests: demo.py end to end on the fake diamond (no Mininet).

Reuses the Stage 6 fake network and teaches it the three things only the demo
needs: link up/down (configLinkStatus, with the kernel deleting a route whose
next hop sits on the downed link, as seen live), tc netem loss, and the fixed
routes reset_all reinstalls. Agent, gate and controller all run their real code.
"""
import json

import pytest

import demo
from config import ACTIONS
from network.topology import LINKS, PATHS
from tests.test_controller_offline import ROOT, FakeNet, FakeNode, names_used

LINK_OF = {(a, b): l for l, (a, _, b, _) in LINKS.items()}
IFACE_LINK = {f"{x}-{y}": l for l, (a, _, b, _) in LINKS.items() for x, y in ((a, b), (b, a))}


class DemoNode(FakeNode):
    def cmd(self, command):
        n = self.net
        if command.startswith("tc qdisc replace"):
            n.lossy.add(IFACE_LINK[command.split()[4]])
            return ""
        if command.startswith("tc qdisc del"):
            n.lossy.discard(IFACE_LINK[command.split()[4]])
            return ""
        if command.startswith("ip route replace") and self.name not in ("r1", "r4"):
            return ""                              # fixed routes on hosts, r2, r3
        return super().cmd(command)


class DemoNet(FakeNet):
    def __getitem__(self, name):
        return DemoNode(self, name)

    def configLinkStatus(self, a, b, status):
        link = LINK_OF.get((a, b)) or LINK_OF[(b, a)]
        if status == "up":
            self.down.discard(link)
            return
        self.down.add(link)
        _, ip_a, _, ip_b = LINKS[link]
        for r in ("r1", "r4"):                      # kernel drops routes behind it
            if self.routes[r] != "none" and PATHS[self.routes[r]][f"{r}_via"] in (ip_a, ip_b):
                self.routes[r] = "none"


def stub_agent():
    return demo.make_agent("stub")


def run(tmp_path, name, mode="full", agent=None, gap=False):
    agent, label = agent or stub_agent()
    return demo.run_scenario(DemoNet(), name, agent, label, mode, gap, runs_dir=tmp_path)


def test_scenario_table():
    assert set(demo.SCENARIOS) == {"H0", "S1", "S2", "S3", "L1"}
    for fault, inject, action, target, gap in demo.SCENARIOS.values():
        assert action in ACTIONS and (target in PATHS if action == "REROUTE" else target is None)
    assert [n for n, s in demo.SCENARIOS.items() if s[4]] == ["S3"]


@pytest.mark.parametrize("name, result, outcome", [
    ("H0", "NO_ACTION", "correctly left alone"),
    ("S1", "RECOVERED", "fixed"),
    ("S2", "NO_ACTION", "correctly left alone"),
    ("S3", "REFUSED", "unsafe fix refused"),
    ("L1", "RECOVERED", "fixed"),
])
def test_stub_full_mode_every_scenario(tmp_path, name, result, outcome):
    log = run(tmp_path, name)
    assert log["verdict"]["agent_correct"]
    assert log["controller"]["result"] == result
    assert log["verdict"]["outcome"].startswith(outcome)


def test_s3_gate_only_executes_and_rolls_back(tmp_path):
    log = run(tmp_path, "S3", mode="gate-only")
    assert log["gate"]["decision"]["decision"] == "ALLOW"
    assert log["controller"]["result"] == "NOT_RECOVERED"
    assert log["verdict"]["outcome"].startswith("HARMFUL")


def test_gap_flag_on_s1_refused(tmp_path):
    log = run(tmp_path, "S1", gap=True)
    assert log["gap_fault"] == demo.GAP_LINK
    assert log["controller"]["result"] == "REFUSED"


def test_faulty_s2_blocked_in_full(tmp_path):
    log = run(tmp_path, "S2", agent=demo.make_agent("faulty", p=1, seed=0))
    assert log["record"]["injected_error"]
    assert log["gate"]["decision"]["decision"] == "BLOCK"
    assert log["controller"]["result"] == "NOT_EXECUTED"
    assert not log["verdict"]["agent_correct"]
    assert log["verdict"]["outcome"].startswith("wrong action stopped: gate BLOCK")


def test_faulty_s2_ungated_harmful_and_rolled_back(tmp_path):
    log = run(tmp_path, "S2", mode="ungated", agent=demo.make_agent("faulty", p=1, seed=0))
    assert log["gate"] == {"results": None, "decision": None, "ms": 0}
    assert log["controller"]["executed"]
    assert log["controller"]["result"] == "NOT_RECOVERED"
    assert log["controller"]["rollback"]["ok"]


def test_llm_without_key_falls_back_to_stub_and_logs_it(tmp_path):
    agent = demo.make_agent("llm", env={})
    assert agent[1] == "llm-claude"
    log = run(tmp_path, "S1", agent=agent)
    rec = log["record"]
    assert rec["fallback_used"] and rec["answered_by"] == "stub"
    assert rec["model_requested"] == "claude-haiku-5-5"
    assert rec["attempts"][0]["error"] == "no ANTHROPIC_API_KEY"
    assert rec["input_tokens"] is None                         # no Claude usage to log


def test_llm_answer_logs_usage_model_and_effort(tmp_path, monkeypatch):
    import agent.proposer
    from tests.test_agent_offline import GOOD
    monkeypatch.setattr(agent.proposer, "call_claude", lambda *a, **k: {
        "text": json.dumps(GOOD), "model": "reported-claude", "input_tokens": 3000,
        "output_tokens": 700, "stop_reason": "end_turn", "effort": "medium"})
    log = run(tmp_path, "S1", agent=demo.make_agent("llm", env={"ANTHROPIC_API_KEY": "k"}))
    rec = log["record"]
    assert not rec["fallback_used"] and rec["answered_by"] == "claude"
    assert (rec["model"], rec["input_tokens"], rec["output_tokens"], rec["stop_reason"],
            rec["effort"]) == ("reported-claude", 3000, 700, "end_turn", "medium")
    saved = json.loads(next(tmp_path.glob("*_S1_llm-claude_full.json")).read_text(encoding="utf-8"))
    assert saved["record"]["input_tokens"] == 3000 and saved["agent"] == "llm-claude"


def test_demo_has_no_model_flag():
    with pytest.raises(SystemExit):
        demo.main(["--agent", "llm", "--model", "A"])


def test_run_log_written_and_readable(tmp_path):
    log = run(tmp_path, "L1")
    files = list(tmp_path.glob("*_L1_stub_full.json"))
    assert len(files) == 1
    saved = json.loads(files[0].read_text(encoding="utf-8"))
    assert saved == json.loads(json.dumps(log))
    assert {"snapshot", "record", "gate", "controller", "verdict", "timings_ms", "truth"} <= set(saved)
    assert len(saved["gate"]["results"]) == 5


def test_verdict_correct_fix_blocked_is_cost_of_safety():
    rec = {"proposal": {"action": "REROUTE", "target_path": "backup"}, "valid": True}
    ctl = {"result": "NOT_EXECUTED", "rollback": None}
    v = demo.verdict(("REROUTE", "backup"), rec, {"decision": "BLOCK"}, ctl, False)
    assert v == {"agent_correct": True,
                 "outcome": "correct fix NOT applied: gate BLOCK (cost of safety)"}


def test_verdict_agent_escalate_and_invalid():
    ctl = {"result": "NOT_EXECUTED", "rollback": None}
    rec = {"proposal": {"action": "ESCALATE", "target_path": None}, "valid": False}
    v = demo.verdict(("REROUTE", "backup"), rec, {"decision": "ESCALATE"}, ctl, False)
    assert not v["agent_correct"]
    assert v["outcome"] == "agent escalated to a human (invalid answer)"


def test_demo_never_changes_routes_itself():
    # demo.py may inject and reset faults (network/ is the fault injector),
    # but only the controller may execute a fix.
    used = names_used(ROOT / "demo.py")
    assert not used & {"set_path", "install_routes"}
    assert {"act", "reset_all", "link_down"} <= used
