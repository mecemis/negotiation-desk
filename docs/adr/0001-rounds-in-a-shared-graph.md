# 1. Negotiate in rounds in one shared graph

**Status:** accepted, 2026-12-23

## Context

Several suppliers negotiate at the same time. Three shapes were possible:

| Shape | Strength | Weakness |
|---|---|---|
| Rounds in one shared graph | Offers are compared after every round, so one supplier's offer can be used with another | A slow supplier holds up the round |
| One independent negotiation per supplier, compared at the end | Simpler | Suppliers never compete |
| One agent that calls suppliers as tools | Least code | Order, limits and parallelism are left to the model |

## Decision

The main graph sends one branch per active supplier (`Send`), collects all replies, lets the coordinator decide, and starts the next round. Each branch runs a small subgraph: draft, check, send, screen.

- **`draft` and `send` are separate nodes.** LangGraph restarts an interrupted node from its beginning. The text has to be in a checkpoint before it leaves, so that a resumed run sends the same message and not a new one.
- **The graph runs with `durability="sync"`.** By default checkpoints are written in the background, and a crash could lose the draft that was just sent.
- **Message and order ids are derived from the run** (`run:supplier:round`). The gateway returns the first result when it sees an id again.
- **Questions to a person are asked in the main graph only**, in nodes that do nothing before the `interrupt`.

## Consequences

- A killed process continues where it stopped, without a second message or order. A test kills a real process and compares the result with an undisturbed run.
- Each supplier call has a timeout. A supplier that misses two rounds in a row is dropped.
- State holds plain JSON data, because that is what comes back unchanged from a checkpoint.
