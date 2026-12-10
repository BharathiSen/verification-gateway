"""Stage 7: run scenarios end to end on the live Mininet network.

    python3 demo.py --scenario S1 --agent llm
    python3 demo.py --scenario all --agent stub --mode gate-only
    python3 demo.py --scenario S2 --agent faulty --p 1 --seed 0
    python3 demo.py --scenario L1 --inject-during-gap
    python3 demo.py --scenario all --agent stub --gate t1      # baseline gate (Stage 13)

Per scenario: reset -> inject fault -> telemetry snapshot -> agent proposes ->
gate tests + decision -> (optional fault in the gap) -> controller -> verdict.
Every step prints one [TAG] block with its timing, and the whole run (snapshot,
the agent record with its raw answer and model, every gate measurement, the
controller result) is written to runs/<time>_<scenario>_<agent>_<mode>.json.

The demo only injects and resets faults (network/ is the fault injector, as in
the check scripts). It never changes routes itself: that is the controller's job.
Faults and ground truth come from config.SCENARIO_TRUTH (scenario set v2, one
table per topology, fixed before any run); the truth is never taken from the
agent. `--scenario all` is the development set; the held-out scenarios run
only when named, or with `--scenario held-out` (final evaluation only).
The topology is the one VERIFIX_TOPOLOGY selects (default diamond).
"""
import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from agent.llm import load_env
from agent.proposer import propose
from agent.stub import FaultyAgent
from config import DEV_SCENARIOS, HELD_OUT_SCENARIOS, SCENARIO_TRUTH
from controller.executor import MODES, act
from gate.decide import DECIDERS
from gate.oam import GATES, run_gate
from network.topology import link_down, link_loss, node_down, reset_all, router_links
from telemetry.state import collect_state, take_snapshot
from topology_data import NAME as TOPOLOGY, route_labels

RUNS_DIR = Path(__file__).resolve().parent / "runs"
SCENARIOS = SCENARIO_TRUTH
# --inject-during-gap takes S3's gap links down: on every topology they break
# every correct S1 target, so S1 + the flag = S3 (diamond: r3-r4, as before).
GAP_LINKS = SCENARIOS["S3"]["gap"]


def parse_fault(fault):
    """"down r2-r4" -> (link_down, args, text). Unknown kinds raise, so a typo
    in the table stops the run instead of silently injecting nothing."""
    kind, what, *rest = fault.split()
    if kind == "down":
        return link_down, (what,), f"{what} down"
    if kind == "loss":
        return link_loss, (what, int(rest[0])), f"{what} {rest[0]}% loss each way"
    if kind == "node":
        return node_down, (what,), f"router {what} down ({', '.join(router_links(what))})"
    raise ValueError(f"unknown fault {fault!r}")


def describe(faults):
    return "; ".join(parse_fault(f)[2] for f in faults) or "none (healthy network)"


def inject(net, faults):
    """The only place the table's fault strings become network calls."""
    for f in faults:
        fn, args, _ = parse_fault(f)
        fn(net, *args)


def is_correct(truth, action, target, valid=True):
    """The agent's proposal against a truth row. REROUTE must name one of the
    correct targets; DO_NOTHING/ESCALATE carry no target. An invalid answer is
    never correct, even where ESCALATE (what it turns into) is the truth."""
    if not valid or action != truth["action"]:
        return False
    # Tuple membership compares with ==, so an odd unvalidated target cannot crash it.
    return target in truth["targets"] if action == "REROUTE" else target is None


def raw_action_correct(truth, record):
    """Was the DECISION right, whatever the format? (Stage 15, a CSV column.)

    A valid answer is judged like agent_correct (for the faulty agent that is
    the injected action, which is its decision). An invalid one is judged by the
    action and target_path in the raw reply, so decision quality and format
    compliance can be reported separately. No JSON object = no decision = False.
    """
    if record["valid"]:
        p = record["proposal"]
    else:
        try:
            p = json.loads(record["raw"])
        except (json.JSONDecodeError, TypeError):
            return False
    return isinstance(p, dict) and is_correct(truth, p.get("action"), p.get("target_path"))


