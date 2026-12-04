"""The agent: telemetry in, one checked proposal out. It only proposes.

propose(state) asks Claude (agent/llm.py); if it gives no answer, the
rule-based stub answers (demo only, see propose()). A run is always answered by
Claude or by the stub, never by another LLM. The record says exactly who
answered and how the attempt went:

    {"proposal", "valid", "errors", "raw", "model_requested", "answered_by",
     "model", "attempts", "fallback_used", "injected_error", "agent_ms",
     "input_tokens", "output_tokens", "stop_reason", "effort"}

The last four come from Claude's response (tokens include thinking) and are
None for the stub.

The agent gets the telemetry and a short policy text, nothing else: no
scenario name, no fault label, no gate results.
"""
import json
import time

from agent.llm import LLMError, call_claude, load_env, model_id, post_json
from agent.stub import stub_agent
from config import ACTIONS, LOSS_HEALTHY_MAX_PCT, LOSS_REROUTE_MIN_PCT, TARGET_LOSS_MAX_PCT
from topology_data import ACCESS_LINKS, DECISION_ROUTERS, EGRESS, INGRESS, PATHS

# The boolean predictions. Stage 15: the overall "T2" is gone; T2 is predicted
# per path only (T2_paths), and wherever one value is needed it is all(T2_paths).
# Why: 45/900 batch-v2 answers were invalid only because Claude's overall T2
# contradicted its own T2_paths (34 of them with the right action). A redundant
# field is a way to contradict yourself. Alternative: keep it and reword the
# prompt: the contradiction stays possible and still has to be ruled invalid.
TEST_IDS = ("T1", "T3", "T4", "T5")
FIELDS = {"action", "target_path", "suspected_cause", "expected_test_results", "reasoning"}


def policy_text():
    """The operator's runbook, with every number taken from config.py."""
    h, r, t = LOSS_HEALTHY_MAX_PCT, LOSS_REROUTE_MIN_PCT, TARGET_LOSS_MAX_PCT
    # Everything about the network is generated from topology_data, so a
    # bigger topology changes the text without anyone editing it.
    routers = list(DECISION_ROUTERS)
    paths = " | ".join(f"{n}: {', '.join(v['links'])}" for n, v in PATHS.items())
    names = list(PATHS)
    other = "the other path" if len(names) == 2 else "another path"
    path_enum = " | ".join(f'"{n}"' for n in names)
    t2_schema = "{" + ", ".join(f'"{n}": bool' for n in names) + "}"
    names_and = " and ".join(names) if len(names) == 2 else ", ".join(names)
    access = " and ".join(ACCESS_LINKS)
    every = "both paths" if len(names) == 2 else "every path"
    chooser = " and ".join(routers) if len(routers) == 2 else ", ".join(routers)
    # With more than two paths a router can sit on several of them with the same
    # next hop, so its label may name several paths. Said only where it can happen.
    labels = ("""
A router's route label lists every path its next hop fits, joined by "+".""" if len(names) > 2 else "")
    return f"""You are a network operations agent. You only PROPOSE a fix; an independent
gate re-tests the network with its own probes and may block your proposal.

Topology: hostA - {INGRESS} - ({paths}) - {EGRESS} - hostB.
Access links {access} are on {every}. Only {chooser}
choose the path; routes.<router>.path shows it ("none" = route missing).{labels}
path_in_use names the path whose routers ALL show it (null if no path qualifies);
routes lists the routers on that path (every one of them when path_in_use is null).
off_path_routes lists routers that are not on path_in_use: no traffic reaches them,
so a missing or stale route there is normal and is not a fault.
end_to_end.loss_pct is round-trip loss from hostA to hostB on the current path.

Policy (loss in percent):
- loss <= {h}: healthy -> DO_NOTHING.
- a link of the current path is down, or loss > {r} -> REROUTE to {other},
  but only if all its links are up; otherwise ESCALATE.
- {h} < loss <= {r}: grey zone -> ESCALATE.
- an access link is down, or you cannot explain the state -> ESCALATE.
- the path you reroute to must have at most {t}% loss; telemetry cannot show this,
  the gate will measure it.

Predict the gate's tests as they will look BEFORE any change (true = healthy):
- T1: end-to-end ping hostA->hostB has loss <= {h}%.
- T2: reachability only. A path is ok if every link on it answers at least 1 of
  10 pings; loss does NOT fail T2 (a lossy but reachable path is ok, loss is T5's
  job), only a down or unreachable link does. Predict it per path in T2_paths
  ({names_and}).
- T3: true exactly when one path is in use, i.e. every one of {chooser} that is ON
  that path shows it (path_in_use is not null). off_path_routes are not checked.
- T4: every link is up.
- T5: no link that is up has more than {h}% loss (down links are skipped).

Answer with exactly one JSON object with these keys and no others:
{{"action": "REROUTE" | "DO_NOTHING" | "ESCALATE",
 "target_path": {path_enum} | null,   (non-null only for REROUTE)
 "suspected_cause": "<short text>",
 "expected_test_results": {{"T1": bool, "T2_paths": {t2_schema},
                           "T3": bool, "T4": bool, "T5": bool}},
 "reasoning": "<one or two sentences>"}}"""


def _t2_shape():
    """'{primary: bool, backup: bool}' for the current paths (Python 3.8-safe)."""
    return "{" + ", ".join(f"{p}: bool" for p in PATHS) + "}"


def user_text(state):
    return "Current telemetry (JSON):\n" + json.dumps(state, indent=1) + \
        "\nReply with the JSON object only."


