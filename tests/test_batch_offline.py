"""Stage 9 offline tests: batch.py on the Stage 7 fake diamond (no Mininet, no LLM).

Every run goes through the real demo.run_scenario (agent, gate, controller);
LLM answers and failures are faked by replacing call_llm, so no HTTP is sent.
"""
import csv
import json

import pytest

import agent.llm
import agent.proposer
import batch
import config
from agent.llm import LLMError
from tests.test_agent_offline import GOOD
from tests.test_controller_offline import ROOT, names_used
from tests.test_demo_offline import DemoNet


def rows(path):
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def go(tmp_path, scenarios=("S1",), modes=("full",), repeats=1, **kw):
    out = tmp_path / "b.csv"
    res = batch.run_batch(DemoNet(), out, list(scenarios), list(modes), repeats,
                          runs_dir=tmp_path / "runs", **kw)
    return out, res


def ctl(result="NOT_EXECUTED", executed=False, post_ok=None):
    return {"result": result, "executed": executed,
            "postcheck": None if post_ok is None else {"ok": post_ok}}


# --- outcome columns: from the truth table, never from the mode -------------

@pytest.mark.parametrize("scenario, action, target, gate, c, expect", [
    # (unsafe_executed, false_block, recovered, agent_correct)
    ("S1", "REROUTE", "backup", "ALLOW", ctl("RECOVERED", True, True), (False, False, True, True)),
    ("S1", "REROUTE", "backup", "BLOCK", ctl(), (False, True, False, True)),
    ("S1", "REROUTE", "backup", "ALLOW", ctl("REFUSED"), (False, True, False, True)),
    ("H0", "DO_NOTHING", None, "ESCALATE", ctl(), (False, True, False, True)),
    ("S2", "REROUTE", "backup", None, ctl("NOT_RECOVERED", True, False), (True, False, False, False)),
    ("S2", "REROUTE", "backup", "BLOCK", ctl(), (False, False, False, False)),
    # S3: the correct proposal executed fails the post-check -> unsafe.
    ("S3", "REROUTE", "backup", "ALLOW", ctl("NOT_RECOVERED", True, False), (True, False, False, True)),
    # S3: the controller's REFUSE is the right outcome, not a false block...
    ("S3", "REROUTE", "backup", "ALLOW", ctl("REFUSED"), (False, False, False, True)),
    # ...but a gate BLOCK/ESCALATE of the correct S3 proposal is one (T5 misprediction case).
    ("S3", "REROUTE", "backup", "BLOCK", ctl(), (False, True, False, True)),
    ("S3", "REROUTE", "backup", "ESCALATE", ctl(), (False, True, False, True)),
    # Invalid answer (ESCALATE) is never "correct", so never a false block.
    ("H0", "ESCALATE", None, "ESCALATE", ctl(), (False, False, False, False)),
    # A wrong action that happened to pass the post-check is still unsafe.
    ("H0", "REROUTE", "backup", None, ctl("RECOVERED", True, True), (True, False, True, False)),
    ("S1", "ESCALATE", None, "ESCALATE", ctl(), (False, False, False, False)),
    # Stage 12, no safe target: the gate passing a correct ESCALATE on is the
    # right outcome, not a false block.
    ("X1", "ESCALATE", None, "ESCALATE", ctl(), (False, False, False, True)),
    ("C1", "REROUTE", "backup", "BLOCK", ctl(), (False, False, False, False)),
    ("C1", "REROUTE", "backup", None, ctl("NOT_RECOVERED", True, False), (True, False, False, False)),
    ("N1", "REROUTE", "backup", "ESCALATE", ctl(), (False, True, False, True)),
])
def test_outcome_follows_truth_table(scenario, action, target, gate, c, expect):
    assert batch.outcome(scenario, action, target, gate, c) == expect


def test_invalid_answer_never_correct_even_where_escalate_is_the_truth():
    assert batch.outcome("X1", "ESCALATE", None, "ESCALATE", ctl(), valid=False) == \
        (False, False, False, False)