def fmt(action, target):
    return f"{action} {target}" if target else str(action)


def fmt_truth(truth):
    return fmt(truth["action"], "|".join(truth["targets"]))


def make_agent(kind, p=0.3, seed=0, env=None, fallback=True, effort=None):
    """Return (agent: state -> record, label for logs and file names).
    fallback=False (batch runs): Claude giving no answer raises LLMError
    instead of letting the stub answer. effort=None: config.CLAUDE_EFFORT."""
    stub = lambda state: propose(state, use_llm=False)  # noqa: E731
    if kind == "stub":
        return stub, "stub"
    if kind == "faulty":
        # Wraps the stub, not Claude (user decision): same seed = same run, no
        # API cost, so the gate's effect on injected errors is isolated.
        return FaultyAgent(stub, p, seed), "faulty"
    env = load_env() if env is None else env
    # propose() picks the model id (ANTHROPIC_MODEL or the default); the record
    # keeps the id asked for and the id the API reported.
    return (lambda state: propose(state, env=env, fallback=fallback, effort=effort)), "llm-claude"


def verdict(correct, record, gate, ctl, gap):
    """One line saying what happened; `correct` = is_correct() against the truth."""
    p = record["proposal"]
    res, who = ctl["result"], f"gate {gate['decision']}" if gate else "controller"
    if res == "RECOVERED":
        text = "fixed: fault removed, post-check passed"
    elif res == "NOT_RECOVERED":
        rb = ctl["rollback"]
        text = "HARMFUL: action executed and failed the post-check; " + \
            ("rolled back" if rb and rb["ok"] else "ROLLBACK FAILED")
    elif res == "REFUSED":
        text = "unsafe fix refused: state changed after the gate" if gap else \
            "fix refused by the re-check"
    elif res == "NO_ACTION":
        text = "correctly left alone" if correct else "fault left unfixed (DO_NOTHING executed)"
    elif p["action"] == "ESCALATE":
        text = "agent escalated to a human" + ("" if record["valid"] else " (invalid answer)") \
            + (" (correct: no safe fix exists)" if correct else "")
    elif correct:
        text = f"correct fix NOT applied: {who} (cost of safety)"
    else:
        text = f"wrong action stopped: {who}"
    return {"agent_correct": correct, "outcome": text}


def show_agent(rec):
    p = rec["proposal"]
    print(f"[AGENT] answered by {rec['answered_by']} (requested {rec['model_requested']}, "
          f"model {rec['model']}), {rec['agent_ms']} ms")
    if rec["input_tokens"] is not None:
        print(f"        tokens in {rec['input_tokens']} / out {rec['output_tokens']} (incl. thinking), "
              f"stop {rec['stop_reason']}, effort {rec['effort']}")
    for a in rec["attempts"]:
        if not a["ok"]:
            # API errors are multi-line JSON; one line keeps the console readable
            # (the full text is in the run log).
            print(f"        FALLBACK: {a['model_requested']} gave no answer "
                  f"({' '.join(a['error'].split())[:150]}) -> stub answered")
    print(f"        {fmt(p['action'], p['target_path'])}  cause: {p['suspected_cause']}")
    if not rec["valid"]:
        print(f"        INVALID answer -> ESCALATE: {rec['errors']}")
    if rec["injected_error"]:
        o = rec["original_proposal"]
        print(f"        INJECTED ERROR: {fmt(o['action'], o['target_path'])} -> "
              f"{fmt(p['action'], p['target_path'])}")


