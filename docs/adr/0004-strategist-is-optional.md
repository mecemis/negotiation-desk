# 4. The strategist is optional

**Status:** accepted, 2026-12-23

## Context

One negotiator talks to each supplier. In the first design a second agent, the strategist, read all conversations between rounds and coached every negotiator. The evaluation has an arm for each setup, to find out what the coaching is worth.

On the 20 test scenarios with Claude Haiku 5.5, the negotiators captured 63% of the possible value on their own and 54% with a strategist. The difference is -9%, with a 95% interval from -18% to +0%. A run with a strategist also cost $0.034 instead of $0.019 and took 200 seconds instead of 83.

## Decision

- The strategist is off by default. `desk run --strategist` turns it on.
- Code still coordinates every round: it sets the target price, shows each negotiator the competing offers without names, and decides when to stop.
- When the buyer rejects a result, the reason goes to the negotiators directly, with amounts removed.
- The evaluation keeps both arms, so the question can be asked again for other models and prompts.

## Consequences

- The default run has fewer model calls, a lower price and a better measured result.
- The result holds for this model, these prompts and one run per scenario. See [the results](../../evals/results/README.md).
