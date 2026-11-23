# Related work (third pass, 2026-11-22: IEEE Xplore added)

## Sources and method
1. **Consensus** (Semantic Scholar / OpenAlex): three searches from 2022 on, about 250 results.
   Topics: LLMs for network management; LLM remediation behind a verification gate;
   TOCTOU and stale state in agent actions.
2. **IEEE Xplore**: 15 queries from 2024–2026, about 280 results.
   Topics: self-healing, guardrails, troubleshooting, configuration verification,
   intent-based networking, digital twins, AIOps remediation, TOCTOU, surveys.
   For every IEEE paper listed here, the venue, year and DOI were read on IEEE Xplore itself.
3. **First pass**: web search, arXiv and IETF Datatracker (Part C).

**What the IEEE pass changed:**
- **Core:** VISTA (IEEE TNSM 2026) replaces Safety Signals (arXiv), which moves to the
  supporting list.
- **Supporting:** Artanis (INFOCOM 2026), KPI Assurance (NOMS 2025) and Guardrailing 6G
  AI-RAN (CCNC 2026) replace MicroRemed (arXiv), Mani et al. (HotNets 2023) and PASE (arXiv).
  Safety Signals replaces Look Before You Leap (arXiv, single author).
- **Final IEEE years:** ARM is IEEE IoT-J 2026 (vol. 13, no. 9), not 2025. Lira et al.,
  Huang et al. and Zhou et al. are 2025. Boateng et al. is COMST 2026.

**How far to trust this.** Everything below comes from **abstracts only**. In the tables,
✔ / ✘ and every number are what the abstract states. "—" means the abstract does not say,
which is **not** "the paper does not do it". Read each paper in full before citing it or
claiming a weakness.

**Recency and venues:**

| Group | 2023 | 2024 | 2025 | 2026 | IEEE-published | arXiv preprints |
|---|---|---|---|---|---|---|
| Core 10 | 0 | 0 | 0 | 10 | 9 | 1 (C3) |
| Supporting 30 | 2 | 3 | 10 | 15 | 12 | 10 |

The remaining 8 supporting papers are in ACM or Elsevier/Wiley venues.

---

## Part A: the 10 core papers (closest to VeriFix)

### A1. Who they are

