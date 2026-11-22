# Related work: first pass (2026-11-22)

Sources: Consensus (Semantic Scholar/OpenAlex) semantic search, plus web search for
arXiv and IETF Datatracker. **Everything below comes from abstracts or search snippets
only.** Read each paper in full before citing it. IEEE Xplore has not been searched yet.

## Closest prior work (must cite and contrast)

| Work | What it does | Overlap with VeriFix | Difference we can claim |
|---|---|---|---|
| Feasibility-Shielded Agentic AI for 6G Self-Healing Core (Chen et al., EuCNC/6G Summit 2026) | LLM agent fixes link failures; schema check and short-horizon simulation before execution | Gate before remediation, link-failure scenario | Validates by **simulation lookahead**; we use **live OAM probes** on the emulated data plane and re-check state at execution time |
| VeriOps-Agent (Zheng et al., ICIPAI 2026) | Evidence Gate separates hypothesis from execution; composite score threshold; escalate otherwise | Proposer/gate split, ESCALATE path | Kubernetes, score threshold; we use falsifiable test predictions and live network tests |
| WirelessOpsAgent / WirelessOptBench (Lu et al., arXiv 2026) | Action correct at proposal can be unsafe at execution if telemetry is stale; reports Unsafe APPLY Rate | **Same problem as S3** | Benchmark with injected telemetry faults; we use a live emulated network with a real state change in the gap |
| GuardedAct (IoTCCT 2026) | Sandbox / digital-twin blast-radius check plus rollback-confidence gate; ablation | Gate, ablation methodology | Microservices; sandbox, not live OAM |
| EvidenceNet (Zhang et al., arXiv 2026) | Admission gate checks evidence is from the right scope and **current** (not stale) after change | Staleness, evidence currency | Post-change completion; ours is pre-execution |
| LLM agent for NW diagnosis and recovery on a digital twin (Ikeuchi et al., ICCCN 2026) | Stage-constrained LLM agent recovers interface/link failures on Cisco Modeling Labs | Link-failure recovery by LLM | No independent gate; constraints are inside the agent |
| Fault-Tolerant Control with LLM agents (Vyas et al., J. Process Control 2026) | Deterministic validation against interlocks before actuation | Pattern (propose, then deterministic validation) | Process control domain |

## Surveys and position papers
- Bilal et al., *LLMs for agentic NetOps and AIOps: architectures, evaluation, and safety*,
  Computer Science Review 2026. Finds a "capability-assurance gap" and proposes an
  assurance contract with **independent gates** per autonomy level. VeriFix can be framed
  as a small instantiation of that contract.
- Safety Signals to Verify NetOps Agents with Action-Level Granularity (NeurIPS 2026,
  arXiv 2609.14422): per-action harm ground truth on NetArena.
- Can You Check That? Checkability boundary (arXiv 2609.31540).
- Let AI Agents Translate Networks, Not Reason About Them (TypoNet, arXiv 2026).
- Look Before You Leap: pre-action verification for LLM agents (arXiv 2026).
- Generic agent TOCTOU: TOCTOU-Bench, DYN-WEB, Commit-Time Authorization, "Stale Does
  Not Mean Unsafe" (see ../../verifix/paper/implementation-report.md §7).

## Benchmarks and testbeds (for evaluation framing, not direct competitors)
OperAID (NetSoft 2026, Kubernetes 5G remediation, 900 runs), NetArena (ICLR 2026),
NIKA (network troubleshooting incidents), NetConfArena, NetAgentBench, Cornetto
(config repair with formal verification), Mininet-AI (NetSoft 2026), NetInjectBench
(execution-time authorization against prompt injection), NetInspector (verify-then-act
for IBN policy generation).

## IETF Internet-Drafts (cite as "work in progress")
- draft-cui-nmrg-llm-nm-02 (LLM4Net): human-in-the-loop, confidence-based escalation, provenance.
- draft-smith-opsawg-ai-network-governance-01: governance areas incl. bounded autonomy,
  minimum necessary action, reversibility, transparency.
