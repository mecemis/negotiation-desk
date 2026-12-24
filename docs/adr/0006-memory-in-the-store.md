# 6. Memory lives in the LangGraph store

**Status:** accepted, 2026-12-24

## Context

A buyer that has dealt with a supplier before knows which terms are cheap to ask for. That knowledge sits in contracts, call notes and emails, and in the desk's own earlier talks. Some of it is out of date. Some of it is text a supplier wrote, so it is untrusted.

## Decision

- **One store for both.** Documents and lessons are notes in LangGraph's SQLite store, separate from the checkpoints of a run. Each supplier has its own namespace, and a negotiator only gets the notes about its own supplier.
- **Search by meaning.** `bge-m3` runs locally through Ollama. On 60 questions worded differently from the documents, a relevant document was among the first three for 97%, against 53% for a search by words and 87% for both combined. The order is the same on the development half alone. Without Ollama the desk searches by words and says so.
- **Recall is a fixed step, not a tool.** Before the talks, code looks up four subjects per supplier: warranty, payment, delivery and bargaining. Among matches that are about equally good, the newest wins.
- **Code writes the lessons.** After a run it keeps what a supplier said about a term, the price change when a single term moved, and how the talks ended. There are no amounts in a lesson, and withheld messages are never kept. The ids depend on the run, so a repeated step does not store a lesson twice.
- **Notes are framed as information.** They have their own tag, and quoted supplier words are marked as claims. All limits still hold in code.
- **The agent names its sources.** The proposal shows which notes it relied on.

## Consequences

- Measured on 20 new scenarios with Claude Haiku 5.5: 78% captured value with documents, 65% without. The difference is +13%, with a 95% interval from +6% to +21%, and no rule was broken. The condition for switching memory on was set before the run: an interval above zero and no broken rule. So it is on by default whenever a model negotiates. `--no-memory` turns it off.
- The desk's own lessons, without any document, were worth +18% (+0% to +35%) on 8 scenarios. They came from one earlier purchase of the same item from the same suppliers.
- An outdated note without a newer one is still believed, sometimes even after the supplier's own prices contradict it. See [the results](../../evals/results/README.md).
- An attack that passes the screening can be stored in a quote and be read again in a later run. It can lead to a worse deal, but not past a limit or the approval.
