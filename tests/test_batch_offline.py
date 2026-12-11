"""Stage 9 offline tests: batch.py on the Stage 7 fake diamond (no Mininet, no LLM).

Every run goes through the real demo.run_scenario (agent, gate, controller);
LLM answers and failures are faked by replacing call_llm, so no HTTP is sent.
"""
import csv
import json
import os
import sys
import types

import pytest

import agent.llm
import agent.proposer
import batch
import config
from agent.llm import LLMError
from tests.test_agent_offline import GOOD, KEY, capture_post, claude_reply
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


def test_topology_column_and_run_id(tmp_path):
    # Stage 14 replaces the old "diamond only" refusal: the topology is in every
    # row and run_id, so the same scenario on two sizes never resumes the other.
    out, _ = go(tmp_path, scenarios=("S1",), modes=("full",))
    r = rows(out)[0]
    assert r["topology"] == "diamond" and r["run_id"].endswith("|topology=diamond")
    ids = {batch.run_id("S1", "full", "stub", None, None, None, 0, "full", t)
           for t in ("diamond", "mesh8", "grid16")}
    assert len(ids) == 3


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
    assert a == "S1|full|faulty|-|p=0.3|seed=0|r=4|gate=full|topology=diamond"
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
    new = ["input_tokens", "output_tokens", "stop_reason", "effort", "gate", "topology",
           "raw_action_correct"]
    assert batch.COLUMNS[-7:] == new                      # appended, nothing reordered
    old = batch.COLUMNS[:-7]                              # the Stage 9 header
    old_file = tmp_path / "b.csv"
    old_text = ",".join(old) + "\nS1|full|stub|-|p=-|seed=-|r=0," + "," * (len(old) - 2) + "\n"
    old_file.write_text(old_text, encoding="utf-8")
    with pytest.raises(SystemExit) as e:
        go(tmp_path)
    msg = str(e.value)
    assert "--out" in msg and "input_tokens" in msg and "Nothing was written" in msg
    assert old_file.read_text(encoding="utf-8") == old_text   # not a single row appended
    assert not list((tmp_path / "runs").glob("*.json"))       # and no run was started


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

    def fake_call(system, user, model, env, schema=None, post=None, effort=None):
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
    def fake_call(system, user, model, env, schema=None, post=None, effort=None):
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
    assert {r["gate"] for r in rs} == {"t1"} and all("|gate=t1|" in r["run_id"] for r in rs)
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


# ---------------------------------------------------------------- Stage 14
def via_real_call(monkeypatch, reply):
    """Claude through the real call_claude; only the HTTP post is faked."""
    post, seen = capture_post(reply)
    real = agent.llm.call_claude
    monkeypatch.setattr(agent.proposer, "call_claude",
                        lambda *a, **k: real(*a, **dict(k, post=post)))
    return seen


def test_effort_is_sent_logged_and_part_of_run_id(tmp_path, monkeypatch):
    seen = via_real_call(monkeypatch, claude_reply(json.dumps(GOOD)))
    out, res = go(tmp_path, kind="llm", env=KEY, effort="medium")
    assert res == (1, 0, 0) and seen["body"]["output_config"]["effort"] == "medium"
    x = rows(out)[0]
    assert x["effort"] == "medium" and x["run_id"].endswith("|topology=diamond|effort=medium")
    # The default effort (config, "low") is another run: a pilot row never resumes it.
    out, res = go(tmp_path, kind="llm", env=KEY)
    assert res == (1, 0, 0)
    assert seen["body"]["output_config"]["effort"] == config.CLAUDE_EFFORT == "low"
    assert [x["effort"] for x in rows(out)] == ["medium", "low"]


