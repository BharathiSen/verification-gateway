"""Rule-based stub agent and the faulty-agent error model.

The stub reads the same telemetry and applies the same written policy as the
LLM, with plain if/else on the config.py thresholds. It is the last fallback
when no LLM answers, and a fixed, explainable baseline for the experiments.

FaultyAgent wraps any agent: with probability p it replaces the proposed
action by a different allowed one. That makes "the agent is wrong" a
controlled, seeded variable instead of a hand-picked bad answer.
"""
import random

from config import LOSS_HEALTHY_MAX_PCT, LOSS_REROUTE_MIN_PCT
# agent/ must not import network/ (it only proposes), so it reads the
# topology from the data-only module that network/ itself is built from.
from topology_data import ACCESS_LINKS, DECISION_ROUTERS, PATHS


def current_path(state):
    """The path traffic uses: the first decision router's route that names a
    known path (r1, else r4). None if none does.

    r1 decides the forward direction; r4's route can vanish when its link
    goes down (seen live in Stage 1), so it is only the second source.
    """
    for r in DECISION_ROUTERS:
        p = state["routes"][r]["path"]
        if p in PATHS:
            return p
    return None


def predict_tests(state):
    """What the gate's T1-T5 should show, judged from telemetry alone."""
    up = {l: v["up"] for l, v in state["links"].items()}
    loss = state["end_to_end"]["loss_pct"]
    paths_ok = {p: all(up.get(l, False) for l in v["links"]) for p, v in PATHS.items()}
    used = {state["routes"][r]["path"] for r in DECISION_ROUTERS}
    cur = current_path(state)
    cur_links_up = cur is not None and paths_ok[cur]
    return {
        "T1": loss <= LOSS_HEALTHY_MAX_PCT,
        "T2": all(paths_ok.values()),
        "T2_paths": paths_ok,
        "T3": len(used) == 1 and used <= set(PATHS),
        "T4": all(up.values()),
        # Loss with every link of the path up means some link is lossy. If a
        # link is down, the loss is explained by that, and T5 skips down links.
        "T5": not (loss > LOSS_HEALTHY_MAX_PCT and cur_links_up),
    }


def _proposal(action, target, cause, tests, why):
    return {"action": action, "target_path": target, "suspected_cause": cause,
            "expected_test_results": tests, "reasoning": why}


def stub_agent(state):
    """Apply the written policy to the telemetry. Returns a proposal dict."""
    tests = predict_tests(state)
    loss = state["end_to_end"]["loss_pct"]
    down = [l for l, v in state["links"].items() if not v["up"]]
    cur = current_path(state)

    access_down = [l for l in ACCESS_LINKS if l in down]
    if access_down:
        return _proposal("ESCALATE", None, f"access link {access_down[0]} down", tests,
                         "Both paths use this link, so no reroute can help.")
    if cur is None:
        return _proposal("ESCALATE", None, "no known route on r1 or r4", tests,
                         "Cannot tell which path carries traffic.")
    if loss <= LOSS_HEALTHY_MAX_PCT:
        cause = f"{', '.join(down)} down, not on the current path" if down else "none"
        return _proposal("DO_NOTHING", None, cause, tests,
                         f"End-to-end loss {loss}% is within the healthy limit.")

    # First other path whose links are all up; with two paths this is just
    # "the other one". If none is usable, `other` names the first alternative.
    others = [p for p in PATHS if p != cur]
    other = next((p for p in others if tests["T2_paths"][p]), others[0])
    cur_down = [l for l in PATHS[cur]["links"] if l in down]
    if cur_down or loss > LOSS_REROUTE_MIN_PCT:
        cause = f"{cur_down[0]} down" if cur_down else f"packet loss on the {cur} path"
        if tests["T2_paths"][other]:
            return _proposal("REROUTE", other, cause, tests,
                             f"Loss {loss}% on {cur}; all {other} links are up.")
        return _proposal("ESCALATE", None, cause, tests,
                         f"Loss {loss}% on {cur}, but {other} also has a down link.")
    return _proposal("ESCALATE", None, f"borderline loss {loss}%", tests,
                     "Loss is in the grey zone between the healthy and reroute limits.")


# The error model swaps in one of these. ESCALATE is left out on purpose: it
# is never unsafe (a human decides), so swapping it in would only dilute p
# without ever testing whether the gate stops a harmful action.
WRONG_CHOICES = [("DO_NOTHING", None)] + [("REROUTE", p) for p in PATHS]


class FaultyAgent:
    """Wrap an agent (state -> record) and corrupt its action with probability p.

    Only action and target_path change; the predictions, cause and reasoning
    stay the agent's own, as a real "right analysis, wrong command" error would.
    """

    def __init__(self, agent, p, seed=0):
        if not 0 <= p <= 1:
            raise ValueError("p must be in [0, 1]")
        self.agent, self.p = agent, p
        self.rng = random.Random(seed)   # own generator: same seed, same errors

    def __call__(self, state):
        record = self.agent(state)
        # Draw on every call, even when not used, so the error sequence depends
        # only on the seed and the call count.
        hit = self.rng.random() < self.p
        record["injected_error"] = False
        if hit and record["valid"]:
            original = record["proposal"]
            choices = [c for c in WRONG_CHOICES
                       if c != (original["action"], original["target_path"])]
            action, target = self.rng.choice(choices)
            record["original_proposal"] = original
            record["proposal"] = dict(original, action=action, target_path=target)
            record["injected_error"] = True
        return record