- draft-wnd-opsawg-icon-ps-00 (ICON): observability, intervention and control of network agents.
- draft-jadoon-nmrg-agentic-ai-autonomous-networks: architecture plus safety/determinism section.
- draft-wmz-nmrg-agent-ndt-arch-06: agents plus network digital twin.
- draft-cxxx-nmrg-ai4ibn-00: agentic AI for intent-based networking (RFC 9315).
- draft-zm-rtgwg-mcp-troubleshooting-01: MCP-based troubleshooting and closed-loop remediation.

## Where VeriFix can honestly sit
None of the individual ideas is new: a gate before execution, escalation, and
re-checking for staleness all exist. In this first pass we did **not** find a paper
that combines the following on a live emulated network with an ablation that
attributes the effect to each part:
1. the agent commits to **falsifiable OAM predictions** (expected test results), which the
   gate checks by running the tests itself rather than trusting the agent's telemetry;
2. an execution-time **snapshot re-check** in a separate controller;
3. ablation modes `ungated` / `gate-only` / `full` with a defined agent error model.

Suggested framing: *an open, reproducible Mininet prototype that operationalizes the
"independent gate" and "re-check before acting" principles from Bilal et al. and the
NMRG/OPSAWG drafts, and measures what each component contributes.*
Report metrics that match prior work, so readers can compare: **Unsafe APPLY rate**
(WirelessOpsAgent), **wrong-fix rate** (VeriOps-Agent), recovery rate, and added latency.

## Possible weaknesses of prior work, and how VeriFix answers each
These come from **abstracts only**. Each one is a *possible* weakness to confirm
when reading the full paper, never something to assert in print before then.

| Prior work | Possible weakness | VeriFix design answer | What we must measure |
|---|---|---|---|
| Feasibility-Shield 6G | Checks fixes in a **simulator** (gap between model and reality); n=5 runs; no check between validation and actuation | Gate probes the **live** emulated data plane; controller re-checks right before acting | S1/S3 counts over N runs |
| VeriOps-Agent | **Calibrated score threshold** (dataset-specific); evidence may be agent-produced (circular) | Gate collects its **own** evidence; pass/fail checks against falsifiable predictions; no tuned threshold | Wrong-fix rate, ungated vs full |
| WirelessOpsAgent | Telemetry faults are **synthetic** benchmark episodes; grounding happens **inside the agent** | Real state change in a live network during the gap; checker is a **separate module** the agent cannot import | Unsafe APPLY rate, gate-only vs full (S3) |
| GuardedAct | Digital-twin fidelity; about 8 s extra recovery time; microservices | No twin: direct OAM tests; report our added latency | Gate and controller latency |
| EvidenceNet | Checks **after** the change; a wrong action has already run | Checks **before** execution | Prevented vs detected |
| Ikeuchi et al. (ICCCN) | Safety constraints live **in the agent's own workflow** (self-policing) | Separation of powers: propose / verify / execute in three modules | Agent error model p sweep |
| Benchmarks (OperAID, NetArena, NIKA, Cornetto) | Measure agent **capability**, not whether a gate stops bad actions | We measure the gate, not the agent | Per-model LLM error rate as context |
| Bilal survey | Itself reports little end-to-end evidence for independent gates in closed loop | We supply a small, open, reproducible data point | Everything above, with released logs |
| IETF drafts (LLM4Net, governance, ICON) | Principles only; no reference implementation or measurements | Map each module to a draft principle | Qualitative mapping table |

Gaps common to many of these, which we can deliberately cover:
1. No ablation that attributes safety to each component (we have `ungated`/`gate-only`/`full`).
2. Rarely report the **cost** of safety: false blocks of correct fixes and added latency.
3. Single LLM or proprietary setup; code often "to be released" (we release code and run logs, with per-model results).

Our own limitations, to state upfront: a 6-node topology, few fault types, emulation
rather than real hardware, a scripted state change in the gap, and a small N.
