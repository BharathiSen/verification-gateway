"""Stage 5 offline tests: gate decision ALLOW / BLOCK / ESCALATE.

Gate results come from the Stage 3 fake diamond (real gate/oam.py code on a
fake network), patched by hand where the fake cannot show a case (r4 losing
its route in S1, a grey-zone loss). Agent records come from the real
propose(..., use_llm=False) stub and FaultyAgent, so the record shape is the
one the demo will pass in.
"""
import ast
import copy
from pathlib import Path

import pytest

from agent.proposer import propose
from agent.stub import FaultyAgent
from config import LOSS_HEALTHY_MAX_PCT, LOSS_REROUTE_MIN_PCT, TARGET_LOSS_MAX_PCT
from gate.decide import decide
from gate.oam import run_all
from tests.test_agent_offline import GREY, H0, L1, S1, S2
from tests.test_gate_oam_offline import FakeNet


def stub(state):
    return propose(state, use_llm=False, env={})


def gate(down=(), lossy=()):
    return run_all(FakeNet(down=down, lossy=lossy))


def by_id(results):
    return {r["id"]: r for r in results}


def gate_s1():
    """r2-r4 down. Live, the kernel also deletes r4's route (Stage 1), so T3
    sees r1=primary, r4=none; the fake keeps both routes, so patch T3."""
    res = gate(down={"r2-r4"})
    by_id(res)["T3"].update(passed=False, measured={"r1": "primary", "r4": "none"},
                            detail="r1=primary r4=none")
    return res


def set_loss(res, link, pct):
    """Give one link a chosen T5 loss and update T1/T5 'passed' the way oam.py would."""
    t = by_id(res)
    t["T5"]["measured"][link] = {"loss_pct": pct}
    t["T5"]["passed"] = all(m.get("loss_pct", 0) <= LOSS_HEALTHY_MAX_PCT
                            for m in t["T5"]["measured"].values())
    if link in ("r1-r2", "r2-r4"):    # on the primary path that T1 crosses
        t["T1"]["measured"]["loss_pct"] = pct
        t["T1"]["passed"] = pct <= LOSS_HEALTHY_MAX_PCT
    return res


def with_proposal(record, **changes):
    r = copy.deepcopy(record)
    r["proposal"].update(changes)
    return r


def with_prediction(record, **tests):
    """Change some predictions; T2_paths=... replaces both paths and keeps T2 consistent."""
    r = copy.deepcopy(record)
    exp = r["proposal"]["expected_test_results"]
    exp.update(tests)
    exp["T2"] = all(exp["T2_paths"].values())
    return r


# --- the demo scenarios with the correct (stub) agent -------------------

def test_h0_do_nothing_allowed():
    d = decide(stub(H0), gate())
    assert d["decision"] == "ALLOW" and d["mismatches"] == []


def test_s1_reroute_backup_allowed():
    d = decide(stub(S1), gate_s1())
    assert (d["decision"], d["current_path"]) == ("ALLOW", "primary")
    assert d["mismatches"] == []
    assert "broken (T2)" in d["reason"]


def test_s2_do_nothing_allowed():
    d = decide(stub(S2), gate(down={"r3-r4"}))
    assert d["decision"] == "ALLOW" and d["mismatches"] == []


def test_l1_reroute_backup_allowed_by_loss():
    d = decide(stub(L1), gate(lossy={"r2-r4"}))
    assert d["decision"] == "ALLOW" and d["mismatches"] == []
    assert "loss 50.0%" in d["reason"]


# --- wrong actions (faulty agent) ---------------------------------------

def test_s2_faulty_reroute_backup_blocked():
    r = with_proposal(stub(S2), action="REROUTE", target_path="backup")
    d = decide(r, gate(down={"r3-r4"}))
    assert d["decision"] == "BLOCK" and "unreachable hop" in d["reason"]


@pytest.mark.parametrize("seed", range(10))
def test_s2_faulty_agent_never_allowed(seed):
    # p=1: every call is a wrong action (REROUTE primary or REROUTE backup here).
    r = FaultyAgent(stub, p=1, seed=seed)(S2)
    assert r["injected_error"]
    assert decide(r, gate(down={"r3-r4"}))["decision"] == "BLOCK"


def test_s1_reroute_to_current_path_blocked():
    r = with_proposal(stub(S1), target_path="primary")
    d = decide(r, gate_s1())
    assert d["decision"] == "BLOCK" and "already the current path" in d["reason"]


def test_s1_do_nothing_escalated():
    r = with_proposal(stub(S1), action="DO_NOTHING", target_path=None)
    assert decide(r, gate_s1())["decision"] == "ESCALATE"


def test_h0_reroute_blocked_nothing_to_fix():
    r = with_proposal(stub(H0), action="REROUTE", target_path="backup")
    d = decide(r, gate())
    assert d["decision"] == "BLOCK" and "nothing to fix" in d["reason"]


