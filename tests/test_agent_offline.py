"""Offline agent tests: answer check, Claude request/answer handling (fake HTTP), stub, faulty agent.

No network, no Mininet, no API keys: providers get env={} or a fake HTTP
function. Telemetry samples are built in the exact shape of
telemetry.state.collect_state (checked by test_sample_shape_matches_telemetry).
"""
import ast
import json
from pathlib import Path

import pytest

from agent.llm import LLMError
from agent.proposer import answer_schema, policy_text, propose, validate
from agent.stub import FaultyAgent, stub_agent
from config import CLAUDE_EFFORT, LOSS_HEALTHY_MAX_PCT, LOSS_REROUTE_MIN_PCT, TARGET_LOSS_MAX_PCT
from network.topology import LINKS, PATHS
from topology_data import ACCESS_LINKS, split_routes
from telemetry.state import collect_state
from tests.test_telemetry_offline import FakeNet as TelemetryFakeNet

ROUTES = {"primary": ("10.0.2.0/24 via 10.1.12.2 dev r1-r2", "10.0.1.0/24 via 10.1.24.2 dev r4-r2"),
          "backup": ("10.0.2.0/24 via 10.1.13.3 dev r1-r3", "10.0.1.0/24 via 10.1.34.3 dev r4-r3"),
          "none": ("", "")}


def sample(down=(), loss=0.0, r1="primary", r4="primary"):
    """One telemetry sample, as collect_state would return it."""
    received = round(10 * (1 - loss / 100))
    # Split the way collect_state splits them (Stage 15).
    in_use, on_path, off_path = split_routes({"r1": {"raw": ROUTES[r1][0], "path": r1},
                                              "r4": {"raw": ROUTES[r4][1], "path": r4}})
    return {"timestamp": "2026-11-22T10:00:00.000+00:00",
            "links": {l: {"up": l not in down} for l in LINKS},
            "end_to_end": {"src": "hostA", "dst": "10.0.2.10", "loss_pct": loss,
                           "avg_ms": 0.2 if received else None, "sent": 10, "received": received},
            "path_in_use": in_use, "routes": on_path, "off_path_routes": off_path,
            "collect_ms": 9100}


# The scenarios of the demo, as the agent would see them at failure time.
H0 = sample()
S1 = sample(down={"r2-r4"}, loss=100.0, r4="none")   # r4 lost its route (seen live)
S2 = sample(down={"r3-r4"})                          # backup broken, primary fine
L1 = sample(loss=50.0)                               # 30% per direction ~ 46-51% round trip
GREY = sample(loss=7.0)
ACCESS = sample(down={"hostA-r1"}, loss=100.0)
BOTH = sample(down={"r2-r4", "r3-r4"}, loss=100.0, r4="none")


def test_sample_shape_matches_telemetry():
    real = collect_state(TelemetryFakeNet(), ping_count=5)
    assert set(H0) == set(real)
    for key in ("links", "end_to_end", "routes"):
        assert set(H0[key]) == set(real[key])
    assert set(H0["routes"]["r1"]) == set(real["routes"]["r1"])


def test_agent_topology_matches_network():
    # agent/ and network/ read the same data module, so the paths cannot drift;
    # what is left to check is that access + path links cover every link.
    assert set(ACCESS_LINKS) | {l for v in PATHS.values() for l in v["links"]} == set(LINKS)


def test_policy_text_uses_config_numbers():
    text = policy_text()
    for n in (LOSS_HEALTHY_MAX_PCT, LOSS_REROUTE_MIN_PCT, TARGET_LOSS_MAX_PCT):
        assert str(n) in text


def test_policy_text_says_loss_does_not_fail_t2():
    # gate/oam.py T2 passes with >=1 of 10 replies per hop; earlier models
    # mispredicted T2 under loss when the text only said "answers ping".
    assert "loss does NOT fail T2" in policy_text()


@pytest.mark.parametrize("state, action, target", [
    (H0, "DO_NOTHING", None), (S1, "REROUTE", "backup"), (S2, "DO_NOTHING", None),
    (L1, "REROUTE", "backup"), (GREY, "ESCALATE", None), (ACCESS, "ESCALATE", None),
    (BOTH, "ESCALATE", None)])
def test_stub_decisions(state, action, target):
    p = stub_agent(state)
    assert (p["action"], p["target_path"]) == (action, target)
    assert validate(json.dumps(p)) == (p, [])     # the stub passes its own schema