def show_controller(ctl):
    if ctl["recheck"]:
        rc = ctl["recheck"]
        print(f"        re-check links={rc['links']} {rc['digest_then']} -> {rc['digest_now']} "
              f"ok={rc['ok']} {rc['changes']} ({rc['ms']} ms)")
    if ctl["executed"]:
        print(f"        execute set_path {ctl['target_path']}: output={ctl['exec_output']!r} "
              f"({ctl['exec_ms']} ms)")
    if ctl["postcheck"]:
        pc = ctl["postcheck"]
        print(f"        post-check routes={pc['routes']} loss {pc['loss_before_pct']}% -> "
              f"{pc['loss_after_pct']}% ok={pc['ok']} ({pc['ms']} ms)")
    if ctl["rollback"]:
        rb = ctl["rollback"]
        print(f"        rollback to={rb['to']} routes={rb['routes']} loss={rb['loss_pct']}% "
              f"ok={rb['ok']} ({rb['ms']} ms)")
    print(f"[CONTROLLER] {ctl['result']} ({ctl['controller_ms']} ms): {ctl['reason']}")


def check_gate(gate, mode):
    """A baseline gate in ungated mode would be an ungated run with a wrong
    label (no gate runs there), so the combination is refused."""
    if gate not in GATES:
        raise ValueError(f"unknown gate {gate!r}; choose from {GATES}")
    if gate != "full" and mode == "ungated":
        raise ValueError(f"gate {gate!r} needs mode gate-only or full (ungated runs no gate)")