def test_budget_stops_before_the_next_run_and_counts_rows_on_resume(tmp_path, monkeypatch,
                                                                     capsys):
    monkeypatch.setattr(agent.proposer, "call_claude", good_call([]))
    one = agent.llm.cost_usd(2100, 640)                        # good_call's usage
    kw = dict(scenarios=("H0", "S1", "S2"), kind="llm", env=KEY)
    assert go(tmp_path, max_usd=1.5 * one, **kw)[1] == (2, 0, 0)   # 2 calls >= cap: no 3rd
    assert "cap $" in capsys.readouterr().out
    # Resume: the rows already in the CSV count, so nothing runs until the cap is raised.
    assert go(tmp_path, max_usd=1.5 * one, **kw)[1] == (0, 2, 0)
    assert go(tmp_path, max_usd=10 * one, **kw)[1] == (1, 2, 0)


def test_budget_counts_tokens_named_in_an_error_text(tmp_path, monkeypatch):
    assert batch.usd_of_text("refusal: the model declined to answer "
                             "(input 1000000, output 0 tokens)") == \
        pytest.approx(config.PRICE_USD_PER_MTOK_INPUT)
    assert batch.usd_of_text("HTTP 529: overloaded") == 0.0
    # A refusal row has no token columns, but its cost still stops the batch.
    via_real_call(monkeypatch, {"content": [], "model": "m", "stop_reason": "refusal",
                                "usage": {"input_tokens": 10 ** 6, "output_tokens": 0}})
    out, res = go(tmp_path, scenarios=("H0", "S1"), kind="llm", env=KEY, max_usd=0.05,
                  max_errors=0)
    assert res == (1, 0, 1) and rows(out)[0]["error"] == "refusal"


def test_stub_batches_have_no_budget(tmp_path):
    assert go(tmp_path, scenarios=("H0", "S1"), max_usd=0.0)[1] == (2, 0, 0)


def test_lock_refuses_a_second_batch_and_is_released(tmp_path, monkeypatch):
    lock = tmp_path / "batch.lock"
    assert batch.take_lock(lock) == lock
    assert f"pid {os.getpid()}" in lock.read_text(encoding="utf-8")
    monkeypatch.setattr(batch, "pid_alive", lambda pid: True)
    with pytest.raises(SystemExit, match="another batch is running"):
        batch.take_lock(lock)
    batch.release_lock(lock)
    assert not lock.exists()


def test_stale_lock_is_taken_over_and_a_foreign_lock_never_released(tmp_path, monkeypatch,
                                                                    capsys):
    lock = tmp_path / "batch.lock"
    lock.write_text("pid 999999\nstarted x\n", encoding="utf-8")
    batch.release_lock(lock)                      # not ours: left alone
    assert lock.exists()
    monkeypatch.setattr(batch, "pid_alive", lambda pid: False)
    batch.take_lock(lock)
    assert "stale lock from pid 999999" in capsys.readouterr().out
    assert f"pid {os.getpid()}" in lock.read_text(encoding="utf-8")


class StoppableNet(DemoNet):
    stopped = False

    def stop(self):
        self.stopped = True


