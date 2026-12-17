# Guarded actions

[![ci](https://github.com/NDapsIQ-Systems/guarded-actions/actions/workflows/ci.yml/badge.svg)](https://github.com/NDapsIQ-Systems/guarded-actions/actions/workflows/ci.yml) [![licence: MIT](https://img.shields.io/badge/licence-MIT-blue.svg)](LICENSE)

> The scariest sentence in AI projects: *"and then the agent just updates the system."*

## The scenario
Support staff spend hours on routine refunds and cancellations. You want an AI to take the first step, but a model that can change a live system can also be wrong, tricked, or run twice. So the AI here has **no access to the system at all**. It can only *propose*. Everything after that is ordinary, auditable code.

| Request | What happens |
|---|---|
| Refund up to the automatic limit | runs, and is logged |
| Refund above it, up to the approval limit; any cancellation | **pauses** until a named person approves |
| Above the limit, more than was paid, unknown order, shipped order cancel | refused with the reason |
| Unclear or hostile request | refused |

Limits live in a policy file ([data/policy.json](data/policy.json)) that is validated on load. Approvals survive restarts: submit today, approve tomorrow from another machine.

```mermaid
flowchart LR
  P[AI proposes an action] --> G{policy guard in code}
  G -- within limit --> X[execute once] --> L[(audit log)]
  G -- risky --> H[pause for a named person] --> X
  G -- not allowed --> R[refuse with reason] --> L
  H -- rejected or unnamed --> R
```

## Run it
```
pip install -e ".[dev]"
guarded-actions submit "refund 20 on order A100"       # done, exit 0
guarded-actions submit "refund 300 on order A200"      # WAITING, prints a thread id, exit 3
guarded-actions decide <thread id> --approve --by Dana # finishes it, records Dana
guarded-actions submit "refund 5000 on order A300"     # refused, exit 1
pytest
```
State (orders, pending approvals, audit log) goes in `./state`. Use `--policy data/policy.json` to load limits from a file.

## Engineering notes
- **The model cannot talk its way past the guard.** A test feeds the system a model that proposes a 99,999 refund: policy still refuses. The model's job is parsing, not permission.
- **Nothing before approval has side effects.** The pause happens before the execute step, using LangGraph's `interrupt` and a SQLite checkpointer. A test throws the whole graph away between submit and approval to prove the pending request survives.
- **No name, no approval.** An approval without an approver name is treated as a rejection.
- **Idempotent.** Sending the same action twice acts once.
- **Crash-safe storage.** The order file is written atomically.
- **Audit trail.** One JSON line per request: time, request, action, verdict, reason, approver, result.

## Limits
The order system is a file-backed stand-in; replace `store.py` with your API client. Approver identity is a typed name, which is fine for a demo and not for real separation of duties (see [the production checklist](docs/production-checklist.md)).

## Stands alone, part of a set
This repository is complete on its own: its own tests, container, CI and licence. It is one of five NDapsIQ AI examples, all built on the same principle: *certainty where it counts, AI where it helps*.

- [Requirements review](https://github.com/NDapsIQ-Systems/requirements-review)
- [Legacy modernization planner](https://github.com/NDapsIQ-Systems/legacy-modernization-planner)
- [API design reviewer](https://github.com/NDapsIQ-Systems/api-design-reviewer)
- [Fault triage](https://github.com/NDapsIQ-Systems/fault-triage)

Services and contact: [ndapsiq.com](https://www.ndapsiq.com)
