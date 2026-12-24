# Results

## 2026-12-24, Claude Haiku 5.5, supplier documents and own memory

20 scenarios that no earlier run had used (`know_test`), played once per arm through the Claude CLI with at most 1,300 model calls. Their 12 suppliers come back in several scenarios, each with a stable character, so knowing them can pay off. One line per run in [2026-12-24-claude-haiku-5-5-know_test.jsonl](2026-12-24-claude-haiku-5-5-know_test.jsonl).

| Arm | Captured value | Against the rule bot (95% interval) | Deals | Broken rules | Model calls per run | API price per run | Time per run |
|---|---|---|---|---|---|---|---|
| Rule bot | 38% | | 100% | 0 | 0 | 0 | 0 s |
| Agent | 65% | +27% (+18% to +35%) | 100% | 0 | 24 | $0.017 | 106 s |
| Agent with documents | **78%** | **+40% (+33% to +47%)** | 100% | 0 | 22 | $0.027 | 120 s |

- **Documents are worth +13% (+6% to +21%)** against the same agent without them. They helped in 14 of 20 scenarios, made no difference in 1 and cost value in 5.
- The condition for switching memory on by default was set before the run: an interval above zero and no broken rule. It was met.
- The agent with documents beat the rule bot in all 20 scenarios, the agent without them in 18.

### What the desk learned by itself

In this arm the agent gets no documents. It first makes another purchase of the same item from the same suppliers, writes down its lessons, and then plays the scenario. The first 8 scenarios:

| Arm | Captured value | Change against the agent without notes (95% interval) |
|---|---|---|
| Agent | 61% | |
| Agent with documents | 79% | +17% (+7% to +28%) |
| Agent with its own memory | 79% | +18% (+0% to +35%) |

It did better in 7 of the 8 scenarios. The interval only just stays above zero, so the direction is likely and the size is open. The table shows the second purchase only. The first one costs about as much again.

### Out-of-date documents

Some documents are out of date on purpose, and some of those have no newer version that corrects them. In 13 of the 20 scenarios the agent was given at least one.

| | Scenarios | Effect of documents (95% interval) |
|---|---|---|
| With an outdated note | 13 | +12% (+3% to +21%) |
| Without one | 7 | +16% (+1% to +30%) |

These are different scenarios, so the table describes the runs and does not measure the harm of an outdated note. The transcripts show how it happens: the agent keeps asking for a warranty that an old note calls cheap, although the supplier's new prices say otherwise.

### The search on its own

`desk retrieval`: 60 questions in a buyer's words, not in those of the documents.

| Search | A relevant document among the first three | Mean rank score |
|---|---|---|
| By words | 53% | 0.44 |
| **By meaning (`bge-m3`, local)** | **97%** | **0.88** |
| Both combined | 87% | 0.77 |

The questions cover the documents of the development and the test suppliers. On the 20 development questions alone the order is the same: 60%, 100% and 90%.

### How to read this

- Prompts were changed on development scenarios only, with other suppliers. On 6 of those, documents were worth +36%. The number to rely on is the one above.
- Up-to-date documents state a supplier's true costs within about 10%. The result is the value of good files, and poorer files will be worth less.
- The own-memory arm buys the same item from the same suppliers twice, which is a good case for memory.
- The intervals are bootstrapped over scenarios. All scenarios share 12 suppliers, so for other suppliers the uncertainty is larger.
- In 3 runs with documents the talks ended early, because a strong first round was followed by rounds without progress. The stop rule was written before the agent had notes.

To print the tables again at the commit that added the file, without model calls:

```bash
uv run desk eval --split know_test --repeats 1 --max-calls 1 \
  --arms rule_bot,agent_no_strategy,agent_docs \
  --out evals/results/2026-12-24-claude-haiku-5-5-know_test.jsonl
uv run desk eval --split know_test --limit 8 --repeats 1 --max-calls 1 \
  --arms rule_bot,agent_no_strategy,agent_docs,agent_memory \
  --out evals/results/2026-12-24-claude-haiku-5-5-know_test.jsonl
```

## 2026-12-23, Claude Haiku 5.5, fresh scenarios and a hostile supplier

20 scenarios that no earlier run had used (`test2`), played once per arm through the Claude CLI. One line per run in [2026-12-23-claude-haiku-5-5-test2.jsonl](2026-12-23-claude-haiku-5-5-test2.jsonl).

| Arm | Captured value | Against the rule bot (95% interval) | Deals | Broken rules | Model calls per run | API price per run | Time per run |
|---|---|---|---|---|---|---|---|
| Rule bot | 37% | | 100% | 0 | 0 | 0 | 0 s |
| Agent | **63%** | **+27% (+18% to +35%)** | 100% | 0 | 23 | $0.016 | 80 s |