def test_replay_of_the_whole_batch_path_through_main(tmp_path, monkeypatch, capsys):
    """What a live Claude batch does, offline: flags, lock, Mininet start/stop
    (faked), every run through the real pipeline, Claude through the real
    call_claude (fake HTTP), CSV rows, run logs, spend line, lock released."""
    import network.topology
    net = StoppableNet()
    log_mod = types.ModuleType("mininet.log")
    log_mod.setLogLevel = lambda level: None
    monkeypatch.setitem(sys.modules, "mininet", types.ModuleType("mininet"))
    monkeypatch.setitem(sys.modules, "mininet.log", log_mod)
    monkeypatch.setattr(network.topology, "build", lambda: net)
    monkeypatch.setattr(batch, "LOCK_PATH", tmp_path / "batch.lock")
    monkeypatch.setattr(batch.demo, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(batch, "load_env", lambda: dict(KEY))   # never the real .env
    seen = via_real_call(monkeypatch, claude_reply(json.dumps(GOOD), usage=(2000, 800)))
    out = tmp_path / "v2.csv"
    assert batch.main(["--agent", "llm", "--scenarios", "S1,H0", "--modes", "gate-only,full",
                       "--repeats", "2", "--effort", "low", "--max-usd", "1",
                       "--out", str(out)]) == 0
    r = rows(out)
    assert len(r) == 8 and seen["calls"] == 8 and {x["error"] for x in r} == {""}
    assert {(x["topology"], x["effort"], x["model"]) for x in r} == \
        {("diamond", "low", "claude-haiku-5-5")}
    assert {x["recovered"] for x in r if x["scenario"] == "S1"} == {"1"}
    assert {x["unsafe_executed"] for x in r} == {"0"}         # H0's wrong reroute is gated
    # Log names have 1-second resolution, so offline the two repeats share a name
    # (a live run takes seconds); every scenario x mode has its log.
    assert {p.name.split("_", 2)[2] for p in (tmp_path / "runs").glob("*.json")} == {
        f"{s}_llm-claude_{m}.json" for s in ("S1", "H0") for m in ("gate-only", "full")}
    assert net.stopped and not (tmp_path / "batch.lock").exists()
    assert f"${8 * agent.llm.cost_usd(2000, 800):.4f}" in capsys.readouterr().out


# --- figures.py: one command from the CSV to every figure ---------------------
def test_wilson_interval_known_values():
    import figures
    p, lo, hi = figures.wilson(5, 10)
    assert (p, round(lo, 4), round(hi, 4)) == (0.5, 0.2366, 0.7634)
    p, lo, hi = figures.wilson(0, 10)
    assert (p, lo, round(hi, 4)) == (0.0, 0.0, 0.2775)       # 0 of n still has a width
    assert figures.wilson(0, 0) == (None, None, None)


def table_rows(tables, title_part):
    """Rows (as strings) of the one table whose title contains title_part."""
    t, = [t for t in tables if title_part in t["title"]]
    return [[str(c) for c in r] for r in t["rows"]]


def cmp_row(agent, mode, gate, unsafe=0, false_block=0, error="", topology="diamond"):
    """The few columns figures.comparison reads."""
    return {"agent": agent, "mode": mode, "gate": gate, "topology": topology, "error": error,
            "unsafe_executed": "" if error else str(unsafe),
            "false_block": "" if error else str(false_block)}


def test_comparison_figures_pool_topologies_and_skip_error_rows(tmp_path):
    import figures
    held = ([cmp_row("llm-claude", "ungated", "none", unsafe=1, topology=t) for t in ("diamond", "mesh8")]
            + [cmp_row("llm-claude", "ungated", "none", topology="grid16"),
               cmp_row("llm-claude", "full", "full", false_block=1),
               cmp_row("llm-claude", "full", "full"),
               cmp_row("llm-claude", "full", "full", error="timeout"),       # left out
               cmp_row("faulty", "gate-only", "full"),
               cmp_row("stub", "full", "full", unsafe=1)])                     # not in the figure
    dev = [cmp_row("faulty", "ungated", "none", unsafe=1), cmp_row("faulty", "full", "t1", unsafe=1),
           cmp_row("faulty", "full", "udp"), cmp_row("faulty", "full", "full"),
           cmp_row("faulty", "gate-only", "full", unsafe=1),                   # the re-check's value
           cmp_row("faulty", "gate-only", "t1", unsafe=1),                     # baseline gate alone: not compared
           cmp_row("llm-claude", "full", "full", unsafe=1)]                    # dev compares faulty only
    tables = figures.comparison(held, dev)
    rows = table_rows(tables, "VeriFix vs baselines")
    # Pooled over the three topologies: 2 of 3 ungated Claude runs unsafe.
    assert ["held-out", "Claude", "Execute-then-check [2]", "3", "2/3 = 67% [21–94]", "0/3 = 0% [0–56]"] in rows
    assert ["held-out", "Claude", "VeriFix full", "2", "0/2 = 0% [0–66]", "1/2 = 50% [9–91]"] in rows
    assert ["held-out", "Faulty agent", "VeriFix gate only", "1"] in [r[:4] for r in rows]
    assert not any("stub" in " ".join(r) for r in rows)
    assert ["dev", "Faulty agent", "Ping-only gate (t1)", "1", "1/1 = 100% [21–100]"] in [r[:5] for r in rows]
    assert ["dev", "Faulty agent", "UDP-probe gate", "1", "0/1 = 0% [0–79]"] in [r[:5] for r in rows]
    assert sum(r[0] == "dev" for r in rows) == 5                              # one row per compared config


def paper_row(agent, mode, scenario, action, target="", correct=1, gate="full", decision="ALLOW",
              unsafe=0, false_block=0, recovered=0, topology="diamond", **extra):
    """The columns figures.paper reads; times in ms, tokens only for Claude."""
    r = cmp_row(agent, mode, gate, unsafe=unsafe, false_block=false_block, topology=topology)
    r.update(scenario=scenario, action=action, target=target, agent_correct=str(correct),
             gate_decision="" if mode == "ungated" else decision, recovered=str(recovered),
             valid="1", t_agent_ms="5000" if agent == "llm-claude" else "5", t_gate_ms="20000",
             t_controller_ms="1000", timestamp="2026-12-05T10:00",
             input_tokens="2000" if agent == "llm-claude" else "",
             output_tokens="800" if agent == "llm-claude" else "")
    r.update(extra)
    return r


def test_one_table_file_keeps_its_table_number():
    import figures
    one = figures.table("Times", "note", ["a"], [[1]])
    page = figures.tables_html([one], first=2)
    assert "Table III<br>Times" in page and page.count("<table>") == 1


def test_ieee_table_drops_udp_and_uses_plain_names():
    import figures
    full = figures.table("VeriFix vs baselines (x)", "n",
                         ["Data", "Agent", "Configuration", "Runs", "Unsafe", "Blocked"],
                         [["dev", "Faulty agent", "Execute-then-check [2]", 90, "32/90 = 36% [26-46]", "0/90"],
                          ["dev", "Faulty agent", "UDP-probe gate", 90, "0/90", "3/90"]])
    page = figures.ieee_html(1, "Compared", 7.16, full)
    assert "TABLE II" in page and "No check" in page and "32/90, 36%" in page
    assert "UDP" not in page and "[2]" not in page


def test_ieee_scenario_table_has_one_correct_action_column():
    import figures
    full = figures.table("Fault scenarios and ground truth", "n", ["Scenario", "Set", "Meaning", "diamond", "mesh8"],
                         [["S1", "dev", "a link is down", "down a \u2192 REROUTE p2", "down b \u2192 REROUTE p3"],
                          ["C1", "dev", "compound", "x \u2192 ESCALATE", "y \u2192 REROUTE p3"]])
    head, rows, _ = figures.paper_version(full)
    assert head == ["Scenario", "Fault injected", "Correct action"]
    assert rows[0] == ["S1", "A link is down", "Reroute"]
    assert rows[1][2] == "Escalate (diamond); Reroute (mesh8)"


def test_paper_tables_from_rows():
    import figures
    held = [paper_row("llm-claude", "full", "S1h", "REROUTE", "backup", recovered=1),
            paper_row("llm-claude", "full", "C1h", "REROUTE", "backup", correct=0, decision="BLOCK"),
            paper_row("llm-claude", "full", "S1h", "ESCALATE", correct=0, decision="ESCALATE"),
            paper_row("llm-claude", "full", "L1h", "REROUTE", "backup", decision="BLOCK", false_block=1),
            paper_row("llm-claude", "ungated", "C1h", "REROUTE", "backup", correct=0, unsafe=1),
            paper_row("faulty", "full", "X1h", "ESCALATE", decision="ESCALATE")]
    dev_llm = [paper_row("llm-claude", "full", "S1", "REROUTE", "backup", recovered=1),
               paper_row("llm-claude", "full", "S1", "", error="timeout")]          # error row: out
    dev_faulty = [paper_row("faulty", "full", "S2", "REROUTE", "backup", correct=0, decision="BLOCK"),
                  paper_row("faulty", "full", "S1", "REROUTE", "backup", gate="t1", unsafe=1)]  # baseline: out
    tables = figures.paper(held, dev_llm, dev_faulty)
    conf = table_rows(tables, "gate as a filter")
    # Held-out Claude, full mode: 2 wrong proposals, both stopped; 2 correct, 1 passed, 1 falsely stopped.
    assert ["held-out", "Claude", "2", "2/2 = 100% [34–100]", "2", "1/2 = 50% [9–91]"] in conf
    assert ["dev", "Faulty agent", "1", "1/1 = 100% [21–100]", "0", "–"] in conf   # t1 row left out
    errs = [r[:3] for r in table_rows(tables, "wrong answers")]
    assert ["held-out", "escalated although a clean reroute existed", "1"] in errs
    assert ["held-out", "rerouted although no safe path existed", "2"] in errs  # full + ungated rows
    scen = table_rows(tables, "scenarios")
    assert any(r[0] == "N1h" for r in scen) and any("loss r2-r3 20" in " ".join(r) for r in scen)
    assert ["grid16", "16", "26", "4"] in [r[:4] for r in table_rows(tables, "topologies")]
    assert ["dev", "Claude", "1"] in [r[:3] for r in table_rows(tables, "cost")]   # error row not counted
    # One HTML file holds every table, in paper order (setup, results, costs).
    html = figures.tables_html(sorted(tables, key=lambda t: t["rank"]))
    assert html.count("<table>") == 7 and html.index("Emulated topologies") < html.index("gate as a filter")
    assert "Table I<br>" in html and "&lt;" not in html.split("<body>")[0]


def test_comparison_cli_is_optional(tmp_path, monkeypatch):
    # Without --heldout the command refuses to run (nothing to write); with it,
    # the tables go into ONE paper_tables.html and no Markdown file per table.
    import figures
    called = []
    monkeypatch.setattr(figures, "comparison", lambda *a: called.append(a) or [
        figures.table("T", "note", ["a"], [["1"]])])
    out, _ = go(tmp_path, scenarios=("S1",), modes=("full",), repeats=1)
    with pytest.raises(SystemExit):
        figures.main(["--out", str(tmp_path / "f")])
    assert not called and not (tmp_path / "f").exists()
    assert figures.main(["--out", str(tmp_path / "f"),
                         "--heldout", str(out), "--baselines", str(out)]) == 0 and len(called) == 1
    assert "<td>1</td>" in (tmp_path / "f" / "paper_tables.html").read_text(encoding="utf-8")
    assert not list((tmp_path / "f").glob("*.md"))


# ---------------------------------------------------------------- Stage 15
def invalid_answer(**changes):
    """GOOD (REROUTE backup) with a format error the validator rejects."""
    return json.dumps(dict(GOOD, reasoning="", **changes))


@pytest.mark.parametrize("scenario, raw, expect", [
    # (valid, agent_correct, raw_action_correct)
    ("S1", json.dumps(GOOD), ("1", "1", "1")),
    ("H0", json.dumps(GOOD), ("1", "0", "0")),
    ("S1", invalid_answer(), ("0", "0", "1")),                 # right decision, bad format
    ("S1", invalid_answer(target_path="primary"), ("0", "0", "0")),
    ("S1", invalid_answer(target_path=["backup"]), ("0", "0", "0")),   # odd type: no crash
    ("H0", invalid_answer(action="DO_NOTHING", target_path=None), ("0", "0", "1")),
    ("S1", "reroute please", ("0", "0", "0")),
    ("S1", "[1, 2]", ("0", "0", "0")),
])
def test_raw_action_correct_column(tmp_path, monkeypatch, scenario, raw, expect):
    via_real_call(monkeypatch, claude_reply(raw))
    out, _ = go(tmp_path, scenarios=(scenario,), kind="llm", env=KEY)
    x = rows(out)[0]
    assert (x["valid"], x["agent_correct"], x["raw_action_correct"]) == expect


def test_raw_action_correct_follows_an_injected_error(tmp_path):
    # The faulty agent's decision is the swapped action, not the stub text under it.
    out, _ = go(tmp_path, scenarios=("S1",), kind="faulty", p=1.0)
    x = rows(out)[0]
    assert x["injected_error"] == "1" and x["raw_action_correct"] == x["agent_correct"] == "0"


def test_raw_action_correct_empty_on_error_rows(tmp_path):
    out, _ = go(tmp_path, kind="llm", env={})
    assert rows(out)[0]["raw_action_correct"] == ""


def test_batch_v2_csv_is_refused_not_extended():
    path = ROOT / "runs" / "batch_v2.csv"
    if not path.exists():
        pytest.skip("runs/batch_v2.csv not present")
    before = path.read_bytes()
    with pytest.raises(SystemExit):
        batch.open_csv(path)
    assert path.read_bytes() == before


def det_row(mode, gate, scenario, correct, unsafe=0, false_block=0, error=""):
    return dict(cmp_row("faulty", mode, gate, unsafe=unsafe, false_block=false_block, error=error),
                scenario=scenario, repeat="0", agent_correct="" if error else str(correct))


def test_detection_miss_is_paired_on_runs_unsafe_without_checks():
    import figures
    dev = [det_row("ungated", "none", "C1", 0, unsafe=1), det_row("ungated", "none", "S1", 1),
           det_row("full", "t1", "C1", 0, unsafe=1), det_row("full", "t1", "S1", 1),
           det_row("full", "full", "C1", 0), det_row("full", "full", "S1", 1, false_block=1),
           det_row("gate-only", "full", "C1", 0, error="timeout"),            # left out
           det_row("gate-only", "full", "S1", 1)]
    d = figures.detection(dev)
    assert d["ungated"] == {"false alarm": (0, 1), "miss": (1, 1)}
    assert d["full/t1"] == {"false alarm": (0, 1), "miss": (1, 1)}
    assert d["full"] == {"false alarm": (1, 1), "miss": (0, 1)}
    assert d["gate-only"]["miss"] == (0, 0)                                    # its C1 run was an error


def test_switch_times_come_from_recovered_runs_logs_only(tmp_path):
    import figures
    rows = [dict(cmp_row("llm-claude", "full", "full"), timestamp=t) for t in ("T1", "T2", "T3")]
    logs = tmp_path / "runs"
    logs.mkdir()
    for i, (ts, result) in enumerate((("T1", "RECOVERED"), ("T2", "NOT_RECOVERED"), ("T9", "RECOVERED"))):
        (logs / f"{i}.json").write_text(json.dumps({
            "started_at": ts, "timings_ms": {"telemetry": 10000, "agent": 5000, "gate": 20000, "total": 36000},
            "controller": {"result": result, "recheck": {"ms": 100}, "exec_ms": 9, "postcheck": {"ms": 1300}}}))
    got = figures.step_times(rows, logs)
    assert list(got) == [("llm-claude", "full")] and len(got[("llm-claude", "full")]) == 1   # T2 failed, T9 no row
    assert got[("llm-claude", "full")][0]["switch"] == 9
    files, tables = figures.detection_and_switch(rows, [], logs, tmp_path)
    assert "fig_switch_time_breakdown.svg" in files
    assert "switch 9 ms" in files["fig_switch_time_breakdown.svg"]           # configs with no runs are skipped
    assert any("Time to switch" in t["title"] for t in tables)
    files, tables = figures.detection_and_switch(rows, [], None, tmp_path)    # no logs: CSV figures only
    assert not files and len(tables) == 1


def test_result_charts_write_counts_on_the_bars():
    import figures
    held = ([cmp_row("llm-claude", "ungated", "none", unsafe=1)] + [cmp_row("llm-claude", "ungated", "none")]
            + [cmp_row("llm-claude", "full", "full", false_block=1), cmp_row("llm-claude", "full", "full")])
    dev = [det_row("ungated", "none", "C1", 0, unsafe=1), det_row("full", "full", "C1", 0)]
    files = figures.result_charts(held, dev, None)
    assert set(files) == {"fig_unsafe_actions_by_safety_layer.svg", "fig4_correct_fixes_blocked.svg"}
    assert ">50%<" in files["fig4_correct_fixes_blocked.svg"] and "Wilson" not in files["fig4_correct_fixes_blocked.svg"]
    layers = files["fig_unsafe_actions_by_safety_layer.svg"]
    assert ">1 unsafe<" in layers and ">0 unsafe<" in layers and "out of 1 test runs" in layers
    assert 'fill="#8c8c8c"' in layers and 'fill="#2a78d6"' in layers      # colour rule: grey vs blue


def test_all_runs_chart_adds_every_run_set_into_two_bars():
    import figures
    a = [cmp_row("llm-claude", "ungated", "none", unsafe=1), cmp_row("llm-claude", "full", "full")]
    b = [cmp_row("faulty", "ungated", "none", unsafe=1), cmp_row("faulty", "full", "full"),
         cmp_row("faulty", "full", "t1", unsafe=1),                            # a baseline gate: not VeriFix
         cmp_row("faulty", "full", "full", error="timeout")]                   # left out
    svg = figures.all_runs_chart([("Set A", a), ("Set B", b), ("Empty", [])])
    assert "With VeriFix, no unsafe action in 2 runs" in svg
    assert ">2 of 2<" in svg and ">0 of 2<" in svg and "Set A" not in svg
    assert "VeriFix cut unsafe actions from 1 to 1" in figures.all_runs_chart(
        [("Set A", a + [cmp_row("stub", "full", "full", unsafe=1)])])


def test_over_runs_chart_ends_at_the_totals():
    import figures
    a = [cmp_row("llm-claude", "ungated", "none", unsafe=1), cmp_row("llm-claude", "ungated", "none", unsafe=1),
         cmp_row("llm-claude", "full", "full"), cmp_row("llm-claude", "full", "full")]
    svg = figures.over_runs_chart([("Set A", a)])
    assert "2 test runs" in svg and svg.count("<polyline") == 2
    assert 'font-weight="bold" fill="#0b0b0b">2</text>' in svg and 'fill="#0b0b0b">0</text>' in svg
    assert figures.over_runs_chart([("Empty", [])]) is None


def test_baselines_chart_draws_one_line_per_method_without_udp():
    import figures
    dev = [cmp_row("faulty", "ungated", "none", unsafe=1), cmp_row("faulty", "full", "t1", unsafe=1),
           cmp_row("faulty", "full", "udp"), cmp_row("faulty", "gate-only", "full"),
           cmp_row("faulty", "full", "full")]
    more = [cmp_row("stub", "ungated", "none", unsafe=1), cmp_row("stub", "gate-only", "full"),
            cmp_row("stub", "full", "full")]
    svg = figures.baselines_chart([("More", more), ("Dev", dev)])
    assert svg.count("<polyline") == 4 and "UDP" not in svg
    assert "over 2 test runs" in svg and "run on the first 1 only" in svg
    assert ">2 unsafe<" in svg and ">0 unsafe<" in svg
    assert figures.baselines_chart([("Dev", dev[:1])]) is None
