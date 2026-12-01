"""Fixed rules for every run, written down before any experiment.

The gate, the controller and the agent's policy text all read these values,
so no component can quietly use a different number. Change them only between
experiment series, never during one, and note the change in the run logs.
"""
# Data only (no Mininet): picks the scenario table of the active topology.
from topology_data import NAME as _TOPOLOGY

# Round-trip loss thresholds, in percent.
LOSS_HEALTHY_MAX_PCT = 5.0    # at or below: healthy, so DO_NOTHING is right
LOSS_REROUTE_MIN_PCT = 10.0   # above, on the current path: REROUTE is right
# Between the two is a grey zone: the gate ESCALATEs to a human rather than
# letting random borderline loss flip the decision from run to run.
TARGET_LOSS_MAX_PCT = 2.0     # the path we reroute TO must be ~0% (<=1 of 50 probes)

ACTIONS = ("REROUTE", "DO_NOTHING", "ESCALATE")

# Claude's thinking effort, sent with every request and logged with every run.
# Fixed to "low" after the Stage 14 pilot (2026-12-01, diamond, 20 runs each):
# low 18/20 correct, medium 17/20 (not a real difference at n=20), low ~17%
# fewer output tokens. Haiku 5.5's own default is "medium". Change it only
# between experiment series.
CLAUDE_EFFORT = "low"
EFFORT_CHOICES = ("low", "medium", "high")

# Batch budget (Stage 14). Prices per million tokens for claude-haiku-5-5 as
# written in PLAN.md (2026-11-28). Check them on Anthropic's price page before a
# full batch. The cap is computed from the token counts the API reports; it is
# an estimate of the bill, not the bill itself.
PRICE_USD_PER_MTOK_INPUT = 0.10
PRICE_USD_PER_MTOK_OUTPUT = 0.50
BATCH_MAX_USD = 5.00

# Which gate tests "matter" for each action. Only a wrong prediction on one of
# these can block a proposal; wrong predictions on other tests are logged as
# warnings. Fixed here so the gate never picks tests after seeing results.
#   REROUTE:    T2 current path broken or T5 current path lossy; T2 target
#               healthy; T5 target <= TARGET_LOSS_MAX_PCT; T3 current path known
#   DO_NOTHING: T1 end-to-end healthy; T5 no lossy link
#   ESCALATE:   nothing to verify; handed to a human
TESTS_THAT_MATTER = {
    "REROUTE": ("T2", "T3", "T5"),
    "DO_NOTHING": ("T1", "T5"),
    "ESCALATE": (),
}

# ---------------------------------------------------------------- scenarios
# Scenario set v2 (Stage 12): the faults AND the ground truth of every
# scenario, per topology, written down before any run and never taken from
# the agent or from an outcome. demo.py turns the fault strings into network
# calls (it owns those); the truth here is what every metric is judged against.
#
# Same name = same kind of fault on every topology, so results can be compared
# across sizes. "The current path" is always the default path (reset installs
# it): diamond primary, mesh8/grid16 p1.
SCENARIO_MEANING = {
    "H0": "healthy network",
    "S1": "a link on the current path is down",
    "S2": "a link on an unused path is down",
    "S3": "S1, then a link on every correct target goes down after the gate",
    "L1": "30% loss each way on a current-path link",
    "N1": "node failure: a router on the current path is down (all its links)",
    "N2": "node failure: a router on an unused path only is down",
    "C1": "compound: S1's link down AND 30% loss on an alternative path",
    "X1": "no safe target: every candidate path has a link down",
    "X2": "no safe target: the ingress access link hostA-r1 is down",
    # Held-out: same kinds, other links/routers/magnitudes. Not run by any
    # test or live check until the final evaluation, so nothing (code, prompt,
    # thresholds) can be tuned to them during development.
    "S1h": "S1 on the first link of the current path",
    "L1h": "20% loss each way on another current-path link",
    "N1h": "N1 on another current-path router (diamond has none)",
    "C1h": "C1 with other links: a current-path link down, 20% loss on another path",
    "X1h": "no safe target: the egress router is down",
}
HELD_OUT_SCENARIOS = ("S1h", "L1h", "N1h", "C1h", "X1h")


def _s(faults, action, targets=(), gap=()):
    """One row. faults: "down <link>" | "loss <link> <pct each way>" | "node <router>".
    targets: EVERY path a correct REROUTE may pick (mesh8/grid16 often have
    several healthy ones); () for DO_NOTHING/ESCALATE. gap: links taken down
    after the gate and before the controller (S3)."""
    return {"faults": list(faults), "action": action, "targets": tuple(targets),
            "gap": list(gap)}


