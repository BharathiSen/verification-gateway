# VeriFix demo

A verification-gated LLM agent for network fault remediation, running on Mininet in WSL.

```
Mininet (WSL) -> telemetry/ -> agent/ -> gate/ -> controller/ -> network
```

- **agent/** proposes a fix (REROUTE / DO_NOTHING / ESCALATE). It never touches the network.
- **gate/** runs its own OAM tests (T1-T5) and decides ALLOW / BLOCK / ESCALATE.
- **controller/** re-checks live state against the failure-time snapshot, then
  executes, or refuses if the state has changed.

Status: Stage 0 (skeleton). The full README comes in Stage 8.

## Quick check (offline)

```
pip install -r requirements.txt
python -m pytest
```
