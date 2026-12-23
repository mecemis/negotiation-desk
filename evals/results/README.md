# Results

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