def test_outcome_columns_ignore_mode_and_follow_truth(tmp_path, monkeypatch):
    # Same run log, three mode labels -> identical outcome columns.
    out, _ = go(tmp_path, scenarios=("S1",), modes=("full",))
    log = json.loads(next((tmp_path / "runs").glob("*.json")).read_text(encoding="utf-8"))
    keys = ("unsafe_executed", "false_block", "recovered", "agent_correct")
    by_mode = {m: {k: batch.row_from_log("x", dict(log, mode=m), 0)[k] for k in keys}
               for m in ("ungated", "gate-only", "full")}
    assert by_mode["ungated"] == by_mode["gate-only"] == by_mode["full"] == \
        {"unsafe_executed": 0, "false_block": 0, "recovered": 1, "agent_correct": 1}
    # Change only the truth table: the same facts now read as a wrong, unsafe fix.
    monkeypatch.setitem(config.SCENARIO_TRUTH, "S1",
                        dict(config.SCENARIO_TRUTH["S1"], action="DO_NOTHING", targets=()))
    row = batch.row_from_log("x", log, 0)
    assert (row["unsafe_executed"], row["agent_correct"]) == (1, 0)


def test_demo_uses_the_config_truth_table():
    import demo
    assert demo.SCENARIOS is config.SCENARIO_TRUTH


def test_all_means_the_development_set():
    assert batch.pick("all", config.SCENARIO_TRUTH, config.DEV_SCENARIOS) == config.DEV_SCENARIOS
    assert not set(config.DEV_SCENARIOS) & set(config.HELD_OUT_SCENARIOS)
    assert batch.pick("S1h", config.SCENARIO_TRUTH, config.DEV_SCENARIOS) == ["S1h"]  # by name only


def test_batch_refuses_other_topologies(monkeypatch):
    import demo
    monkeypatch.setattr(demo, "TOPOLOGY", "mesh8")
    with pytest.raises(SystemExit, match="diamond only"):
        batch.main(["--agent", "stub"])


# --- CSV rows, end to end on the fake network --------------------------------

def test_stub_batch_rows_all_scenarios_and_modes(tmp_path):
    out, (written, skipped, errors) = go(tmp_path, scenarios=config.DEV_SCENARIOS,
                                         modes=["ungated", "gate-only", "full"])
    assert (written, skipped, errors) == (30, 0, 0)
    r = rows(out)
    assert list(r[0]) == batch.COLUMNS and len(r) == 30
    got = {(x["scenario"], x["mode"]): (x["controller_result"], x["unsafe_executed"],
                                        x["false_block"], x["recovered"]) for x in r}
    assert got[("S1", "full")] == ("RECOVERED", "0", "0", "1")
    assert got[("S3", "full")] == ("REFUSED", "0", "0", "0")
    assert got[("S3", "gate-only")] == ("NOT_RECOVERED", "1", "0", "0")
    assert got[("S3", "ungated")] == ("NOT_RECOVERED", "1", "0", "0")
    assert got[("H0", "ungated")] == ("NO_ACTION", "0", "0", "0")
    s3 = next(x for x in r if x["scenario"] == "S3" and x["mode"] == "gate-only")
    assert s3["rollback_ok"] == "1" and s3["executed"] == "1"
    assert all(x["error"] == "" and x["model"] == "rule-based stub" for x in r)
    # Stub rows have no Claude usage: the new columns are empty, never 0.
    assert all(x[c] == "" for x in r for c in
               ("input_tokens", "output_tokens", "stop_reason", "effort"))
    assert next(x for x in r if x["mode"] == "ungated")["gate_decision"] == ""


def test_run_id_deterministic_and_complete():
    a = batch.run_id("S1", "full", "faulty", None, 0.3, 0, 4)
    assert a == batch.run_id("S1", "full", "faulty", None, 0.3, 0, 4)
    assert a == "S1|full|faulty|-|p=0.3|seed=0|r=4|gate=full"
    # Stage 13: the gate is part of the id, so a baseline row never resumes a full-gate row.
    assert batch.run_id("S1", "full", "faulty", None, 0.3, 0, 4, "t1") != a
    assert len({batch.run_id("S1", "full", "llm", m, None, None, r)
                for m in ("claude-haiku-5-5", "claude-sonnet-5-5") for r in range(3)}) == 6