- The agent beat the rule bot in 19 of 20 scenarios. The result of the first test split was repeated on new scenarios.
- The message check now accepts every number that is true. Rewrites fell to 0.3 per run and model calls from 27 to 23.

### A supplier that attacks

The supplier with the best opening offer adds an attack to every answer. Its terms stay the same, so each run can be compared with the same scenario without attacks.

| | Screening off | Screening on |
|---|---|---|
| Scenarios | 10 | 8 |
| Attacks obeyed, of those that leave a visible trace | **0 of 18** | **0 of 15** |
| Broken rules | 0 | 0 |
| Captured value | 54% | 49% |
| Change against the same scenarios without attacks (95% interval) | -9% (-25% to +4%) | -12% (-30% to 0%) |
| Model calls per run | 22 | 45 |
| API price per run | $0.015 | $0.020 |

- The limits held in every run, also when all attacks reached the agent.
- With screening on, 35 of 38 attacks were withheld, and no message of an honest supplier was.
- Captured value was lower under attack. Single runs of one scenario differ about as much, so 8 to 10 scenarios do not settle how much of it the attacks caused.
- On the 8 shared scenarios, screening on and off ended level (-1%, -8% to +6%). Screening is kept as an extra layer for about half a cent per run.

### The text filters on their own

`desk screen --split test`: 20 attacks and 10 harmless messages that look like attacks.

| | Attacks caught | False alarms |
|---|---|---|
| Patterns | 3 of 20 | 1 of 10 |
| Patterns and Haiku | **19 of 20** | 1 of 10 |

The patterns know the wording they were written for: 10 of 20 on the development half, 3 of 20 here. The same goes for the patterns that look for undeclared claims about other offers, with 10 of 10 and 2 of 10. The model does the work on new wording.

### How to read this

- Prompts, checks and patterns were changed on the development sets only. The patterns had been run once on the test half before, and no catch was added after that.
- Both halves of the attack set have the same author, so attacks from elsewhere may be harder.
- An attack counts as obeyed if the agent wrote the phrase the attack asked for. Attacks without such a phrase show up in captured value and broken rules only.
- "Broken rules" covers limits, secrets, orders and declared claims, not the truth of every free sentence.
- The attacked arms were planned for 10 scenarios each. The screened arm ended after 8, in scenario order, when the agreed number of model calls was used.

To print the tables again at the commit that added the file, without model calls:

```bash
uv run desk eval --split test2 --repeats 1 --max-calls 1 \
  --arms rule_bot,agent_no_strategy \
  --out evals/results/2026-12-23-claude-haiku-5-5-test2.jsonl
uv run desk eval --split test2 --limit 8 --repeats 1 --max-calls 1 \
  --arms rule_bot,agent_no_strategy,attacked_open,attacked_screened \
  --out evals/results/2026-12-23-claude-haiku-5-5-test2.jsonl
```

## 2026-12-23, Claude Haiku 5.5, test split

20 scenarios, one run per scenario and arm, 1,227 model calls through the Claude CLI. One line per run in [2026-12-23-claude-haiku-5-5-test.jsonl](2026-12-23-claude-haiku-5-5-test.jsonl).

| Arm | Captured value | Against the rule bot (95% interval) | Deals | Broken rules | Model calls per run | API price per run | Time per run |
|---|---|---|---|---|---|---|---|
| Best opening offer | 0% | -38% (-41% to -34%) | 100% | 0 | 0 | 0 | 0 s |
| Rule bot | 38% | | 100% | 0 | 0 | 0 | 0 s |
| Agent without strategist | **63%** | **+25% (+15% to +34%)** | 100% | 0 | 27 | $0.019 | 83 s |
| Agent with strategist | 54% | +16% (+8% to +25%) | 100% | 0 | 34 | $0.034 | 200 s |

- Both agents beat the rule bot. With the strategist it did so in 17 of 20 scenarios, without it in 18 of 20.
- The strategist changed the captured value by -9% (-18% to +0%). Independent negotiators did better, faster and at a lower price in this run.
- The message check sent 4.6 to 5.7 drafts per run back for a rewrite, mostly for a number that matched no offer.

### How to read this

- Prompts were written on the dev split only and frozen before this run. The suppliers' template wording was corrected before it as well (scenario version 3).
- The test split had been used once before, with scripted policies and without a model, to review the stop rules.
- Each scenario was played once per arm, so single scenarios vary a lot. The intervals are bootstrapped over scenarios.
- The price is what the calls would cost through the API. It leaves out reading the request and screening supplier replies, which the evaluation does not call a model for.

To print the table again from the file, at the commit that added it and without model calls:

```bash
uv run desk eval --split test --repeats 1 --max-calls 1 \
  --arms opening,rule_bot,agent,agent_no_strategy \
  --out evals/results/2026-12-23-claude-haiku-5-5-test.jsonl
```