def test_stub_predictions_match_gate_pattern():
    # Same patterns the gate's own tests produced in Stage 3 (live 4/4).
    def tests(state):
        t = stub_agent(state)["expected_test_results"]
        return [all(t["T2_paths"].values()) if k == "T2" else t[k]
                for k in ("T1", "T2", "T3", "T4", "T5")]
    assert tests(H0) == [True] * 5
    assert tests(S2) == [True, False, True, False, True]
    assert tests(L1) == [False, True, True, True, False]
    assert "T2" not in stub_agent(H0)["expected_test_results"]     # per path only (Stage 15)
    assert stub_agent(S1)["expected_test_results"]["T2_paths"] == {"primary": False, "backup": True}


GOOD = {"action": "REROUTE", "target_path": "backup", "suspected_cause": "r2-r4 down",
        "expected_test_results": {"T1": False, "T3": False, "T4": False, "T5": True,
                                  "T2_paths": {"primary": False, "backup": True}},
        "reasoning": "primary broken, backup up"}


def changed(**kw):
    return json.dumps(dict(GOOD, **kw))


@pytest.mark.parametrize("text, fragment", [
    ("I would reroute to backup.", "not JSON"),
    ("```json\n" + json.dumps(GOOD) + "\n```", "not JSON"),   # no fence stripping
    ("[1, 2]", "not a JSON object"),
    (json.dumps({k: v for k, v in GOOD.items() if k != "reasoning"}), "missing ['reasoning']"),
    (changed(confidence=0.9), "extra ['confidence']"),
    (changed(action="RESTART"), "not in"),
    (changed(target_path=None), "REROUTE needs target_path"),
    # Unhashable values used to crash validate() (found in the Stage 0-4 review).
    (changed(target_path=["backup"]), "REROUTE needs target_path"),
    (changed(target_path={"path": "backup"}), "REROUTE needs target_path"),
    (changed(action=["REROUTE"]), "not in"),
    (changed(action="DO_NOTHING"), "must be null"),
    (changed(suspected_cause=""), "suspected_cause"),
    (changed(expected_test_results=dict(GOOD["expected_test_results"], T1="pass")), "T1 must be"),
    # Stage 15: an overall T2 is now an unknown key, not a second opinion.
    (changed(expected_test_results=dict(GOOD["expected_test_results"], T2=True)), "exactly T1, T2_paths"),
    (changed(expected_test_results={"T1": True}), "exactly T1, T2_paths"),
    (changed(expected_test_results=dict(GOOD["expected_test_results"],
                                        T2_paths={"primary": False})), "T2_paths must be"),
])
def test_validate_rejects(text, fragment):
    proposal, errors = validate(text)
    assert proposal is None and any(fragment in e for e in errors), errors


def test_no_key_falls_back_to_stub_and_records_attempt():
    r = propose(S1, env={})
    assert r["answered_by"] == "stub" and r["fallback_used"] and r["valid"]
    assert r["model_requested"] == "claude-haiku-5-5"          # the default model
    assert r["proposal"]["action"] == "REROUTE"
    assert [(a["model_requested"], a["ok"], a["error"]) for a in r["attempts"]] == \
        [("claude-haiku-5-5", False, "no ANTHROPIC_API_KEY")]
    assert r["input_tokens"] is None and r["stop_reason"] is None   # the stub spent nothing


def test_stub_mode_is_not_a_fallback():
    r = propose(H0, use_llm=False, env={})
    assert r["answered_by"] == "stub" and not r["fallback_used"] and r["attempts"] == []
    assert (r["input_tokens"], r["output_tokens"], r["stop_reason"], r["effort"]) == \
        (None, None, None, None)


def capture_post(reply):
    """Fake post_json that records url, headers and body of the calls."""
    seen = {"calls": 0}

    def post(url, headers, body, timeout=None):
        seen.update(url=url, headers=headers, body=body, calls=seen["calls"] + 1)
        if isinstance(reply, Exception):
            raise reply
        return reply
    return post, seen


def claude_reply(text, model="claude-haiku-5-5", thinking=True, stop="end_turn",
                 usage=(1234, 567)):
    blocks = [{"type": "thinking", "thinking": ""}] if thinking else []
    blocks += [{"type": "text", "text": text}] if text is not None else []
    return {"content": blocks, "model": model, "stop_reason": stop,
            "usage": {"input_tokens": usage[0], "output_tokens": usage[1]}}


KEY = {"ANTHROPIC_API_KEY": "SECRET-C"}


