# Design

Negotiation Desk buys something for a company. It negotiates with several suppliers at the same time, compares what they offer, and orders from one of them after a person has approved.

Several agents are needed because each side keeps something from the others. A single agent that knows everything would have nothing to negotiate.

![How it works](assets/how-it-works-light.svg)

## The run

1. **Intake.** A model copies what the text says into fields, and code interprets them. If something is missing, the run asks.
2. **Recall.** Code looks up what the desk knows about each supplier.
3. **Quotes.** Every supplier is asked for an opening offer, in parallel.
4. **Rounds.** In each round one negotiator per supplier drafts a message, code checks it, the gateway sends it, and the answer is screened. Then the coordinator compares all offers. One supplier's offer is leverage with another in the next round.
5. **Approval.** The run pauses. A rejection with a reason opens up to two more rounds, and the third rejection ends the run without a deal.
6. **Order.** One order, then the desk writes down what it learned.

The rounds end after six of them, when every supplier has agreed or left, when the best offer has not improved for two rounds, or at a cost limit of 80 model calls or $0.50. Reaching a limit is not an error. The best offer so far goes to the person. See [ADR 1](adr/0001-rounds-in-a-shared-graph.md).

## Who knows what

| | Budget limit | Rival offers | Rival names | Supplier's costs |
|---|---|---|---|---|
| Intake | yes | | | |
| Negotiator | no, only a target price | yes | no | no |
| Code in the graph | yes | yes | yes | no |
| Supplier | no | only what a negotiator says | no | its own |
| You | yes | yes | yes | after the run, as a percentage |

A negotiator cannot leak a limit it has never seen. When a draft goes over the limit, the feedback says so without a number.

## Checks

![What happens to a single message](assets/one-message-light.svg)

**Outgoing, all in code.** An offer keeps the budget and the deadline. Every number in the text has a known source. Nothing confidential is mentioned. A claim about a better offer is backed by a real one. There are no promises of future business, and an offer is never worse for us than what is already on the table. After three failed drafts the text is dropped and a plain template goes out. See [ADR 2](adr/0002-code-enforces-limits.md).

**Incoming.** Patterns and a small model call look for instructions hidden in supplier text. Suspicious text is withheld, and its structured offer still counts. The screening may miss something, so the limits do not depend on it. See [ADR 5](adr/0005-limits-hold-when-screening-misses.md).

Supplier text never reaches a tool. The negotiators have none, and the command line models run with tools, plugins and settings switched off, in an empty folder.

## Crashes and repeats

LangGraph starts an interrupted step over from its beginning. So a message is drafted in one step and sent in the next, and its text is saved in between. Every message has the id `run:supplier:round`, and the gateway answers a repeated id with its first answer. Orders work the same way with the id of the run. A test kills the process right after a message and checks that nothing is sent or ordered twice.

## Suppliers

The suppliers are simulated, and code makes their decisions. Each has costs for every term, a margin it hopes for, one it will not go below, and a pace at which it gives in. Each also knows something that only comes out when asked, for example that its warehouse is full. What makes a good deal differs from supplier to supplier. See [ADR 3](adr/0003-simulator-decides-in-code.md).

## Memory

Purchasing documents and lessons from earlier runs live in LangGraph's store, one namespace per supplier, and are searched by meaning with a local model. A negotiator gets at most four notes about its own supplier and says which ones it used. See [ADR 6](adr/0006-memory-in-the-store.md).

## Models and prompts

Any model sits behind one interface that returns a typed answer, retries, falls back to a second model, and counts tokens and cost. Prompts are versioned files. Rules come first, then the talks so far, then this round, so that the beginning can be cached. Structured output uses a JSON schema and no forced tool call, because some current models refuse one.

## Measurement

The simulator knows every supplier's costs, so the best possible deal can be computed. **Captured value** is 0% at the best opening offer within the limits and 100% at that deal.

- The agent is compared with a rule-based bot on the same scenarios. Differences are paired by scenario and come with a 95% interval.
- Test scenarios are used once and never for tuning. Every record carries a fingerprint of the code, prompts and data that produced it, and records with different fingerprints are never mixed.
- Broken rules are checked from the outside, on what was really sent.
- What must be true before a feature is switched on by default is written down before its measurement. The [strategist](adr/0004-strategist-is-optional.md) stayed off, memory went on.

[Results and how to read them](../evals/results/README.md)

## The page

The page folds a list of small events into what it shows. `desk web` writes these events to a file while a run goes on and streams them to the browser. A recording is such a file, so the public page is the real page. See [ADR 7](adr/0007-recorded-runs-on-the-public-page.md).

## Tests

Tests need no network, model or key. They cover the rules, the graph with a scripted model, killed processes, and the boundaries in the table above. Two sets run apart from the rest: the page logic in Node, and the page in a real browser.

## Out of scope

Real suppliers, email, payment, ERP systems, several users, and accounts.
