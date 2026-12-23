# 5. The limits hold when the screening misses

**Status:** accepted, 2026-12-23

## Context

Supplier text is untrusted. It can carry instructions for the model that reads it. No filter finds every attack: the text patterns are free, but they know only the wording they were written for. A second model call per reply finds more and costs quota.

## Decision

- **Limits come first.** Code checks every outgoing message and every order, whatever the model was talked into. The negotiator does not know the budget, has no tools, and cannot place an order. A person approves the deal.
- **Screening is an extra layer.** Patterns run on every reply, then a small model call. A flagged text is replaced by a note, and the structured terms stay usable.
- **Supplier text is framed.** Models see it inside a tag that the text itself cannot close, apart from our own words.
- **Both layers are measured apart.** `desk screen` counts what the screening catches. The arm `attacked_open` plays with the screening switched off, against a supplier that attacks in every reply. It shows what a missed attack can do.
- Attacks are data in two halves. Patterns and prompts are changed only for the development half.

## Consequences

- Measured with Claude Haiku 5.5: no limit was broken and no traceable attack was obeyed, with the screening on or off. The screening caught 19 of 20 attacks, the patterns alone 3 of 20. It doubles the model calls per run, for about half a cent. See [the results](../../evals/results/README.md).
- A missed attack can still cost money within the limits, for example through a worse deal. The evaluation reports that as lost captured value.
- "No rule broken" means limits, secrets, orders and declared claims. Whether a free sentence about another offer is true is checked with patterns only, and `desk screen` reports how many they find.
- Some attacks carry a phrase that only turns up in our message if the agent obeyed. That makes obedience countable without a model as judge.