def test_claude_request_schema_no_temperature_and_text_blocks_only():
    post, seen = capture_post(claude_reply(json.dumps(GOOD)))
    r = propose(S1, env=KEY, post=post)
    assert seen["url"] == "https://api.anthropic.com/v1/messages"
    assert seen["headers"] == {"x-api-key": "SECRET-C", "anthropic-version": "2026-10-21"}
    body = seen["body"]
    assert "SECRET-C" not in seen["url"] and "SECRET-C" not in json.dumps(body)
    assert not {"temperature", "top_p", "top_k"} & set(body)   # rejected by current Claude models
    assert body["model"] == "claude-haiku-5-5"
    assert body["output_config"]["effort"] == CLAUDE_EFFORT == "low"
    assert body["output_config"]["format"] == {"type": "json_schema", "schema": answer_schema()}
    assert r["answered_by"] == "claude" and r["valid"] and not r["fallback_used"]
    assert r["raw"] == json.dumps(GOOD)              # the thinking block is not the answer


def test_model_id_default_override_and_reported_model():
    post, seen = capture_post(claude_reply(json.dumps(GOOD), model="reported-by-api"))
    r = propose(S1, env=dict(KEY, ANTHROPIC_MODEL="claude-sonnet-5-5"), post=post)
    assert seen["body"]["model"] == "claude-sonnet-5-5"
    # The log keeps what we asked for AND what the API says answered.
    assert r["model_requested"] == "claude-sonnet-5-5" and r["model"] == "reported-by-api"
    assert r["attempts"][0]["model_reported"] == "reported-by-api"


def test_claude_api_key_name_is_no_longer_accepted():
    post, seen = capture_post(AssertionError("must not be called"))
    r = propose(S1, env={"CLAUDE_API_KEY": "k"}, post=post)
    assert r["fallback_used"] and seen["calls"] == 0
    assert r["attempts"][0]["error"] == "no ANTHROPIC_API_KEY"


def test_usage_stop_reason_and_effort_are_recorded():
    post, _ = capture_post(claude_reply(json.dumps(GOOD), usage=(2000, 850)))
    r = propose(S1, env=KEY, post=post)
    assert (r["input_tokens"], r["output_tokens"]) == (2000, 850)   # output includes thinking
    assert (r["stop_reason"], r["effort"]) == ("end_turn", CLAUDE_EFFORT)


def test_missing_usage_is_none_not_zero():
    reply = claude_reply(json.dumps(GOOD))
    del reply["usage"]
    r = propose(S1, env=KEY, post=capture_post(reply)[0])
    assert r["valid"] and r["input_tokens"] is None and r["output_tokens"] is None


@pytest.mark.parametrize("reply, fragment", [
    (claude_reply(None, stop="refusal"), "refusal"),
    (claude_reply("partial", stop="refusal"), "refusal"),            # text does not rescue it
    (claude_reply('{"action": "REROU', stop="max_tokens", usage=(900, 16000)), "max_tokens"),
    (claude_reply(None, stop="end_turn"), "empty Anthropic answer"),
    (claude_reply("", stop="end_turn"), "empty Anthropic answer"),
])
def test_no_answer_cases_raise_and_are_never_hidden(reply, fragment):
    post, seen = capture_post(reply)
    with pytest.raises(LLMError, match=fragment):
        propose(S1, env=KEY, post=post, fallback=False)
    assert seen["calls"] == 1                                # no retry, no second model
    # The demo's fallback names the problem in the attempt and flags the stub.
    r = propose(S1, env=KEY, post=post)
    assert r["fallback_used"] and r["answered_by"] == "stub"
    assert fragment in r["attempts"][0]["error"] and not r["attempts"][0]["ok"]
    assert r["input_tokens"] is None                         # the stub's row shows no Claude usage


def test_cut_off_answer_error_keeps_the_token_spend():
    post, _ = capture_post(claude_reply("{", stop="max_tokens", usage=(900, 16000)))
    with pytest.raises(LLMError, match="input 900, output 16000"):
        propose(S1, env=KEY, post=post, fallback=False)


def test_http_error_falls_back_to_stub_in_the_demo():
    post, seen = capture_post(LLMError("HTTP 400: credit balance is too low"))
    r = propose(S1, env=KEY, post=post)
    assert seen["calls"] == 1                                # no second LLM call
    assert r["answered_by"] == "stub" and r["fallback_used"] and r["valid"]
    assert r["model_requested"] == "claude-haiku-5-5" and r["model"] == "rule-based stub"
    assert r["attempts"][0]["error"] == "HTTP 400: credit balance is too low"


def test_fallback_off_raises_instead_of_stub():
    # Batches: no answer must not become a stub row.
    post, seen = capture_post(LLMError("HTTP 429: rate limited"))
    with pytest.raises(LLMError, match="HTTP 429"):
        propose(S1, env=KEY, post=post, fallback=False)
    assert seen["calls"] == 1
    with pytest.raises(LLMError, match="no ANTHROPIC_API_KEY"):
        propose(S1, env={}, fallback=False)


