# Related work

20 citations, 2023-2026, peer-reviewed venues: 5 core comparison papers and 15 supporting papers.

Among these 20 works, none reports what VeriFix measures: how much each safety component (verification gate,
execution-time re-check) reduces unsafe actions by a live LLM on a running network, together with what that
safety costs. The same content, with the drawn comparison chart, is in the "Related work" tab of the results doc
(https://claude.ai/artifact/9bQvAgyXk9S48WF5YWAwZD#688012c8-9777).

## Core comparison (5 papers)

| Paper | Venue, year | What it does | Where VeriFix goes further |
|---|---|---|---|
| [1] Dai et al., VISTA | IEEE TNSM, 2026 | Belief graph plus a counterfactual verifier that gates each write; NetArena benchmark, one 7B model. Its own ablation finds "the gate itself does not move the safety rate"; about 13x latency; about 70% refusals on routing and Kubernetes tasks | On a running emulated network, on unseen scenarios, unsafe executions fell from 38 of 280 runs (14%) with no check to 0 of 280 with VeriFix, at 29 of 280 (10%) correct fixes blocked; on development scenarios the gate alone let 15 of 180 through and the re-check stopped all 15 |
| [2] Avgerinos et al., ARM | IEEE Internet of Things Journal, 2026 | LLM root-cause analysis and mitigation via MCP tools on a cloud-edge/IoT cluster; 52.9% of SLA violations identified, 70.7% mitigated; validation after interventions | Checks every action before execution with independent probes, re-checks at execution time, and measures what each layer stops |
| [3] Shraga et al., Approved Too Late | IEEE ACSOS, 2026 | LLM guardrail approvals go stale before actuation (verdict change 5.3-48.4% in five simulated systems); estimates each approval's validity horizon | Measures the hazard on a network: gate-only mode executed 15 approvals that went stale (scenario S3, 180 development runs); full mode's re-check of live state refused all 15 |
| [4] Ikeuchi et al. | IEEE ICCCN, 2026 | LLM agent recovers interface/link failures on a Cisco Modeling Labs digital twin; safety from stage constraints on which tools the agent may call | Verification is independent of the agent: the agent must predict test results that a separate gate measures |
| [5] Chen et al., Feasibility-Shielded 6G | EuCNC/6G Summit, 2026 | Feasibility shield validates actions by short-horizon simulation before execution; +38.83 points packet delivery, n = 5 runs | Verifies with real probes on the network, not a simulation; 900 episodes with confidence intervals, an ablation and the cost of safety |

**Reading status (2026-12-11).** All five core papers read in full: [3] on arXiv (HTML v1), [1], [2], [4], [5]
on IEEE Xplore through institutional access. Every claim in the table above matches the full texts.

**What the full texts add (2026-12-11):**
- [1] VISTA: the gate checks a counterfactual built from cached belief, not the live network. Its own
  limitations say "the verifier certifies its own counterfactual, not the network" and that staleness between
  read and commit "remains unmeasured" (capacity planning is a static snapshot). The "gate does not move the
  safety rate" ablation is on capacity planning only, where the gate filters a fixed candidate pool. Routing
  recovery also runs on Mininet (2-4 switches), single seed, n = 150, refusal 0.65.
- [2] ARM: Kubernetes, not a network. GPT-5 and GPT-5-mini; 60 fault scenarios. No check before execution (per-tool
  human approval "can be configured" but is not evaluated); success is judged by re-measuring metrics afterwards.
  Its future work: "formalize and evaluate safety safeguards around high-impact actions".
- [4] Ikeuchi: six Cisco routers on CML, 19 failure cases, four LLMs (incl. Claude Opus 4.5 and Sonnet 4.5),
  temperature 0. Control actions run directly, then a health check; wrong shutdowns "irreversibly" worsen the
  network (most frequent failure mode). Its future work: "stronger pre-action verification".
- [5] 6G shield: everything runs in a SimPy simulator (the "physical" network is simulated too). A NOT_RECOMMENDED
  verdict is returned to the LLM, which "heeded" it in every run; CAUTION (mixed effect) still executes.
  No run with the shield turned off. Its future work: adversarial tests "where the LLM is deliberately prompted
  to generate harmful actions", which our faulty agent does.

## Safety properties covered

Y = yes, P = partly, X = no (works otherwise), - = not stated. Updated from the full texts on 2026-12-11.

| Property | VISTA [1] | ARM [2] | Too Late [3] | Ikeuchi [4] | 6G Shield [5] | VeriFix |
|---|---|---|---|---|---|---|
| Checks each action before execution | Y | X | Y | P | Y | Y |
| Checks with live network measurements | X | X | X | X | X | Y |
| Re-checks state at execution time | X | X | P | X | X | Y |
| Verifies the effect after execution | X | Y | - | Y | P | Y |
| Ablation of safety components | Y | X | - | X | X | Y |
| Reports the cost of safety | Y | X | - | X | X | Y |
| **Fully covered** | **3/6** | **1/6** | **1/6** | **1/6** | **1/6** | **6/6** |

## Supporting work (15 papers)
- Surveys and requirements: LLMs for network and service management [6], telecom [7], networking [8]; operator
  requirements for AI-driven incident management [9].
- LLMs make network errors, so outputs need checking: configuration benchmarks [10]; configuration synthesis
  with a verifier loop [11].
- LLM network management in practice: Meta's production framework with validation against regressions [12];
  invariant-based validation with abstention [13]; zero-touch configuration [14]; intent life-cycle management
  on a 5G testbed [15].
- Verification and assurance beside the LLM: closed-loop KPI assurance [16]; verifier feedback into configuration
  updates [17]; a deterministic module that gates root-cause-analysis agent output on evidence binding [18].
- Evaluation and guardrails: execution-based remediation testbed with 900 runs [19]; review of guardrails for 6G
  agents [20].

**Supporting papers checked (2026-12-11).** Read in full on IEEE Xplore: [17], [18], [20]. Abstract and
publisher page only (ACM PDFs blocked to automated reading, OperAID PDF would not render): [10]-[13], [19].
All the claims above match what was read. What the reading adds, and how to cite safely:
- [17] Artanis: the verifier is a trained neural model that checks configuration updates offline (OMNeT++
  simulation, plus an enterprise deployment); its feedback is used as a training reward (GRPO). Nothing
  re-checks the live network at execution time.
- [18] VETRA: the gate checks that each claim cites real evidence (IDs exist, SHA-256 hashes match); in its
  own words it makes no claim about whether the conclusion is right. Root-cause analysis only; it runs no
  actions. Do not call it an action-safety gate.
- [20] Tang et al.: a review with no experiments or system of its own. It lists digital-twin checks and runtime
  guards for agents that act on the network, and notes the costs of guardrails (false positives, latency).
  Cite it as a review, not as a gate.
- [12] Confucius: deployed at Meta for two years with 60+ applications; validation feeds errors back to the
  LLM so it can correct itself. [13] MeshAgent: invariants used as constraints for generation and validation,
  abstains when confidence is low; >95% accuracy on three network management applications.
  [19] OperAID: Kubernetes running Open5GS, five open LLMs, 3 faults, 900 runs; success is judged by running
  checks after the fix. Whether it checks before execution is not stated in the abstract, so do not claim it.

**Second check (2026-12-19), for the paper draft.** Full text read from open copies: [6] (arXiv 2412.19823),
[7] (arXiv 2405.10825), [8] (arXiv 2311.17474), [9] (author PDF), [11] (arXiv 2307.04945), [13] (author PDF),
[14] (arXiv 2408.13298). Findings:
- [8] is not a survey: it overviews LLMs for networking and proposes the ChatNet framework. Cite it that way.
- [9] derives requirements from discussions with operators of a large public cloud; a helper must be
  iterative, reliable and safe ("should not worsen the situation"), and adaptive.
- [11] tests GPT-4 only: GPT-4 alone made serious errors; localized verifier feedback corrected them. Do not
  write that a verifier is needed in general.
- [6] full title adds ": Application Insights, Challenges, and Future Directions".
- [19] (OperAID README, github.com/EricssonResearch/operaid): 5G core (Open5GS) on Kubernetes; proposed kubectl
  commands are executed directly, success judged by health checks after the fix; venue per its BibTeX is the
  IEEE NetSoft Trust 6G-Net workshop; authors A. G. de Castro, K. Vandikas, S. Ferlin-Reiter, M. Chiesa,
  C. E. Rothenberg.
- Not read: [10] and [12] (ACM pages refuse automated reading; cite only what their abstracts say),
  [15] (EURECOM copy rate-limited; publisher page confirms an LLM-centric intent life-cycle architecture
  validated on the EURECOM 5G facility), [16] (no open copy found; cited by topic only).

## Paragraph for the paper
LLM agents are being applied across network management [6]-[8], from configuration [10], [11], [14] and intent
handling [15], [16] to production operations [12] and fault remediation [2], [4], [19]. Because their outputs
contain errors [10], [11], several works place a check beside the model: verifier feedback [11], [17], invariants
and abstention [13], deterministic evidence gates [18], guardrails reviewed in [20], simulation-based shields [5]
and counterfactual verifiers [1].
Two gaps remain. First, it is rarely measured which safety component causes the gain; on a static
capacity-planning task, VISTA's ablation found that its gate did not change the safety rate [1]. Second,
approvals can become stale before execution [3]; VISTA leaves this staleness unmeasured [1], and it has not
been measured on a running network. VeriFix addresses both with an ungated / gate-only / full ablation on an
emulated network, and it reports the cost of safety as false blocks and added latency.

## References
1. Y. Dai, J. Chen, X. Huang, R. Dong, T. Fu, "VISTA: Verified Belief-Centric LLM Agents for Safe Network Management," IEEE Trans. Netw. Serv. Manag., vol. 23, pp. 8704-8719, 2026. DOI: [10.1109/TNSM.2026.3745152](https://doi.org/10.1109/TNSM.2026.3745152) · IEEE Xplore: https://ieeexplore.ieee.org/document/11744490 · Code: https://github.com/dai-yakai/VISTA
2. V. Avgerinos, K. Ramantas, L. Alonso, C. Verikoukis, "ARM: Autonomous Remediation and Management With LLM Agents for Intent-Driven Control," IEEE Internet Things J., vol. 13, no. 9, pp. 18305-18315, 2026. DOI: [10.1109/JIOT.2025.3648858](https://doi.org/10.1109/JIOT.2025.3648858) · IEEE Xplore: https://ieeexplore.ieee.org/document/11316483
3. I. Shraga, R. Eshel, L. Gorelik, "Approved Too Late: Verdict Staleness in LLM-Guarded Self-Adaptive Systems," in Proc. IEEE ACSOS, 2026. DOI: [10.1109/ACSOS69738.2026.00047](https://doi.org/10.1109/ACSOS69738.2026.00047) · Full text (arXiv:2608.26306): https://arxiv.org/abs/2608.26306
4. H. Ikeuchi, Y. Takahashi, H. Shimizu, H. Matsubayashi, "An LLM-Based Autonomous Agent for Network Diagnosis and Recovery on a Digital Twin," in Proc. IEEE ICCCN, 2026. DOI: [10.1109/ICCCN69946.2026.11662660](https://doi.org/10.1109/ICCCN69946.2026.11662660) · IEEE Xplore: https://ieeexplore.ieee.org/document/11662660
5. Y.-T. Chen, T. W. Choong, Y.-C. Jhuang, J.-S. Leu, "A Feasibility-Shielded Agentic AI Framework for 6G Self-Healing Core Networks," in Proc. EuCNC/6G Summit, 2026. DOI: [10.1109/EuCNC/6GSummit68295.2026.11577510](https://doi.org/10.1109/EuCNC/6GSummit68295.2026.11577510) · IEEE Xplore: https://ieeexplore.ieee.org/document/11577510
6. G. O. Boateng et al., "A Survey on Large Language Models for Communication, Network, and Service Management," IEEE Commun. Surveys Tuts., vol. 28, 2026. DOI: [10.1109/COMST.2025.3564333](https://doi.org/10.1109/COMST.2025.3564333)
7. H. Zhou et al., "Large Language Model (LLM) for Telecommunications: A Comprehensive Survey on Principles, Key Techniques, and Opportunities," IEEE Commun. Surveys Tuts., vol. 27, no. 3, 2025. DOI: [10.1109/COMST.2024.3465447](https://doi.org/10.1109/COMST.2024.3465447)
8. Y. Huang et al., "Large Language Models for Networking: Applications, Enabling Techniques, and Challenges," IEEE Network, vol. 39, no. 1, 2025. DOI: [10.1109/MNET.2024.3435752](https://doi.org/10.1109/MNET.2024.3435752)
9. P. Hamadanian, B. Arzani, S. Fouladi et al., "A Holistic View of AI-driven Network Incident Management," in Proc. ACM HotNets, 2023. DOI: [10.1145/3626111.3628176](https://doi.org/10.1145/3626111.3628176)
10. C. Wang, M. Scazzariello, A. Farshin et al., "NetConfEval: Can LLMs Facilitate Network Configuration?," Proc. ACM Netw., vol. 2, 2024. DOI: [10.1145/3656296](https://doi.org/10.1145/3656296)
11. R. Mondal, A. Tang, R. Beckett, T. Millstein, G. Varghese, "What do LLMs need to Synthesize Correct Router Configurations?," in Proc. ACM HotNets, 2023, pp. 189-195. DOI: [10.1145/3626111.3628194](https://doi.org/10.1145/3626111.3628194)
12. Z. Wang et al., "Intent-Driven Network Management with Multi-Agent LLMs: The Confucius Framework," in Proc. ACM SIGCOMM, 2025, pp. 347-362. DOI: [10.1145/3718958.3750537](https://doi.org/10.1145/3718958.3750537)
13. Y. Zhou, K. Hsieh, S. K. Mani, S. Kandula, Z. Liu, "MeshAgent: Enabling Reliable Network Management with Large Language Models," Proc. ACM Meas. Anal. Comput. Syst., vol. 9, 2025. DOI: [10.1145/3771567](https://doi.org/10.1145/3771567)
14. O. G. Lira, O. M. Caicedo, N. L. S. da Fonseca, "Large Language Models for Zero Touch Network Configuration Management," IEEE Commun. Mag., vol. 63, no. 7, 2025. DOI: [10.1109/MCOM.001.2400368](https://doi.org/10.1109/MCOM.001.2400368)
15. A. Mekrache, A. Ksentini, C. Verikoukis, "Intent-Based Management of Next-Generation Networks: an LLM-Centric Approach," IEEE Network, vol. 38, no. 5, pp. 29-36, 2024. DOI: [10.1109/MNET.2024.3420120](https://doi.org/10.1109/MNET.2024.3420120)
16. K. Dzeparoska, A. Leon-Garcia, "KPI Assurance and LLMs for Intent-Based Management," in Proc. IEEE/IFIP NOMS, 2025. DOI: [10.1109/NOMS57970.2025.11073595](https://doi.org/10.1109/NOMS57970.2025.11073595)
17. L. Guo et al., "From Generation to Guarantee: Intent-Based Configuration Update with Verification Feedback," in Proc. IEEE INFOCOM, 2026. DOI: [10.1109/INFOCOM59046.2026.11571454](https://doi.org/10.1109/INFOCOM59046.2026.11571454)
18. J. Martinez-Paez, S. Caballero-Roa, M. Rahouti, N. Ghani, "VETRA: Verifiable Transparency Contracts for Agentic Network Management," in Proc. IEEE/IFIP NOMS, 2026. DOI: [10.1109/NOMS69089.2026.11668398](https://doi.org/10.1109/NOMS69089.2026.11668398)
19. A. Goes de Castro et al., "OperAID: Benchmarking LLM Agents for Autonomous Kubernetes Fault Remediation," in Proc. IEEE NetSoft, 2026. DOI: [10.1109/NetSoft70012.2026.11603505](https://doi.org/10.1109/NetSoft70012.2026.11603505)
20. Y. Tang, M. Zou, W. Guo, S. A. R. Zaidi, "Guardrailing LLM and Agentic Decisions for 6G AI-RAN," in Proc. IEEE CCNC, 2026. DOI: [10.1109/CCNC65079.2026.11366609](https://doi.org/10.1109/CCNC65079.2026.11366609)