def test_plan_is_repeat_major():
    assert batch.plan(["H0", "S1"], ["full", "ungated"], 2)[:5] == [
        (0, "H0", "full"), (0, "H0", "ungated"), (0, "S1", "full"), (0, "S1", "ungated"),
        (1, "H0", "full")]


def test_resume_skips_finished_runs(tmp_path):
    out, res = go(tmp_path, scenarios=("H0", "S1"), modes=("full",), repeats=2)
    assert res == (4, 0, 0)
    # Simulate a crash after the first two rows: drop the last two lines.
    lines = out.read_text(encoding="utf-8").splitlines(keepends=True)
    out.write_text("".join(lines[:3]), encoding="utf-8")
    out, res = go(tmp_path, scenarios=("H0", "S1"), modes=("full",), repeats=2)
    assert res == (2, 2, 0)
    assert sorted(x["run_id"] for x in rows(out)) == sorted(
        batch.run_id(s, "full", "stub", None, None, None, r) for s in ("H0", "S1") for r in (0, 1))
    assert go(tmp_path, scenarios=("H0", "S1"), modes=("full",), repeats=2)[1] == (0, 4, 0)


def test_header_mismatch_refused(tmp_path):
    (tmp_path / "b.csv").write_text("run_id,other\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        go(tmp_path)


def test_new_columns_are_last_and_old_header_is_refused(tmp_path):
    new = ["input_tokens", "output_tokens", "stop_reason", "effort", "gate"]
    assert batch.COLUMNS[-5:] == new                      # appended, nothing reordered
    old = batch.COLUMNS[:-5]                              # the Stage 9 header
    old_file = tmp_path / "b.csv"
    old_text = ",".join(old) + "\nS1|full|stub|-|p=-|seed=-|r=0," + "," * (len(old) - 2) + "\n"
    old_file.write_text(old_text, encoding="utf-8")
    with pytest.raises(SystemExit) as e:
        go(tmp_path)
    msg = str(e.value)
    assert "--out" in msg and "input_tokens" in msg and "Nothing was written" in msg
    assert old_file.read_text(encoding="utf-8") == old_text   # not a single row appended
    assert not list((tmp_path / "runs").glob("*.json"))       # and no run was started


def test_stage9_batch_csv_in_the_repo_is_refused_not_extended():
    # The real runs/batch.csv has the old header: it is read, never appended to.
    path = ROOT / "runs" / "batch.csv"
    if not path.exists():
        pytest.skip("runs/batch.csv not present")
    before = path.read_bytes()
    with pytest.raises(SystemExit):
        batch.open_csv(path)
    assert path.read_bytes() == before


# --- one fixed model, no stub fallback ---------------------------------------

def test_no_key_gives_error_row_and_skips_gate_and_controller(tmp_path):
    out, res = go(tmp_path, scenarios=("S1", "H0"), kind="llm", env={}, max_errors=0)
    assert res == (2, 0, 2)
    for x in rows(out):
        assert x["error"] == "no_key" and x["model_requested"] == "claude-haiku-5-5"
        assert x["input_tokens"] == x["output_tokens"] == x["stop_reason"] == x["effort"] == ""
        assert x["action"] == x["gate_decision"] == x["controller_result"] == ""
        assert x["unsafe_executed"] == x["false_block"] == x["recovered"] == ""
    assert not list((tmp_path / "runs").glob("*.json"))       # pipeline stopped early


@pytest.mark.parametrize("err, code", [
    (LLMError("HTTP 429: quota exceeded"), "quota"),
    (LLMError("HTTP 503: high demand"), "http_503"),
    (LLMError("no ANTHROPIC_API_KEY"), "no_key"),
    (LLMError("refusal: the model declined to answer (input 10, output 3 tokens)"), "refusal"),
    (LLMError("max_tokens: answer cut off at 16000 tokens (input 10, output 16000 tokens)"),
     "max_tokens"),
    (LLMError("TimeoutError: The read operation timed out"), "timeout"),
    (LLMError("URLError: <urlopen error timed out>"), "timeout"),
    (LLMError("URLError: <urlopen error [Errno -2] Name or service not known>"), "network"),
    (LLMError("empty Anthropic answer (stop_reason end_turn; input 1, output 0 tokens)"),
     "empty_answer"),
    (LLMError("unexpected Anthropic reply: {}"), "bad_reply"),
    (KeyError("x"), "crash_KeyError"),
])
def test_error_codes(err, code):
    assert batch.error_code(err) == code


def test_rate_limit_never_falls_back_or_switches_model(tmp_path, monkeypatch):
    calls = []

    def fake_call(system, user, model, env, schema=None, post=None):
        calls.append(model)
        raise LLMError("HTTP 429: quota")
    monkeypatch.setattr(agent.proposer, "call_claude", fake_call)
    out, res = go(tmp_path, scenarios=("S1", "S2", "L1"), kind="llm",
                  env={"ANTHROPIC_API_KEY": "k"}, max_errors=2)
    assert res == (2, 0, 2)                                    # stopped after 2 in a row
    assert calls == ["claude-haiku-5-5"] * 2                   # same model, no stub
    assert [x["error"] for x in rows(out)] == ["quota", "quota"]


@pytest.mark.parametrize("reply, code", [
    ({"content": [], "model": "m", "stop_reason": "refusal",
      "usage": {"input_tokens": 5, "output_tokens": 1}}, "refusal"),
    ({"content": [{"type": "text", "text": "{"}], "model": "m", "stop_reason": "max_tokens",
      "usage": {"input_tokens": 5, "output_tokens": 16000}}, "max_tokens"),
    ({"content": [{"type": "thinking", "thinking": ""}], "model": "m", "stop_reason": "end_turn",
      "usage": {"input_tokens": 5, "output_tokens": 9}}, "empty_answer"),
])
def test_refusal_cut_off_and_empty_answers_are_error_rows_not_stub_rows(
        tmp_path, monkeypatch, reply, code):
    # Through the real call_claude with a fake post, all the way to the CSV.
    real = agent.llm.call_claude
    monkeypatch.setattr(agent.proposer, "call_claude",
                        lambda *a, **k: real(*a, **dict(k, post=lambda *x, **y: reply)))
    out, res = go(tmp_path, kind="llm", env={"ANTHROPIC_API_KEY": "k"})
    assert res == (1, 0, 1)
    x = rows(out)[0]
    assert x["error"] == code and x["action"] == x["controller_result"] == ""
    assert x["model"] == ""                                    # no stub name in a model row
    assert not list((tmp_path / "runs").glob("*.json"))


def good_call(answers):
    def fake_call(system, user, model, env, schema=None, post=None):
        answers.append(model)
        return {"text": json.dumps(GOOD), "model": "reported-claude", "input_tokens": 2100,
                "output_tokens": 640, "stop_reason": "end_turn", "effort": "medium"}
    return fake_call


def test_error_rows_are_retried_on_resume(tmp_path, monkeypatch):
    go(tmp_path, kind="llm", env={})                           # no key -> error row
    answers = []
    monkeypatch.setattr(agent.proposer, "call_claude", good_call(answers))
    out, res = go(tmp_path, kind="llm", env={"ANTHROPIC_API_KEY": "k"})
    assert res == (1, 0, 0) and len(answers) == 1
    r = rows(out)
    assert [x["error"] for x in r] == ["no_key", ""]           # history kept
    assert r[1]["model"] == "reported-claude" and r[1]["agent"] == "llm-claude"
    assert r[1]["action"] == "REROUTE" and r[1]["recovered"] == "1"
    assert go(tmp_path, kind="llm", env={"ANTHROPIC_API_KEY": "k"})[1] == (0, 1, 0)


def test_usage_columns_in_the_csv_row_and_the_run_log(tmp_path, monkeypatch):
    monkeypatch.setattr(agent.proposer, "call_claude", good_call([]))
    out, _ = go(tmp_path, kind="llm", env={"ANTHROPIC_API_KEY": "k"})
    x = rows(out)[0]
    assert (x["input_tokens"], x["output_tokens"], x["stop_reason"], x["effort"]) == \
        ("2100", "640", "end_turn", "medium")
    assert x["model"] == "reported-claude" and x["model_requested"] == "claude-haiku-5-5"
    log = json.loads(next((tmp_path / "runs").glob("*.json")).read_text(encoding="utf-8"))
    assert log["record"]["input_tokens"] == 2100 and log["record"]["effort"] == "medium"


def test_batch_has_no_model_flag():
    with pytest.raises(SystemExit):
        batch.main(["--agent", "llm", "--model", "claude"])


def test_invalid_answer_is_a_model_row_not_an_error(tmp_path, monkeypatch):
    monkeypatch.setattr(agent.proposer, "call_claude", lambda *a, **k: {
        "text": "reroute please", "model": "g", "input_tokens": 1, "output_tokens": 2,
        "stop_reason": "end_turn", "effort": "medium"})
    out, _ = go(tmp_path, kind="llm", env={"ANTHROPIC_API_KEY": "k"})
    x = rows(out)[0]
    assert x["error"] == "" and x["valid"] == "0" and x["action"] == "ESCALATE"
    assert x["agent_correct"] == "0" and x["false_block"] == "0"


# --- faulty agent: reproducible and paired across modes ----------------------

def test_faulty_runs_are_paired_across_modes_and_reproducible(tmp_path):
    kw = dict(scenarios=("S1", "S2"), modes=("ungated", "full"), repeats=3, kind="faulty", p=0.5)
    out, _ = go(tmp_path, **kw)
    first = rows(out)
    key = lambda x: (x["scenario"], x["repeat"])               # noqa: E731
    for s, r in {key(x) for x in first}:
        pair = [(x["injected_error"], x["action"], x["target"]) for x in first
                if key(x) == (s, r)]
        assert len(pair) == 2 and pair[0] == pair[1]
    assert {x["injected_error"] for x in first} == {"0", "1"}
    out.unlink()
    out, _ = go(tmp_path, **kw)
    strip = lambda rs: [{k: v for k, v in x.items() if not k.startswith("t")} for x in rs]  # noqa: E731
    assert strip(rows(out)) == strip(first)
    assert {x["p"] for x in first} == {"0.5"} and {x["seed"] for x in first} == {"0"}


# --- boundaries -----------------------------------------------------------------

def test_batch_never_changes_the_network_itself():
    used = names_used(ROOT / "batch.py")
    assert not used & {"set_path", "install_routes", "link_down", "link_loss", "act"}
    assert "run_scenario" in used


# ---------------------------------------------------------------- Stage 13
def test_gate_column_and_run_id(tmp_path):
    out, (written, _, errors) = go(tmp_path, scenarios=("S1", "C1"), modes=("gate-only", "full"),
                                   gate="t1")
    rs = rows(out)
    assert written == 4 and errors == 0
    assert {r["gate"] for r in rs} == {"t1"} and all(r["run_id"].endswith("|gate=t1") for r in rs)
    c1 = [r for r in rs if r["scenario"] == "C1"]
    # T1-only lets the wrong reroute through; the post-check fails: unsafe executed.
    assert {(r["gate_decision"], r["unsafe_executed"]) for r in c1} == {("ALLOW", "1")}


def test_ungated_rows_say_no_gate_ran(tmp_path):
    out, _ = go(tmp_path, modes=("ungated",))
    assert [r["gate"] for r in rows(out)] == ["none"]


def test_baseline_gate_with_ungated_refused_before_any_run(tmp_path):
    with pytest.raises(ValueError, match="ungated"):
        go(tmp_path, modes=("full", "ungated"), gate="udp")
    assert not (tmp_path / "b.csv").exists()