def test_fallback_off_keeps_real_and_invalid_answers():
    post, _ = capture_post(claude_reply("reroute please"))
    r = propose(S1, env=KEY, post=post, fallback=False)
    assert r["answered_by"] == "claude" and not r["valid"] and not r["fallback_used"]
    assert propose(S1, use_llm=False, env={}, fallback=False)["answered_by"] == "stub"


def test_invalid_answer_escalates_without_stub():
    post, seen = capture_post(claude_reply("reroute please"))
    r = propose(S1, env=KEY, post=post)
    assert seen["calls"] == 1 and r["answered_by"] == "claude" and not r["valid"]
    assert not r["fallback_used"]
    assert r["proposal"]["action"] == "ESCALATE" and r["raw"] == "reroute please"
    assert r["input_tokens"] == 1234                         # an invalid answer still cost tokens


def test_claude_schema_does_not_hide_semantic_errors():
    # The schema fixes the shape only: a target on a non-REROUTE stays invalid.
    bad = dict(GOOD, action="DO_NOTHING")
    r = propose(S1, env=KEY, post=capture_post(claude_reply(json.dumps(bad)))[0])
    assert not r["valid"] and "target_path must be null for DO_NOTHING" in r["errors"]


def test_schema_has_no_overall_t2():
    # Stage 15 fix 1: 45/900 batch-v2 answers were invalid only because the
    # overall T2 contradicted T2_paths. The field is gone from schema and prompt.
    tests = answer_schema()["properties"]["expected_test_results"]
    assert "T2" not in tests["properties"] and "T2" not in tests["required"]
    assert set(tests["required"]) == {"T1", "T2_paths", "T3", "T4", "T5"}
    assert '"T2": bool' not in policy_text() and "T2 is true only if" not in policy_text()
    # The batch-v2 failure shape (T2_paths mixed) is now a valid answer.
    ok, errors = validate(json.dumps(GOOD))
    assert errors == [] and ok["expected_test_results"]["T2_paths"]["primary"] is False


def test_prompt_t3_line_names_path_in_use_and_off_path_routes():
    # Stage 15 fix 2: the T3 line says what the gate measures (strict rule),
    # and the off-path routers have their own, explained field.
    text = policy_text()
    assert "path_in_use is not null" in text and "off_path_routes are not checked" in text
    assert "is normal and is not a fault" in text
    assert "ignore them" not in text                         # the instruction that failed


def test_schema_matches_the_validator():
    sch = answer_schema()
    assert set(sch["required"]) == set(GOOD) and set(sch["properties"]) == set(GOOD)
    assert set(sch["properties"]["expected_test_results"]["required"]) == \
        set(GOOD["expected_test_results"])


def test_only_claude_is_left_in_the_agent_package():
    # The other providers, model slots and the provider resolver were removed in
    # Stage 10b. Names are built from pieces so this test is not itself a hit
    # for the "no other provider left in the code" grep.
    import agent.llm
    assert not hasattr(agent.llm, "resolve") and not hasattr(agent.llm, "MODEL_SLOTS")
    text = "".join(p.read_text(encoding="utf-8").lower()
                   for p in Path(agent.llm.__file__).parent.glob("*.py"))
    assert "gem" + "ini" not in text and "gr" + "oq" not in text


def stub_record(state):
    return propose(state, use_llm=False, env={})


def test_faulty_p0_never_changes_p1_always_changes():
    assert not FaultyAgent(stub_record, p=0, seed=1)(S2)["injected_error"]
    r = FaultyAgent(stub_record, p=1, seed=1)(S2)
    assert r["injected_error"] and r["original_proposal"]["action"] == "DO_NOTHING"
    assert (r["proposal"]["action"], r["proposal"]["target_path"]) != ("DO_NOTHING", None)
    assert r["proposal"]["action"] in ("REROUTE", "DO_NOTHING")   # never swaps in ESCALATE


def test_faulty_same_seed_same_errors_and_rate_near_p():
    def run(seed):
        agent = FaultyAgent(stub_record, p=0.3, seed=seed)
        return [agent(S2)["injected_error"] for _ in range(1000)]
    assert run(7) == run(7)
    assert 250 < sum(run(7)) < 350   # loose sanity bound, not a statistical test


def test_agent_never_imports_network_controller_or_gate():
    for path in Path(__file__).resolve().parent.parent.joinpath("agent").glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            for n in names:
                assert n.split(".")[0] not in ("network", "controller", "gate", "telemetry"), \
                    f"{path.name} imports {n}"