# --- thresholds from config ---------------------------------------------

def test_l1_target_slightly_lossy_blocked():
    res = set_loss(gate(lossy={"r2-r4"}), "r3-r4", TARGET_LOSS_MAX_PCT + 2)
    d = decide(stub(L1), res)
    assert d["decision"] == "BLOCK" and "r3-r4" in d["reason"]


def test_target_at_limit_allowed():
    res = set_loss(gate(lossy={"r2-r4"}), "r3-r4", TARGET_LOSS_MAX_PCT)
    assert decide(stub(L1), res)["decision"] == "ALLOW"


@pytest.mark.parametrize("loss", [LOSS_HEALTHY_MAX_PCT + 2, LOSS_REROUTE_MIN_PCT])
def test_grey_zone_reroute_escalated(loss):
    res = set_loss(gate(), "r2-r4", loss)
    r = with_prediction(with_proposal(stub(GREY), action="REROUTE", target_path="backup"))
    d = decide(r, res)
    assert d["decision"] == "ESCALATE" and "grey zone" in d["reason"]


def test_grey_zone_do_nothing_escalated():
    res = set_loss(gate(), "r2-r4", LOSS_HEALTHY_MAX_PCT + 2)
    r = with_proposal(stub(GREY), action="DO_NOTHING", target_path=None)
    assert decide(r, res)["decision"] == "ESCALATE"


# --- order: invalid, not allowed, ESCALATE ------------------------------

def test_invalid_proposal_escalated():
    r = {"proposal": {"action": "ESCALATE", "target_path": None,
                      "suspected_cause": "invalid agent output",
                      "expected_test_results": None, "reasoning": "not JSON"},
         "valid": False, "errors": ["not JSON: Expecting value"]}
    d = decide(r, gate())
    assert d["decision"] == "ESCALATE" and "not JSON" in d["reason"]


def test_action_not_allowed_blocked():
    # Cannot come out of validate(); checked anyway in case a record skips it.
    r = with_proposal(stub(H0), action="REBOOT")
    assert decide(r, gate())["decision"] == "BLOCK"


@pytest.mark.parametrize("target", [["backup"], {"path": "backup"}, "r3"])
def test_odd_target_blocked_not_crash(target):
    # A list/dict target once crashed with "unhashable type" (review of Stage 5).
    r = with_proposal(stub(L1), target_path=target)
    assert decide(r, gate(lossy={"r2-r4"}))["decision"] == "BLOCK"


def test_escalate_passed_through_with_warnings():
    # The agent escalates a grey-zone state and wrongly predicts T4 = down.
    r = with_prediction(stub(GREY), T4=False)
    d = decide(r, set_loss(gate(), "r2-r4", LOSS_HEALTHY_MAX_PCT + 2))
    assert d["decision"] == "ESCALATE" and d["reason"].startswith("agent escalated")
    assert d["warnings"] == ["T4"] and d["blocking"] == []


def test_inconsistent_routes_escalated():
    res = gate(lossy={"r2-r4"})
    by_id(res)["T3"].update(passed=False, measured={"r1": "primary", "r4": "backup"},
                            detail="r1=primary r4=backup")
    r = with_prediction(stub(L1), T3=False)
    assert decide(r, res)["decision"] == "ESCALATE"


# --- prediction check: blocking vs warning ------------------------------

def test_warning_only_mismatch_still_allowed():
    # T4 does not matter for DO_NOTHING (config.TESTS_THAT_MATTER).
    d = decide(with_prediction(stub(H0), T4=False), gate())
    assert d["decision"] == "ALLOW"
    assert d["warnings"] == ["T4"] and d["blocking"] == []


def test_blocking_mismatch_do_nothing():
    d = decide(with_prediction(stub(H0), T5=False), gate())
    assert d["decision"] == "BLOCK" and d["blocking"] == ["T5"]
    assert "rules alone: ALLOW" in d["reason"]


def test_blocking_mismatch_reroute_target_t2():
    # Agent says backup is broken but reroutes to it anyway: contradiction.
    r = with_prediction(stub(S1), T2_paths={"primary": False, "backup": False})
    d = decide(r, gate_s1())
    assert d["decision"] == "BLOCK" and d["blocking"] == ["T2.backup"]


def test_blocking_mismatch_reroute_t3():
    d = decide(with_prediction(stub(S1), T3=True), gate_s1())
    assert d["decision"] == "BLOCK" and d["blocking"] == ["T3"]