| # | Paper | Venue, year | Domain / testbed | DOI or link |
|---|---|---|---|---|
| C1 | Chen et al., *A Feasibility-Shielded Agentic AI Framework for 6G Self-Healing Core Networks* | IEEE EuCNC/6G Summit 2026 | 3GPP 6G core simulator, link failures | [10.1109/EuCNC/6GSummit68295.2026.11577510](https://doi.org/10.1109/EuCNC/6GSummit68295.2026.11577510) |
| C2 | Zheng et al., *Evidence-Verified LLM Agents for Safe Backend Incident Remediation* (VeriOps-Agent) | IEEE ICIPAI 2026 | Kubernetes microservices, 6 fault categories | [10.1109/ICIPAI70034.2026.11605740](https://doi.org/10.1109/ICIPAI70034.2026.11605740) |
| C3 | Lu et al., *WirelessOpsAgent: A Benchmark and Agent Design for Action Assurance in Wireless Networks* | arXiv 2026 (not on IEEE Xplore) | Wireless ops benchmark, injected telemetry faults | [link](https://consensus.app/papers/details/w:7b67f224-7747-4b6d-9893-5eb3b0b6dc15/) |
| C4 | 蔡宛蓉 et al., *Can AI Remediate Backend Failures Safely? GuardedAct with Blast-Radius-Aware Sandboxing* | IEEE IoTCCT 2026 | DeathStarBench microservices, 5 faults | [10.1109/IoTCCT71357.2026.11780819](https://doi.org/10.1109/IoTCCT71357.2026.11780819) |
| C5 | Chen et al., *Can We Trust the Metrics? Safe Remediation under Adversarial and Noisy Observability* (SafeRemed) | IEEE ICIPAI 2026 | AIOpsLab + DeathStarBench | [10.1109/ICIPAI70034.2026.11605678](https://doi.org/10.1109/ICIPAI70034.2026.11605678) |
| C6 | Ikeuchi et al., *An LLM-Based Autonomous Agent for Network Diagnosis and Recovery on a Digital Twin* | IEEE ICCCN 2026 | Cisco Modeling Labs twin, interface/link failures | [10.1109/ICCCN69946.2026.11662660](https://doi.org/10.1109/ICCCN69946.2026.11662660) |
| C7 | Góes de Castro et al., *OperAID: Benchmarking LLM Agents for Autonomous Kubernetes Fault Remediation* | IEEE NetSoft 2026 | Live Open5GS on Kubernetes, 900 runs | [10.1109/NetSoft70012.2026.11603505](https://doi.org/10.1109/NetSoft70012.2026.11603505) |
| C8 | Shraga et al., *Approved Too Late: Verdict Staleness in LLM-Guarded Self-Adaptive Systems* | IEEE ACSOS 2026 | 5 self-adaptive-system simulators | [10.1109/ACSOS69738.2026.00047](https://doi.org/10.1109/ACSOS69738.2026.00047) |
| C9 | Dai et al., *VISTA: Verified Belief-Centric LLM Agents for Safe Network Management* | **IEEE TNSM 2026** (journal) | NetArena: capacity planning, routing, Kubernetes NetworkPolicy | [10.1109/TNSM.2026.3745152](https://doi.org/10.1109/TNSM.2026.3745152) |
| C10 | Avgerinos et al., *ARM: Autonomous Remediation and Management With LLM Agents for Intent-Driven Control* | **IEEE Internet of Things Journal 2026**, vol. 13, no. 9 | Cloud-edge / IoT cluster, MCP tools | [10.1109/JIOT.2025.3648858](https://doi.org/10.1109/JIOT.2025.3648858) |

**Why C3 stays although it is a preprint.** It is the only paper whose abstract names our
S3 problem directly: an action that is correct at proposal time but unsafe at execution
time. It also defines the Unsafe APPLY Rate metric we want to report. Check for a
peer-reviewed version before submission.

### A2. Feature comparison

Feature definitions:
- **Gate separate from agent**: a component other than the LLM decides whether the action runs.
- **Checks agent's predictions**: the agent states testable expectations that the checker
  compares with its own measurements.
- **Use-time re-check**: state is checked again between approval and execution (TOCTOU).
- **Post-check / rollback**: the effect is verified after execution, and undone if it fails.
- **Per-component ablation**: the safety parts are switched off one at a time.
- **Cost of safety**: correct actions wrongly blocked, refusals, or added latency are reported.

Legend: ✔ = stated in the abstract · ✘ = the abstract says it works otherwise · — = not
stated in the abstract.

| Feature | C1 6G Shield | C2 VeriOps | C3 WirelessOps | C4 GuardedAct | C5 SafeRemed | C6 Ikeuchi | C7 OperAID | C8 Approved Too Late | C9 VISTA | C10 ARM | **VeriFix** |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Network domain (not microservices) | ✔ | ✘ | ✔ | ✘ | ✘ | ✔ | ✔ (5G core) | ✘ | ✔ | partly (IoT) | ✔ |
| Live or emulated data plane | ✘ simulator | ✔ k8s | ✘ benchmark episodes | ✔ app | ✔ app | ✔ twin | ✔ live | ✘ simulators | ✔ emulated benchmark | ✔ cluster | ✔ Mininet |
| Gate separate from agent | ✔ shield | ✔ evidence gate | ✘ inside agent | ✔ sandbox gate | ✔ policy layer | ✘ in workflow | ✘ (benchmark) | ✔ shield | ✔ counterfactual verifier | — | ✔ gate + controller |
| Checker runs its own tests on the network | ✘ simulation | — | — | ✘ twin | partly (telemetry trust) | — | ✔ evaluation only | ✘ | ✘ belief-graph proof | — | ✔ live OAM T1–T5 |
| Checks agent's predictions | — | — (scores evidence) | — | — | — | — | — | — | — | — | ✔ |
| Use-time re-check | — | — | ✔ | — | — | — | — | ✔ (focus) | — (commit-time certificate) | — | ✔ |
| Post-check / rollback | — | rollback scored | — | ✔ rollback gate | — | — | ✔ (verification) | — | — | ✔ validation | ✔ both |
| Escalate / withhold | — | ✔ | — | ✔ | ✔ tiered | — | — | — | ✔ withhold | — | ✔ |
| Per-component ablation | — | — | — | ✔ | — | — | — | — | ✔ | — | ✔ (built, batch pending) |
| Cost of safety reported | — | ✔ MTTR | — | ✔ +8 s | ✔ latency | — | — | — | ✔ 13× latency, refusals | — | ✔ (single runs so far) |
| More than one LLM | ✔ 9 | — | ✔ 3 | — | — | ✔ | ✔ 5 | ✔ 4 judges | ✘ one 7B backbone | — | ✔ 4 configured, 2 answered live |
| Code or artifact released | — | — | ✔ | — | — | — | ✔ | ✔ | ✔ GitHub | — | ✔ planned |

### A3. Evidence each paper reports (numbers quoted from the abstracts)

| # | Headline result | Possible weakness to confirm in the full paper | How VeriFix differs |
|---|---|---|---|
| C1 | PDR +38.83 pts during link failures vs no intervention (n=5); MTTR 50 ms in simulation time; 100% action success in the physical environment; 9 LLM backends | Validation by **simulation lookahead**, which inherits any gap between model and reality; n=5; no stated check between validation and actuation | Gate probes the **live** emulated data plane; separate controller re-checks right before acting |
| C2 | Wrong-fix rate −50–55% vs direct and unverified agents; "moderate MTTR overhead" | **Calibrated score threshold** (may be dataset-specific); evidence may come from the agent itself | Gate collects its **own** evidence; pass/fail against falsifiable predictions; thresholds fixed in config before any run |
| C3 | Unsafe APPLY Rate 82.2% → 10.3% (Claude Sonnet 4.6); up to 0.983 exact action accuracy; 3 × 600 episodes | Telemetry faults are **synthetic** episodes; grounding happens **inside the agent** | Real state change in a live network during the gap (S3); checker is a separate module the agent cannot import |
| C4 | Recovery 87.4%; collateral damage 25.6% → 5.2%; about +8 s MTTR; ablation shows each part contributes | Depends on digital-twin fidelity; microservices only | No twin: direct OAM tests on the data plane; our latency is reported the same way |
| C5 | Unsafe action rate up to −79.4%; defense success 0.72–0.88; moderate latency overhead in benign runs | Microservices; addresses corrupted telemetry, not state changing after approval | Gate never trusts the agent's telemetry, and re-measures instead (complementary threat) |
| C6 | Frontier models fully recover every interface/link failure setting; baseline diffs and RAG help weaker models | Safety constraints live **inside the agent's own workflow** (self-policing); no independent gate | Propose / verify / execute separated into three modules, with AST-checked boundaries |
| C7 | 900 experiments, 5 open LLMs; tool access raises success 10.9% → 61.1% | Measures **capability**, not whether a gate stops bad actions | We measure the safety layers (ungated vs gate-only vs full) |
| C8 | Verdict-change 5.3–48.4%; FBS cuts approval expiry 3.4–24.7% → 0–1.8%; nonzero use-time invalidity for all 4 LLM judges | Simulated self-adaptive systems, not networks; freshness is **estimated**, not re-measured | Exact re-read of the relevant links/routes at use time (≈60–80 ms) on a live network |
| C9 | Strong baselines leave **41% of executed actions unsafe** on NetArena capacity planning. VISTA: safety 1.000 at commit 0.869 (Withhold), or 0.869 at correctness 0.992 (Flag). **Ablation: "the gate itself does not move the safety rate"**; the gain comes from feeding belief/hypothesis structure back into generation. ≈13× latency (3.52 s). ≈70% refusal on routing/Kubernetes ("diagnostic, not deployable") | One 7B backbone (Qwen2.5-Coder-7B); benchmark rather than live network; no use-time re-check stated | Gate tests the **live** network; agent-independent; several LLMs; use-time re-check; our own ablation must show whether **our** gate changes unsafe execution (theirs did not) |
| C10 | SLA violation identification 52.9%; 70.7% mitigated; validation after interventions | No independent pre-execution gate stated; single setup | Pre-execution gate plus post-check, with a defined error model to measure what the gate stops |

### A4. The claim this supports
Each part of VeriFix exists somewhere in C1–C10:
- a gate (C1, C2, C4, C5, C9)
- use-time re-checking (C3, C8)
- post-checks and rollback (C4, C10)
- a per-component ablation (C4, C9)

From the abstracts, **none of them combines** all of the following:
1. an agent that commits to **falsifiable test predictions**, checked by an independent gate
   that **runs those tests itself** on the live data plane;
2. a separate **execution-time re-check** against the failure-time snapshot;
3. a post-check with rollback;
4. an `ungated` / `gate-only` / `full` ablation driven by a defined agent error model.

The defensible novelty is this **combination, measured on a reproducible network testbed
with released logs**, not any single mechanism.

**VISTA (C9) is the paper reviewers will compare us with most directly**: same field, an
IEEE journal, a gate, an ablation and released code. Its ablation found that **its gate
alone did not raise safety**. Our batch must answer the same question for VeriFix, and we
must report it honestly either way. One difference that may explain it: our errors include
injected wrong *actions* (faulty agent), which a gate can stop. VISTA measures the LLM's
own unsafe writes. Confirm this against the full paper before claiming it.

---

## Part B: 30 supporting papers (2023–2026)

### B1. Surveys and position papers (6)
| # | Paper | Venue, year | Use in our paper | DOI or link |
|---|---|---|---|---|
| S1 | Bilal et al., *Large language models for agentic NetOps and AIOps: Architectures, evaluation, and safety* | Computer Science Review 2026 | Motivation: "capability-assurance gap", independent gates per autonomy level | [link](https://consensus.app/papers/details/w:e5f926b5-f7ee-4413-93d5-8511061a3e36/) |
| S2 | Boateng et al., *A Survey on LLMs for Communication, Network, and Service Management* | IEEE COMST 2026 | Background on LLMs for network management | [10.1109/COMST.2025.3564333](https://doi.org/10.1109/COMST.2025.3564333) |
| S3 | Hong et al., *A Comprehensive Survey on LLM-Based Network Management and Operations* | Int. J. Network Management 2025 | Background | [link](https://consensus.app/papers/details/w:df7fd463-d70d-4969-9001-c98dee6f6b7c/) |
| S4 | Zhou et al., *LLM for Telecommunications: A Comprehensive Survey on Principles, Key Techniques, and Opportunities* | IEEE COMST 2025 | Background (telecom) | [10.1109/COMST.2024.3465447](https://doi.org/10.1109/COMST.2024.3465447) |
| S5 | Huang et al., *LLMs for Networking: Applications, Enabling Techniques, and Challenges* | IEEE Network 2025 | Background (ChatNet, tool use) | [10.1109/MNET.2024.3435752](https://doi.org/10.1109/MNET.2024.3435752) |
| S6 | Hamadanian et al., *A Holistic View of AI-driven Network Incident Management* | ACM HotNets 2023 | Incident management requirements from cloud operators | [link](https://consensus.app/papers/details/w:89739681-d7e2-44f6-816e-4c6c5cbed10e/) |

### B2. LLMs in network operations and configuration (12)
| # | Paper | Venue, year | Use in our paper | DOI or link |
|---|---|---|---|---|
| S7 | Wang et al., *NetConfEval: Can LLMs Facilitate Network Configuration?* | PACMNET (CoNEXT) 2024 | LLMs make config errors, so outputs need checking | [link](https://consensus.app/papers/details/w:eb1ab8d8-e99e-4b5b-8717-9f1467cf95d7/) |
| S8 | Mondal et al., *What do LLMs need to Synthesize Correct Router Configurations?* | ACM HotNets 2023 | "Verified prompt programming": LLM + verifier loop | [link](https://consensus.app/papers/details/w:ba10c82a-a307-4560-98cc-74a4f2fe12b8/) |
| S9 | Dzeparoska & Leon-Garcia, *KPI Assurance and LLMs for Intent-Based Management* | IEEE NOMS 2025 | Closed-loop assurance: monitor, verify, corrective actions | [10.1109/NOMS57970.2025.11073595](https://doi.org/10.1109/NOMS57970.2025.11073595) |
| S10 | Wang et al., *Intent-Driven Network Management with Multi-Agent LLMs: The Confucius Framework* | ACM SIGCOMM 2025 | Industry deployment (Meta); human/model interaction primitives | [link](https://consensus.app/papers/details/w:3120cfd3-8914-4d38-8ca9-406acd62de0b/) |
| S11 | Zhou et al., *MeshAgent: Enabling Reliable Network Management with LLMs* | ACM SIGMETRICS 2026 | Constraints for validation; abstaining when confidence is low | [link](https://consensus.app/papers/details/w:c9329e21-01a1-4608-8334-e65906022252/) |
| S12 | Lira et al., *LLMs for Zero Touch Network Configuration Management* | IEEE Comm. Magazine 2025 | Generate, verify, then configure (ZSM) | [10.1109/MCOM.001.2400368](https://doi.org/10.1109/MCOM.001.2400368) |
| S13 | Mekrache et al., *Intent-Based Management of Next-Generation Networks: an LLM-Centric Approach* | IEEE Network 2024 | Intent-based networking with LLMs | [10.1109/MNET.2024.3420120](https://doi.org/10.1109/MNET.2024.3420120) |
| S14 | Lin et al., *An LLM-based Agentic Framework for Accessible Network Control* | ACM SIGMETRICS PER 2025 | Agentic network control by non-experts (risk motivation) | [link](https://consensus.app/papers/details/w:57167d11-0d68-4c9e-9109-f629173f55a3/) |
| S15 | Donadel et al., *Can LLMs Understand Computer Networks? Towards a Virtual System Administrator* | IEEE LCN 2024 | Evidence LLM network understanding is imperfect | [10.1109/LCN60385.2024.10639641](https://doi.org/10.1109/LCN60385.2024.10639641) |
| S16 | Shi et al., *Multi-Agent System and Fine-Tuned SLMs for Automated Telecom Network Troubleshooting* | IEEE ICC Workshops 2026 | Agents proposing corrective actions in telecom | [10.1109/ICCWorkshops63917.2026.11586230](https://doi.org/10.1109/ICCWorkshops63917.2026.11586230) |
| S17 | Tseng et al., *SADE: Symptom-Aware Diagnostic Escalation for LLM-Based Network Troubleshooting* | IEEE LCN 2026 | Phase-gated diagnosis; separating evidence from commitment | [10.1109/LCN67947.2026.11660797](https://doi.org/10.1109/LCN67947.2026.11660797) |
| S18 | Martínez-Páez et al., *VETRA: Verifiable Transparency Contracts for Agentic Network Management* | IEEE/IFIP NOMS 2026 | Deterministic module gates execution; auditable logs; 5–7% latency overhead | [10.1109/NOMS69089.2026.11668398](https://doi.org/10.1109/NOMS69089.2026.11668398) |

### B3. Benchmarks, testbeds and verified configuration (5)
| # | Paper | Venue, year | Use in our paper | DOI or link |
|---|---|---|---|---|
| S19 | Wang et al., *A Network Arena for Benchmarking AI Agents on Network Troubleshooting* (NIKA) | arXiv 2025 | Network troubleshooting benchmark; evaluation framing | [link](https://consensus.app/papers/details/w:529f82f8-cbd1-4ae1-836f-bfd6c7c3af9c/) |
| S20 | Protogeros et al., *Benchmarking LLM-Driven Network Configuration Repair* (Cornetto) | arXiv 2026 | Repair "without introducing new disruptions" | [link](https://consensus.app/papers/details/w:a5a5e25f-094d-4aef-9ecc-5921dbd5349c/) |
| S21 | Liu et al., *NetConfArena: An Executable Benchmark for LLM Agents in Closed-Loop Network Configuration* | arXiv 2026 | Executable, closed-loop evaluation | [link](https://consensus.app/papers/details/w:811bbc45-c8a2-4215-a385-577d5c30df27/) |
| S22 | Shayoni et al., *NetInjectBench: Indirect Prompt Injection in Tool-Using LLM Agents for Network Operations* | arXiv 2026 | 82.5% unsafe tool use with naive execution; motivates gating | [link](https://consensus.app/papers/details/w:dc239a68-4f3f-4871-9496-c7d570aefcde/) |
| S23 | Guo et al., *From Generation to Guarantee: Intent-Based Configuration Update with Verification Feedback* (Artanis) | IEEE INFOCOM 2026 | LLM translator + independent multi-objective verifier; policy violations −32.6% | [10.1109/INFOCOM59046.2026.11571454](https://doi.org/10.1109/INFOCOM59046.2026.11571454) |

### B4. Agent action safety, TOCTOU and guardrails (7)
| # | Paper | Venue, year | Use in our paper | DOI or link |
|---|---|---|---|---|
| S24 | Lilienthal et al., *Mind the Gap: TOCTOU Vulnerabilities in LLM-Enabled Agents* (TOCTOU-Bench) | arXiv 2025 | First TOCTOU study for agents; motivates S3 | [link](https://consensus.app/papers/details/w:ba5bcc11-535e-42ec-8743-59864260fffc/) |
| S25 | Zheng et al., *Stale Does Not Mean Unsafe: Guard Precision for Tool-Using LLM Agents under Infrastructure State Races* | arXiv 2026 | Freshness guards block 92–95% of benign races; supports our **narrowed** re-check digest | [link](https://consensus.app/papers/details/w:6d7f04bf-afd2-440d-ac22-06f63aefc3ac/) |
| S26 | Santos-Grueiro, *Temporary Authority, Permanent Effects: Commit-Time Authorization for LLM Agents* | arXiv 2026 | Authorization must be current at commit time | [link](https://consensus.app/papers/details/w:4cceff32-db15-429b-b428-671e0e5bd4d9/) |
| S27 | Cuadron et al., *SABER: Small Actions, Big Errors: Safeguarding Mutating Steps in LLM Agents* | arXiv 2025 | Mutating actions drive failure; gate only what changes state | [link](https://consensus.app/papers/details/w:e4bcb019-1e67-4633-b0f9-cc54076f0ecf/) |
| S28 | Labarta et al., *Safety Signals to Verify NetOps Agents with Action-Level Granularity* | arXiv 2026 (first pass noted NeurIPS 2026: verify) | Per-action harm/progress ground truth on NetArena, 10 models | [link](https://consensus.app/papers/details/w:2ef70fda-5f77-4425-b526-d955e5a49e80/) |
| S29 | Mansoor et al., *Verified Tool Calls Improve LLM Agent Reliability Under Non-Atomic Failures* | arXiv 2026 | Post-condition verification after actions (our post-check) | [link](https://consensus.app/papers/details/w:aedd9ce1-51c5-4fb8-b099-900a1f8c7a7b/) |
| S30 | Tang et al., *Guardrailing LLM and Agentic Decisions for 6G AI-RAN* | IEEE CCNC 2026 | Review of model- and agent-level guardrails for network agents | [10.1109/CCNC65079.2026.11366609](https://doi.org/10.1109/CCNC65079.2026.11366609) |

### B5. Considered and left out (IEEE pass)
Recorded so the choice can be checked:
- *Leveraging AI Agents for Autonomous Networks* (IEEE Comm. Mag. 2026): about RAN link
  adaptation, not remediation safety.
- *AGILE-6G* (IEEE Network 2026): agentic 6G orchestration vision, with no verification
  results in its abstract.
- *Mapping the Landscape of GenAI in Network Monitoring and Management* (IEEE TNSM 2025): a
  good survey, but S2–S5 already cover the background.
- *Evaluating Self-Reflective LLM Agents for Kubernetes Troubleshooting* (IEEE Access 2026)
  and *KAT* (INFOCOM 2026): troubleshooting capability, not gating.

Any of these is a reasonable swap if a reviewer asks for it.

---

## Part C: standards (IETF Internet-Drafts, cite as "work in progress")
From the first pass; not counted in the 40.
- draft-cui-nmrg-llm-nm-02 (LLM4Net): human-in-the-loop, confidence-based escalation, provenance.
- draft-smith-opsawg-ai-network-governance-01: bounded autonomy, minimum necessary action,
  reversibility, transparency.
- draft-wnd-opsawg-icon-ps-00 (ICON): observability, intervention and control of network agents.
- draft-jadoon-nmrg-agentic-ai-autonomous-networks: architecture plus a safety/determinism section.
- draft-wmz-nmrg-agent-ndt-arch-06: agents plus network digital twin.
- draft-cxxx-nmrg-ai4ibn-00: agentic AI for intent-based networking (RFC 9315).
- draft-zm-rtgwg-mcp-troubleshooting-01: MCP-based troubleshooting and closed-loop remediation.

---

## Part D: how to use this in the paper
- **Metrics that match prior work:**
  - Unsafe APPLY rate (C3)
  - unsafe executed actions (C9 VISTA's 41% baseline)
  - wrong-fix rate (C2)
  - collateral damage / unsafe executed (C4, C5)
  - recovery rate (C4, C10)
  - added latency (C2, C4, C5, C9, S18)
  - refusals (C9)
- **Gaps we cover on purpose:**
  1. An ablation that attributes safety to each component. C4 and C9 also have one, but
     neither separates the gate from a use-time re-check.
  2. The cost of safety, measured as false blocks of correct fixes.
  3. Multiple LLMs, with released code and run logs. C9 uses one backbone.
- **Our own limitations, to state up front:**
  - 6-node topology and few fault types
  - emulation, not real hardware
  - a scripted state change in the gap
  - small N: no batch has run yet
- **Before submission:**
  - Read C1–C10 in full and replace "—" cells with what each paper really does.
  - Check whether the arXiv items (C3 and 10 supporting) now have peer-reviewed versions.
  - Repeat the IEEE Xplore search close to the deadline, because 2026 proceedings are
    still being added.