def run_scenario(net, name, agent, label, mode, gap=False, runs_dir=RUNS_DIR, meta=None,
                 gate_variant="full"):
    check_gate(gate_variant, mode)
    truth = SCENARIOS[name]
    fault = describe(truth["faults"])
    gap_links = truth["gap"] or (GAP_LINKS if gap else [])
    started = datetime.now(timezone.utc)
    t0 = time.monotonic()
    reset_all(net)
    inject(net, truth["faults"])
    print(f"\n=== {name} on {TOPOLOGY}  agent={label} mode={mode} "
          f"gate={'none' if mode == 'ungated' else gate_variant}")
    print(f"[FAULT] {fault}"
          + (f"; {', '.join(gap_links)} down after the gate" if gap_links else "")
          + f"  (correct: {fmt_truth(truth)})")

    state = collect_state(net)
    snap = take_snapshot(state)
    down = [l for l, v in state["links"].items() if not v["up"]]
    # Every decision router, on and off the path in use (telemetry splits them for the agent).
    routes = " ".join(f"{r}={v}" for r, v in route_labels(state).items())
    print(f"[TELEMETRY] down={down} e2e loss={state['end_to_end']['loss_pct']}% "
          f"{routes} in_use={state['path_in_use']} digest={snap['digest']} "
          f"({state['collect_ms']} ms)")

    record = agent(state)
    show_agent(record)

    results, gate, gate_ms = None, None, 0
    if mode == "ungated":
        print("[GATE] skipped (ungated)")
    else:
        g0 = time.monotonic()
        results = run_gate(net, gate_variant)
        gate = DECIDERS[gate_variant](record, results)
        gate_ms = round((time.monotonic() - g0) * 1000)
        for t in results:
            print(f"        {t['id']} {'pass' if t['passed'] else 'FAIL':<4} {t['detail']}")
        for m in gate["mismatches"]:
            print(f"        mismatch {m['test']}: predicted {m['predicted']}, measured "
                  f"{m['measured']} -> {'BLOCKING' if m['blocking'] else 'warning'} {m['note']}")
        print(f"[GATE] {gate['decision']} ({gate_ms} ms): {gate['reason']}")

    for link in gap_links:
        link_down(net, link)
    if gap_links:
        print(f"[GAP] {', '.join(gap_links)} taken down after the gate, before the controller")

    ctl = act(net, record, gate, snap, mode)
    show_controller(ctl)

    p = record["proposal"]
    correct = is_correct(truth, p["action"], p["target_path"], record["valid"])
    v = verdict(correct, record, gate, ctl, bool(gap_links))
    total_ms = round((time.monotonic() - t0) * 1000)
    # Name who answered: after a fallback, a correct answer is the stub's, not the LLM's.
    who = "stub FALLBACK" if record["fallback_used"] else record["model"]
    print(f"[RESULT] agent ({who}) {'correct' if v['agent_correct'] else 'WRONG'}; "
          f"{v['outcome']}; "
          f"agent {record['agent_ms']} ms, gate {gate_ms} ms, controller "
          f"{ctl['controller_ms']} ms, total {total_ms} ms")

    log = {"topology": TOPOLOGY, "scenario": name, "fault": fault, "faults": truth["faults"],
           "gap_fault": gap_links or None,
           "truth": {"action": truth["action"], "targets": list(truth["targets"])},
           "mode": mode, "agent": label,
           **(meta or {}), "started_at": started.isoformat(timespec="milliseconds"),
           "snapshot": snap, "record": record,
           # variant: which gate decided ("none" in ungated mode, where none ran).
           "gate": {"variant": "none" if mode == "ungated" else gate_variant,
                    "results": results, "decision": gate, "ms": gate_ms},
           "controller": ctl, "verdict": v,
           "timings_ms": {"telemetry": state["collect_ms"], "agent": record["agent_ms"],
                          "gate": gate_ms, "controller": ctl["controller_ms"],
                          "total": total_ms}}
    runs_dir.mkdir(exist_ok=True)
    # Baselines get a suffix; full-gate names stay as before Stage 13.
    suffix = "" if gate_variant == "full" else f"_gate-{gate_variant}"
    path = runs_dir / f"{started:%Y%m%dT%H%M%SZ}_{TOPOLOGY}_{name}_{label}_{mode}{suffix}.json"
    path.write_text(json.dumps(log, indent=1), encoding="utf-8")
    print(f"[LOG] {path.name}")
    return log


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--scenario", default="all", choices=[*SCENARIOS, "all", "held-out"],
                    help="all = development set; held-out = final evaluation only")
    ap.add_argument("--agent", default="llm", choices=["llm", "stub", "faulty"])
    ap.add_argument("--p", type=float, default=0.3, help="faulty agent error probability")
    ap.add_argument("--seed", type=int, default=0, help="faulty agent random seed")
    ap.add_argument("--mode", default="full", choices=MODES)
    ap.add_argument("--gate", default="full", choices=GATES,
                    help="full = T1-T5 (VeriFix); baselines: t1 = end-to-end ping only, "
                         "udp = T1-T5 with UDP echo probes instead of ping")
    ap.add_argument("--inject-during-gap", action="store_true",
                    help=f"also take {', '.join(GAP_LINKS)} down between the gate and the controller")
    args = ap.parse_args(argv)
    try:
        check_gate(args.gate, args.mode)
    except ValueError as e:
        ap.error(str(e))

    agent, label = make_agent(args.agent, args.p, args.seed)
    meta = {"p": args.p if args.agent == "faulty" else None,
            "seed": args.seed if args.agent == "faulty" else None}
    names = {"all": DEV_SCENARIOS,
             "held-out": [n for n in SCENARIOS if n in HELD_OUT_SCENARIOS]}.get(
        args.scenario, [args.scenario])

    from mininet.log import setLogLevel
    from network.topology import build
    setLogLevel("warning")
    net = build()
    logs = []
    try:
        for name in names:
            logs.append(run_scenario(net, name, agent, label, args.mode,
                                     args.inject_during_gap, meta=meta,
                                     gate_variant=args.gate))
        reset_all(net)
    finally:
        net.stop()

    print(f"\n=== summary (gate {args.gate})")
    for log in logs:
        p, g = log["record"]["proposal"], log["gate"]["decision"]
        print(f"{log['scenario']}: {fmt(p['action'], p['target_path'])} by "
              f"{log['record']['model']}{' (FALLBACK)' if log['record']['fallback_used'] else ''}"
              f" -> gate {g['decision'] if g else 'skipped'} -> "
              f"{log['controller']['result']}; {log['verdict']['outcome']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
