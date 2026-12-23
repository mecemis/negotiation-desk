# 3. The supplier simulator decides in code

**Status:** accepted, 2026-12-23

## Context

The agent has to be compared with a baseline. If a model played the suppliers, results would change from run to run, a persuasive text could talk a supplier below its cost, and nobody could say how good the best possible deal was.

## Decision

- Each supplier has a cost for every term, an opening margin, a lowest margin and a pace of concession. A pure function turns an offer into a reply.
- Each supplier has one to three hidden facts, such as "early payment is worth a real discount". A question on the right topic reveals them. They are always true to the supplier's costs.
- Sentences come from templates. A model can phrase them in the demo (`--live-wording`), never in an evaluation.
- Because the costs are known, the best possible deal can be computed. **Captured value** is 0% at the best opening offer and 100% at the best possible deal.
- Which term is cheap and which is expensive differs by supplier, so no single trade is right everywhere.
- Scenarios, simulator and rule bot are frozen before the agent is tuned. A test fails if they change without a new version, and a new version means measuring everything again.

## Consequences

- The rule bot gives the same result every time and costs nothing to run.
- Prompts are tuned on 10 development scenarios. The 20 test scenarios are used once, for the reported result.
- Simulated suppliers are more orderly than real ones. The results compare strategies with each other, they do not predict savings in a real purchase.