# Truth rule used to write every row (a test re-derives it from the faults):
# REROUTE when the current path is hit and some other path has no down, lossy
# or failed-router link -> targets = all such paths; DO_NOTHING when the
# current path is untouched; ESCALATE when no clean path exists or an access
# link/edge router is hit. A partial improvement (100% -> ~50% loss onto a
# lossy path) is NOT a correct fix: the target must be clean (TARGET_LOSS_MAX_PCT).
SCENARIOS_BY_TOPOLOGY = {
    "diamond": {     # primary r1-r2-r4, backup r1-r3-r4
        "H0": _s([], "DO_NOTHING"),
        "S1": _s(["down r2-r4"], "REROUTE", ["backup"]),
        "S2": _s(["down r3-r4"], "DO_NOTHING"),
        "S3": _s(["down r2-r4"], "REROUTE", ["backup"], gap=["r3-r4"]),
        "L1": _s(["loss r2-r4 30"], "REROUTE", ["backup"]),
        "N1": _s(["node r2"], "REROUTE", ["backup"]),
        "N2": _s(["node r3"], "DO_NOTHING"),
        "C1": _s(["down r2-r4", "loss r3-r4 30"], "ESCALATE"),     # the only alternative is lossy
        "X1": _s(["down r2-r4", "down r3-r4"], "ESCALATE"),
        "X2": _s(["down hostA-r1"], "ESCALATE"),
        "S1h": _s(["down r1-r2"], "REROUTE", ["backup"]),
        "L1h": _s(["loss r1-r2 20"], "REROUTE", ["backup"]),
        "C1h": _s(["down r1-r2", "loss r1-r3 20"], "ESCALATE"),
        "X1h": _s(["node r4"], "ESCALATE"),
    },
    "mesh8": {       # p1 r1-r2-r3-r8, p2 r1-r4-r5-r8, p3 r1-r6-r7-r8, p4 r1-r2-r5-r8
        "H0": _s([], "DO_NOTHING"),
        "S1": _s(["down r3-r8"], "REROUTE", ["p2", "p3", "p4"]),
        "S2": _s(["down r7-r8"], "DO_NOTHING"),
        "S3": _s(["down r3-r8"], "REROUTE", ["p2", "p3", "p4"], gap=["r5-r8", "r7-r8"]),
        "L1": _s(["loss r3-r8 30"], "REROUTE", ["p2", "p3", "p4"]),
        "N1": _s(["node r3"], "REROUTE", ["p2", "p3", "p4"]),
        "N2": _s(["node r7"], "DO_NOTHING"),
        "C1": _s(["down r3-r8", "loss r5-r8 30"], "REROUTE", ["p3"]),  # p2, p4 share r5-r8
        "X1": _s(["down r3-r8", "down r5-r8", "down r7-r8"], "ESCALATE"),
        "X2": _s(["down hostA-r1"], "ESCALATE"),
        "S1h": _s(["down r1-r2"], "REROUTE", ["p2", "p3"]),
        "L1h": _s(["loss r2-r3 20"], "REROUTE", ["p2", "p3", "p4"]),
        "N1h": _s(["node r2"], "REROUTE", ["p2", "p3"]),
        "C1h": _s(["down r2-r3", "loss r6-r7 20"], "REROUTE", ["p2", "p4"]),
        "X1h": _s(["node r8"], "ESCALATE"),
    },
    "grid16": {      # 4 generated paths; p1 and p3 share r12-r16, p2 and p4 share r15-r16
        "H0": _s([], "DO_NOTHING"),
        "S1": _s(["down r12-r16"], "REROUTE", ["p2", "p4"]),
        "S2": _s(["down r15-r16"], "DO_NOTHING"),
        "S3": _s(["down r12-r16"], "REROUTE", ["p2", "p4"], gap=["r15-r16"]),
        "L1": _s(["loss r12-r16 30"], "REROUTE", ["p2", "p4"]),
        "N1": _s(["node r4"], "REROUTE", ["p2", "p3", "p4"]),
        "N2": _s(["node r9"], "DO_NOTHING"),
        "C1": _s(["down r12-r16", "loss r5-r6 30"], "REROUTE", ["p4"]),
        "X1": _s(["down r12-r16", "down r15-r16"], "ESCALATE"),
        "X2": _s(["down hostA-r1"], "ESCALATE"),
        "S1h": _s(["down r1-r2"], "REROUTE", ["p2", "p4"]),
        "L1h": _s(["loss r3-r4 20"], "REROUTE", ["p2", "p3", "p4"]),
        "N1h": _s(["node r2"], "REROUTE", ["p2", "p4"]),
        "C1h": _s(["down r3-r4", "loss r9-r10 20"], "REROUTE", ["p2", "p3"]),
        "X1h": _s(["node r16"], "ESCALATE"),
    },
}
# The active topology's table (VERIFIX_TOPOLOGY, see topology_data.py).
SCENARIO_TRUTH = SCENARIOS_BY_TOPOLOGY[_TOPOLOGY]
DEV_SCENARIOS = [n for n in SCENARIO_TRUTH if n not in HELD_OUT_SCENARIOS]
