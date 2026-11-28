"""Stage 4 offline tests: agent schema check, Gemini model choice + stub fallback, stub, faulty agent.

No network, no Mininet, no API keys: providers get env={} or a fake HTTP
function. Telemetry samples are built in the exact shape of
telemetry.state.collect_state (checked by test_sample_shape_matches_telemetry).
"""
import ast
import json
from pathlib import Path

import pytest

from agent.llm import LLMError, configured_models, resolve
from agent.proposer import answer_schema, policy_text, propose, validate
from agent.stub import FaultyAgent, stub_agent
from config import LOSS_HEALTHY_MAX_PCT, LOSS_REROUTE_MIN_PCT, TARGET_LOSS_MAX_PCT
from network.topology import LINKS, PATHS
from topology_data import ACCESS_LINKS
from telemetry.state import collect_state
from tests.test_telemetry_offline import FakeNet as TelemetryFakeNet

ROUTES = {"primary": ("10.0.2.0/24 via 10.1.12.2 dev r1-r2", "10.0.1.0/24 via 10.1.24.2 dev r4-r2"),
          "backup": ("10.0.2.0/24 via 10.1.13.3 dev r1-r3", "10.0.1.0/24 via 10.1.34.3 dev r4-r3"),
          "none": ("", "")}


def sample(down=(), loss=0.0, r1="primary", r4="primary"):
    """One telemetry sample, as collect_state would return it."""
    received = round(10 * (1 - loss / 100))
    return {"timestamp": "2026-11-22T10:00:00.000+00:00",
            "links": {l: {"up": l not in down} for l in LINKS},
            "end_to_end": {"src": "hostA", "dst": "10.0.2.10", "loss_pct": loss,
                           "avg_ms": 0.2 if received else None, "sent": 10, "received": received},
            "routes": {"r1": {"raw": ROUTES[r1][0], "path": r1},
                       "r4": {"raw": ROUTES[r4][1], "path": r4}},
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
    # gate/oam.py T2 passes with >=1 of 10 replies per hop; both Gemini models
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
        return [t[k] for k in ("T1", "T2", "T3", "T4", "T5")]
    assert tests(H0) == [True] * 5
    assert tests(S2) == [True, False, True, False, True]
    assert tests(L1) == [False, True, True, True, False]
    assert stub_agent(S1)["expected_test_results"]["T2_paths"] == {"primary": False, "backup": True}


GOOD = {"action": "REROUTE", "target_path": "backup", "suspected_cause": "r2-r4 down",
        "expected_test_results": {"T1": False, "T2": False, "T3": False, "T4": False, "T5": True,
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
    (changed(expected_test_results=dict(GOOD["expected_test_results"], T2=True)), "contradicts"),
    (changed(expected_test_results={"T1": True}), "exactly T1-T5"),
])
def test_validate_rejects(text, fragment):
    proposal, errors = validate(text)
    assert proposal is None and any(fragment in e for e in errors), errors


def test_no_key_falls_back_to_stub_and_records_attempt():
    r = propose(S1, env={})
    assert r["answered_by"] == "stub" and r["fallback_used"] and r["valid"]
    assert r["model_requested"] == "gemini-3.5-flash"          # default model A
    assert r["proposal"]["action"] == "REROUTE"
    assert [(a["model_requested"], a["ok"], a["error"]) for a in r["attempts"]] == \
        [("gemini-3.5-flash", False, "no GEMINI_API_KEY")]


def test_stub_mode_is_not_a_fallback():
    r = propose(H0, use_llm=False, env={})
    assert r["answered_by"] == "stub" and not r["fallback_used"] and r["attempts"] == []


def fake_post(replies):
    """A stand-in for llm.post_json: pops one reply (or exception) per call."""
    calls = []

    def post(url, headers, body, timeout=None):
        calls.append(url)
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply
    return post, calls


def gemini_reply(text, model):
    return {"candidates": [{"content": {"parts": [{"text": text}]}}], "modelVersion": model}


KEY = {"GEMINI_API_KEY": "y"}


@pytest.mark.parametrize("env, model, expect_url", [
    (KEY, None, "models/gemini-3.5-flash:"),                          # default A
    (dict(KEY, GEMINI_MODEL_A="m-a", GEMINI_MODEL_B="m-b"), None, "models/m-a:"),
    (dict(KEY, GEMINI_MODEL_A="m-a", GEMINI_MODEL_B="m-b"), "m-b", "models/m-b:"),
])
def test_model_selection_and_reported_model(env, model, expect_url):
    post, calls = fake_post([gemini_reply(json.dumps(GOOD), "reported-by-api")])
    r = propose(S1, model=model, env=env, post=post)
    assert len(calls) == 1 and expect_url in calls[0]
    assert r["answered_by"] == "gemini" and r["valid"] and not r["fallback_used"]
    # The log keeps what we asked for AND what the API says answered
    # (live: gemini-3.5-flash was answered by gemini-3.6-flash).
    assert r["model_requested"] == expect_url[7:-1] and r["model"] == "reported-by-api"


def test_configured_models_defaults():
    assert configured_models({}) == ["gemini-3.5-flash", "gemini-3.5-flash-lite"]


def test_http_error_falls_back_to_stub_never_to_other_model():
    post, calls = fake_post([LLMError("HTTP 429: quota")])
    r = propose(S1, model="gemini-3.5-flash-lite", env=KEY, post=post)
    assert len(calls) == 1                                  # no second LLM call
    assert r["answered_by"] == "stub" and r["fallback_used"] and r["valid"]
    assert r["model_requested"] == "gemini-3.5-flash-lite" and r["model"] == "rule-based stub"
    assert r["attempts"][0]["error"] == "HTTP 429: quota" and r["attempts"][0]["ok"] is False


def test_fallback_off_raises_instead_of_stub():
    # Stage 9 batches: no answer must not become a stub row for this model.
    post, calls = fake_post([LLMError("HTTP 429: quota")])
    with pytest.raises(LLMError, match="HTTP 429"):
        propose(S1, model="groq", env={"GROQ_API_KEY": "k"}, post=post, fallback=False)
    assert len(calls) == 1
    with pytest.raises(LLMError, match="no GROQ_API_KEY"):
        propose(S1, model="groq", env={}, fallback=False)


def test_fallback_off_keeps_real_and_invalid_answers():
    post, _ = fake_post([gemini_reply("reroute please", "m")])
    r = propose(S1, env=KEY, post=post, fallback=False)
    assert r["answered_by"] == "gemini" and not r["valid"] and not r["fallback_used"]
    assert propose(S1, use_llm=False, env={}, fallback=False)["answered_by"] == "stub"


def test_invalid_answer_escalates_without_stub():
    post, calls = fake_post([gemini_reply("reroute please", "gemini-3.5-flash")])
    r = propose(S1, env=KEY, post=post)
    assert len(calls) == 1 and r["answered_by"] == "gemini" and not r["valid"]
    assert not r["fallback_used"]
    assert r["proposal"]["action"] == "ESCALATE" and r["raw"] == "reroute please"


def test_key_never_in_url():
    post, calls = fake_post([gemini_reply(json.dumps(GOOD), "m")])
    propose(S1, env={"GEMINI_API_KEY": "SECRET123"}, post=post)
    assert "SECRET123" not in calls[0]


# --- Groq and Claude (added after Stage 7) --------------------------------

def capture_post(reply):
    """Fake post_json that records url, headers and body of the one call."""
    seen = {}

    def post(url, headers, body, timeout=None):
        seen.update(url=url, headers=headers, body=body)
        if isinstance(reply, Exception):
            raise reply
        return reply
    return post, seen


def groq_reply(text, model):
    return {"choices": [{"message": {"content": text}}], "model": model}


def claude_reply(text, model, thinking=True):
    blocks = [{"type": "thinking", "thinking": ""}] if thinking else []
    return {"content": blocks + [{"type": "text", "text": text}], "model": model,
            "stop_reason": "end_turn"}


@pytest.mark.parametrize("model, env, provider, model_id", [
    ("A", {}, "gemini", "gemini-3.5-flash"),
    ("groq", {}, "groq", "openai/gpt-oss-120b"),
    ("claude", {}, "anthropic", "claude-haiku-5-5"),
    ("claude", {"ANTHROPIC_MODEL": "claude-sonnet-5-5"}, "anthropic", "claude-sonnet-5-5"),
    ("groq:qwen/qwen3-32b", {}, "groq", "qwen/qwen3-32b"),
    ("gemini-3.5-flash-lite", {}, "gemini", "gemini-3.5-flash-lite"),   # bare id = Gemini
])
def test_resolve_model_slots(model, env, provider, model_id):
    assert resolve(model, env) == (provider, model_id)


def test_groq_request_and_reported_model():
    post, seen = capture_post(groq_reply(json.dumps(GOOD), "openai/gpt-oss-120b"))
    r = propose(S1, model="groq", env={"GROQ_API_KEY": "SECRET-G"}, post=post)
    assert seen["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert seen["headers"] == {"Authorization": "Bearer SECRET-G"}
    assert seen["body"]["temperature"] == 0
    assert seen["body"]["response_format"] == {"type": "json_object"}
    assert [m["role"] for m in seen["body"]["messages"]] == ["system", "user"]
    assert r["answered_by"] == "groq" and r["valid"] and not r["fallback_used"]
    assert r["attempts"][0]["provider"] == "groq"
    assert r["model_requested"] == "openai/gpt-oss-120b"


def test_groq_json_validate_failed_is_a_model_error_not_a_fallback():
    err = LLMError('HTTP 400: {"error": {"code": "json_validate_failed"}}')
    post, _ = capture_post(err)
    r = propose(S1, model="groq", env={"GROQ_API_KEY": "k"}, post=post)
    assert r["answered_by"] == "groq" and not r["fallback_used"]
    assert not r["valid"] and r["proposal"]["action"] == "ESCALATE"


def test_claude_request_schema_no_temperature_and_text_blocks_only():
    post, seen = capture_post(claude_reply(json.dumps(GOOD), "claude-haiku-5-5"))
    r = propose(S1, model="claude", env={"CLAUDE_API_KEY": "SECRET-C"}, post=post)
    assert seen["url"] == "https://api.anthropic.com/v1/messages"
    assert seen["headers"] == {"x-api-key": "SECRET-C", "anthropic-version": "2026-10-21"}
    body = seen["body"]
    assert "temperature" not in body                 # rejected by current Claude models
    assert body["output_config"]["effort"] == "medium"
    assert body["output_config"]["format"] == {"type": "json_schema", "schema": answer_schema()}
    assert r["answered_by"] == "anthropic" and r["valid"] and r["model"] == "claude-haiku-5-5"
    assert r["raw"] == json.dumps(GOOD)              # the thinking block is not the answer


def test_anthropic_api_key_wins_over_claude_api_key():
    post, seen = capture_post(claude_reply(json.dumps(GOOD), "m", thinking=False))
    propose(S1, model="claude", env={"ANTHROPIC_API_KEY": "std", "CLAUDE_API_KEY": "alt"},
            post=post)
    assert seen["headers"]["x-api-key"] == "std"


def test_claude_schema_does_not_hide_semantic_errors():
    # The schema fixes the shape only: T2 contradicting T2_paths stays invalid.
    bad = json.loads(json.dumps(GOOD))
    bad["expected_test_results"]["T2"] = not bad["expected_test_results"]["T2"]
    post, _ = capture_post(claude_reply(json.dumps(bad), "m"))
    r = propose(S1, model="claude", env={"CLAUDE_API_KEY": "k"}, post=post)
    assert not r["valid"] and "T2 contradicts T2_paths" in r["errors"]


def test_schema_matches_the_validator():
    sch = answer_schema()
    assert set(sch["required"]) == set(GOOD) and set(sch["properties"]) == set(GOOD)
    assert set(sch["properties"]["expected_test_results"]["required"]) ==         set(GOOD["expected_test_results"])


@pytest.mark.parametrize("model, missing", [
    ("groq", "no GROQ_API_KEY"), ("claude", "no ANTHROPIC_API_KEY or CLAUDE_API_KEY")])
def test_new_providers_without_key_fall_back_to_stub(model, missing):
    post, _ = capture_post(AssertionError("must not be called"))
    r = propose(S1, model=model, env={}, post=post)
    assert r["answered_by"] == "stub" and r["fallback_used"]
    assert r["attempts"][0]["error"] == missing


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
