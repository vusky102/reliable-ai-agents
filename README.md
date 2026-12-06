![Reliable AI Agents reference project](assets/banner.svg)

# Reliable AI Agents

**A runnable reference implementation for durable agent-tool execution.**

This project answers a practical question: what happens if an agent successfully performs an external action, but crashes before saving the result?

Blindly retrying may duplicate the action. Saving a checkpoint alone cannot close that gap. This example combines an immutable tool proposal, durable approval, a stable operation key, and a cooperating idempotent tool.

## Quick start

Python 3.11 or newer. Standard library only; no API keys, cloud services, or model downloads.

```sh
python -m unittest discover -s tests -v
python demo.py
```

The demo uses isolated temporary databases, deliberately exits a child process at three boundaries, then starts a fresh process to recover. It asserts that a completed run returns the same receipt and that only one simulated ticket exists.

## Architecture

```mermaid
flowchart TD
    I[Synthetic incident] --> P[Deterministic planner]
    P --> C[(Agent checkpoint database)]
    C --> A{Approved?}
    A -->|No| H[Return proposal for review]
    H -->|Explicit approval| C
    A -->|Yes| T[Invoke tool with stable operation key]
    T --> D[(Separate tool database)]
    D -->|Atomic insert or existing receipt| R[Persist completed checkpoint]
    R --> O[Return stable receipt]
```

The agent and tool use separate SQLite databases. They do not share a transaction. This deliberately models the uncertainty between a remote side effect and its caller's checkpoint.

## Try the failure yourself

Run the first command without approval to inspect the proposal:

```sh
python agent.py --store .demo --run-id incident-1 --incident "Synthetic service latency"
```

Approve the exact proposal and inject a process exit after the tool has committed the ticket:

```sh
python agent.py --store .demo --run-id incident-1 --incident "Synthetic service latency" --approve --crash-at after_tool
```

The command intentionally exits with status 86 on a fresh run. Resume using the same run ID and input:

```sh
python agent.py --store .demo --run-id incident-1 --incident "Synthetic service latency"
```

Expected result for a fresh store:

```json
{"provider_ticket_count": 1, "result": {"ticket_id": 1}, "state": "completed"}
```

Repeat the resume command: the receipt remains the same. Use a new run ID or a new store for another independent experiment.

## Recovery evaluation

Verified locally on macOS, Python 3.12.5, 6 December 2026:

| Injected failure | Durable agent state at exit | Tool effects before resume | Tool effects after resume |
| --- | --- | ---: | ---: |
| After durable intent, before tool | approved | 0 | 1 |
| After tool commit, before final checkpoint | approved | 1 | 1 |
| After final checkpoint | completed | 1 | 1 |

All three subprocess recovery demonstrations passed. Ten automated tests passed, covering approval, the three crash windows, stable replay, input conflicts, idempotency-key conflicts, distinct operations and concurrent duplicate calls/resumes.

The CI workflow runs the same tests and demo on Python 3.11 and 3.12. Local results above are not a claim that hosted CI has passed.

## Design decisions

| Decision | Why |
| --- | --- |
| Persist plan before execution | Avoid asking a planner to generate a different operation on resume |
| Bind approval to persisted input | Prevent changed input from reusing an existing approval |
| Derive one stable operation key per logical run | Retried tool calls refer to the same logical operation |
| Atomic provider insert with a unique key | Concurrent duplicate invocations cannot create a second ticket |
| Compare canonical payloads | Reusing an idempotency key for different work is rejected |
| Store the completed receipt | Completed runs return their original result without another tool call |

## Guarantees and limitations

This is a deterministic tool-using agent workflow, not an LLM benchmark or production agent framework. The planner is a small rule-based stand-in for a validated LLM tool proposal. The ticket provider is a local simulation that atomically stores both its side effect and idempotency ledger in one database.

The demonstrated property is one logical simulated ticket per operation key while the tool's ledger remains intact. It is not a universal exactly-once execution guarantee: calls may be attempted multiple times. A real provider must honor the same key and payload, retain receipts across the full retry horizon, and support reconciliation when outcomes are uncertain. If those guarantees are absent, stop for reconciliation rather than blindly retrying a non-idempotent write.

The example does not model network partitions, provider ledger loss, distributed leases, arbitrary tool chains, approval authentication, or power-loss testing. It uses synthetic input only and does not connect to a real ticketing system.

## Repository map

- `agent.py` — durable agent and simulated idempotent tool
- `demo.py` — process-exit recovery evaluation
- `tests/test_recovery.py` — automated behavioral tests
- `.github/workflows/test.yml` — repeatable CI checks

## Related work

[Engineering portfolio](https://vusky102.github.io/) · [Aura Flow case study](https://github.com/vusky102/aura-flow-showcase) · [Faceless Voice case study](https://github.com/vusky102/faceless-voice-showcase)

An independent educational example for Son Vu (Lucas)'s engineering portfolio. No employer or private application source is included.