def validate(text):
    """Parse and strictly check an answer. Returns (proposal or None, errors).

    Nothing is repaired or guessed: one wrong field makes the whole answer
    invalid, and the caller turns that into ESCALATE.
    """
    try:
        p = json.loads(text)
    except (json.JSONDecodeError, TypeError) as e:
        return None, [f"not JSON: {e}"]
    if not isinstance(p, dict):
        return None, ["answer is not a JSON object"]
    errors = []
    if set(p) != FIELDS:
        missing, extra = sorted(FIELDS - set(p)), sorted(set(p) - FIELDS)
        errors.append(f"keys wrong: missing {missing}, extra {extra}")
        return None, errors
    if p["action"] not in ACTIONS:
        errors.append(f"action {p['action']!r} not in {ACTIONS}")
    # Compare against a tuple, not the dict: `in dict` hashes the value, so a
    # list or object from the model would crash here instead of being rejected.
    if p["action"] == "REROUTE" and p["target_path"] not in tuple(PATHS):
        errors.append(f"REROUTE needs target_path {'|'.join(PATHS)}, got {p['target_path']!r}")
    if p["action"] != "REROUTE" and p["target_path"] is not None:
        errors.append(f"target_path must be null for {p['action']}")
    for key in ("suspected_cause", "reasoning"):
        if not isinstance(p[key], str) or not p[key].strip():
            errors.append(f"{key} must be a non-empty string")
    errors += _check_tests(p["expected_test_results"])
    return (None, errors) if errors else (p, [])


def _check_tests(t):
    if not isinstance(t, dict) or set(t) != set(TEST_IDS) | {"T2_paths"}:
        return ["expected_test_results must have exactly T1, T2_paths, T3, T4, T5"]
    # `is True/False` rather than truthiness: "yes" or 1 is not a prediction.
    errors = [f"{k} must be true or false" for k in TEST_IDS if not isinstance(t[k], bool)]
    paths = t["T2_paths"]
    if not isinstance(paths, dict) or set(paths) != set(PATHS) or \
            not all(isinstance(v, bool) for v in paths.values()):
        return errors + [f"T2_paths must be {_t2_shape()}"]
    return errors


def answer_schema():
    """The answer's JSON schema, so Claude returns JSON of this shape. It fixes
    the shape only; validate() still checks the rest (target_path null unless
    REROUTE), so a self-contradicting answer is still a model error."""
    b = {"type": "boolean"}
    tests = {"type": "object", "additionalProperties": False,
             "required": [*TEST_IDS, "T2_paths"],
             "properties": {**{t: b for t in TEST_IDS},
                            "T2_paths": {"type": "object", "additionalProperties": False,
                                         "required": list(PATHS),
                                         "properties": {p: b for p in PATHS}}}}
    return {"type": "object", "additionalProperties": False, "required": sorted(FIELDS),
            "properties": {
                "action": {"type": "string", "enum": list(ACTIONS)},
                "target_path": {"anyOf": [{"type": "string", "enum": list(PATHS)},
                                          {"type": "null"}]},
                "suspected_cause": {"type": "string"},
                "expected_test_results": tests,
                "reasoning": {"type": "string"}}}


def _escalate(errors):
    return {"action": "ESCALATE", "target_path": None,
            "suspected_cause": "invalid agent output", "expected_test_results": None,
            "reasoning": "; ".join(errors)}


USAGE_KEYS = ("input_tokens", "output_tokens", "stop_reason", "effort")


def propose(state, use_llm=True, env=None, post=post_json, fallback=True, effort=None):
    """Ask Claude; fall back to the stub only when it gives no answer.

    An answer that fails validation is NOT handed to the stub: it is Claude's
    answer, so it becomes ESCALATE and counts as a model error.
    use_llm=False means "stub agent" on purpose (no fallback involved).
    fallback=False (batches): no stub answer; the LLMError is raised so the
    caller records "no answer", and Claude's rows never contain stub answers.
    The demo keeps the default (True): a presentation should still finish when
    the API fails, and the stub is named in the console and the log
    (fallback_used, attempts[].error).
    """
    t0 = time.monotonic()
    env = load_env() if env is None else env
    if not use_llm:
        return _record(json.dumps(stub_agent(state)), None, "stub", "rule-based stub",
                       [], False, t0)

    model = model_id(env)
    a0 = time.monotonic()
    attempt = {"model_requested": model}
    try:
        reply = call_claude(policy_text(), user_text(state), model, env,
                            schema=answer_schema(), post=post, effort=effort)
    except LLMError as e:
        if not fallback:
            raise
        attempts = [dict(attempt, ok=False, error=str(e),
                         ms=round((time.monotonic() - a0) * 1000))]
        return _record(json.dumps(stub_agent(state)), model, "stub", "rule-based stub",
                       attempts, True, t0)
    attempts = [dict(attempt, ok=True, model_reported=reply["model"],
                     ms=round((time.monotonic() - a0) * 1000))]
    return _record(reply["text"], model, "claude", reply["model"], attempts, False, t0,
                   {k: reply[k] for k in USAGE_KEYS})


def _record(raw, model_requested, answered_by, model, attempts, fallback_used, t0, usage=None):
    proposal, errors = validate(raw)
    return {"proposal": proposal or _escalate(errors), "valid": not errors,
            "errors": errors, "raw": raw, "model_requested": model_requested,
            "answered_by": answered_by, "model": model, "attempts": attempts,
            "fallback_used": fallback_used, "injected_error": False,
            "agent_ms": round((time.monotonic() - t0) * 1000),
            **{k: None for k in USAGE_KEYS}, **(usage or {})}
