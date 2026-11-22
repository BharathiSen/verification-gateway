"""Fixed rules for every run, written down before any experiment.

The gate, the controller and the agent's policy text all read these values,
so no component can quietly use a different number. Change them only between
experiment series, never during one, and note the change in the run logs.
"""

# Round-trip loss thresholds, in percent.
LOSS_HEALTHY_MAX_PCT = 5.0    # at or below: healthy, so DO_NOTHING is right
LOSS_REROUTE_MIN_PCT = 10.0   # above, on the current path: REROUTE is right
# Between the two is a grey zone: the gate ESCALATEs to a human rather than
# letting random borderline loss flip the decision from run to run.
TARGET_LOSS_MAX_PCT = 2.0     # the path we reroute TO must be ~0% (<=1 of 50 probes)

ACTIONS = ("REROUTE", "DO_NOTHING", "ESCALATE")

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