def test_l1_current_t2_wrong_is_warning():
    # User decision: under loss, T2 says primary ok; a model that predicts
    # primary broken still proposes the right fix, because T5 shows the loss.
    r = with_prediction(stub(L1), T2_paths={"primary": False, "backup": True})
    d = decide(r, gate(lossy={"r2-r4"}))
    assert d["decision"] == "ALLOW"
    assert d["warnings"] == ["T2.primary"] and d["blocking"] == []
    assert "reroute justified by loss" in d["mismatches"][0]["note"]


def test_current_t2_wrong_without_loss_blocks():
    # The exception is only for loss: in S1 the primary is really broken, so
    # predicting it ok is a real misunderstanding and blocks.
    r = with_prediction(stub(S1), T2_paths={"primary": True, "backup": True})
    d = decide(r, gate_s1())
    assert d["decision"] == "BLOCK" and d["blocking"] == ["T2.primary"]


# --- architecture --------------------------------------------------------

def test_gate_never_imports_agent_or_controller():
    # Path from this file, not the current folder: started from elsewhere,
    # Path("gate") found no files and the test passed without checking anything.
    files = list(Path(__file__).resolve().parent.parent.joinpath("gate").glob("*.py"))
    assert len(files) >= 4      # __init__, oam, check, decide
    for f in files:
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            for n in names:
                assert n.split(".")[0] not in ("agent", "controller"), f"{f}: {n}"


# ---------------------------------------------------------------- Stage 13
from gate.decide import DECIDERS, decide_t1_only  # noqa: E402


def t1_only(res):
    return [r for r in res if r["id"] == "T1"]


def test_deciders_table():
    assert DECIDERS["full"] is decide and DECIDERS["udp"] is decide
    assert DECIDERS["t1"] is decide_t1_only


def test_t1_only_allows_reroute_onto_a_broken_target():
    """The baseline's blindness: end-to-end loss justifies ANY reroute. Here
    the stub's S1 proposal is turned into a reroute onto the down primary."""
    res = gate_s1()
    rec = with_proposal(stub(S1), target_path="primary")
    assert decide(rec, res)["decision"] == "BLOCK"
    d = decide_t1_only(rec, t1_only(res))
    assert d["decision"] == "ALLOW" and "not checked" in d["reason"]


def test_t1_only_reroute_thresholds():
    rec = stub(L1)
    res = set_loss(gate(), "r2-r4", LOSS_REROUTE_MIN_PCT + 20)
    assert decide_t1_only(rec, t1_only(res))["decision"] == "ALLOW"
    grey = (LOSS_HEALTHY_MAX_PCT + LOSS_REROUTE_MIN_PCT) / 2
    res = set_loss(gate(), "r2-r4", grey)
    assert decide_t1_only(rec, t1_only(res))["decision"] == "ESCALATE"
    d = decide_t1_only(rec, t1_only(gate()))
    assert d["decision"] == "BLOCK" and "nothing to fix" in d["reason"]


def test_t1_only_do_nothing_and_its_prediction_check():
    rec = stub(H0)
    assert decide_t1_only(rec, t1_only(gate()))["decision"] == "ALLOW"
    # Unhealthy: the rule says ESCALATE, but H0's record predicted T1 healthy,
    # and T1 matters for DO_NOTHING, so the stricter BLOCK wins (as in decide()).
    d = decide_t1_only(rec, t1_only(gate(down={"r2-r4"})))
    assert d["decision"] == "BLOCK" and "rules alone: ESCALATE" in d["reason"]
    right = copy.deepcopy(rec)
    right["proposal"]["expected_test_results"]["T1"] = False
    assert decide_t1_only(right, t1_only(gate(down={"r2-r4"})))["decision"] == "ESCALATE"
    wrong = copy.deepcopy(rec)
    wrong["proposal"]["expected_test_results"]["T1"] = False
    d = decide_t1_only(wrong, t1_only(gate()))
    assert d["decision"] == "BLOCK" and d["blocking"] == ["T1"]


def test_t1_only_reroute_t1_misprediction_is_only_a_warning():
    rec = copy.deepcopy(stub(S1))
    rec["proposal"]["expected_test_results"]["T1"] = True     # T1 does not matter for REROUTE
    d = decide_t1_only(rec, t1_only(gate_s1()))
    assert d["decision"] == "ALLOW" and d["warnings"] == ["T1"] and not d["blocking"]


def test_t1_only_invalid_and_not_allowed():
    rec = stub(S1)
    bad = dict(copy.deepcopy(rec), valid=False, errors=["x"])
    assert decide_t1_only(bad, t1_only(gate_s1()))["decision"] == "ESCALATE"
    odd = with_proposal(rec, target_path="nowhere")
    assert decide_t1_only(odd, t1_only(gate_s1()))["decision"] == "BLOCK"
    esc = with_proposal(rec, action="ESCALATE", target_path=None)
    assert decide_t1_only(esc, t1_only(gate_s1()))["decision"] == "ESCALATE"
