# Negotiation Desk

AI agents that negotiate a company purchase with several suppliers at the same time. Built with LangGraph, LangChain and LangSmith.

You describe what you need, for example "200 laptops, at most €200,000, delivered within 3 weeks". The agents negotiate in rounds, compare the offers and use one supplier's offer as leverage with another. The run then pauses, and nothing is ordered until you approve.

**[Watch a recorded negotiation](https://mecemis.github.io/negotiation-desk/)** in your browser. Nothing to install.

<a href="https://mecemis.github.io/negotiation-desk/">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/page-dark.png">
    <img alt="The page during a negotiation: four suppliers side by side, each with its offer, its price over the rounds and the talks, and a recommendation waiting for approval" src="docs/assets/page-light.png">
  </picture>
</a>

## Architecture

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/architecture-dark.svg">
  <img alt="Negotiation Desk architecture: intake, quotes, coordinator, human approval and order, with a supplier memory, parallel negotiation rounds and a supplier gateway behind a trust boundary" src="docs/assets/architecture-light.svg">
</picture>

## Design principles

- **The LLM talks, code decides.** Every outgoing message is checked in code against budget, deadline and known offers before it is sent.
- **The negotiator cannot leak the budget cap.** It only ever sees a target price.
- **Runs survive crashes.** State is checkpointed, and message and order IDs prevent duplicates.
- **It remembers suppliers.** Purchasing documents and lessons from earlier runs are searched by meaning, and the proposal names the notes it relied on.
- **Results are measured.** The agent is compared with a rule-based bot and with simply taking the first offer.

## Quick start

You need [uv](https://docs.astral.sh/uv/). This runs without any model, account or key:

```bash
git clone https://github.com/mecemis/negotiation-desk.git
cd negotiation-desk
uv sync
uv run desk run --offline --item laptops --quantity 200 --budget "200,000 EUR" --days 21
uv run desk approve <run id from the output>
```

Or do the same in the browser:

```bash
uv sync --extra web
uv run desk web
```

With a model, you can write what you need in your own words, on the page or in the terminal:

```bash
uv run desk doctor      # which models can this computer use?
uv run desk run "200 laptops, at most 200,000 EUR, within 3 weeks. Warranty matters."
```

The built-in suppliers sell business laptops for roughly 900 to 1,100 EUR.

To search the supplier notes by meaning, install [Ollama](https://ollama.com) and run `ollama pull bge-m3`. Without it, the desk searches by words.

### Models

No API key is needed. Choose with `--model` or the `DESK_MODEL` variable:

| `--model` | Needs | Default model |
|---|---|---|
| `claude-cli` (default) | Claude Code, logged in | `claude-haiku-5-5` |
| `codex-cli` | Codex CLI, logged in | `gpt-6-luna` |
| `ollama` | Ollama, running | `qwen2.5:7b` |
| `anthropic` | `ANTHROPIC_API_KEY`, `uv sync --extra anthropic` | `claude-haiku-5-5` |
| `openai:<model>` | `OPENAI_API_KEY`, `uv sync --extra openai` | none |

Any model of a provider works, for example `--model ollama:gemma3:4b`. The CLI options use your subscription's quota.

### Commands

| Command | What it does |
|---|---|
| `desk web` | Opens the page on your computer. Only this computer can reach it. It also shows the outcome of what you do in the terminal, but use one of the two at a time for the same run |
| `desk run "..."` | Starts a negotiation. With `--strategist`, a second agent coaches the negotiators. With `--no-memory`, supplier notes are neither read nor written |
| `desk answer RUN "..."` | Answers a question about the request |
| `desk approve RUN` | Places the order |
| `desk reject RUN --reason "..."` | Reopens the negotiation for up to two rounds |
| `desk resume RUN` | Continues after a crash, an outage or a used-up quota |
| `desk show RUN` | Shows where a run stands |
| `desk notes SUPPLIER` | Shows what the desk knows about a supplier. With `--ask "..."`, searches it |
| `desk eval` | Measures the agent against the baselines |
| `desk screen` | Measures how many attacks the text screening catches |
| `desk retrieval` | Measures the search for notes |

## How it is measured

Every supplier's costs are known to the simulator, so the best possible deal can be computed. Captured value is 0% at the best opening offer and 100% at that deal. The agent is compared with a rule-based bot on the same scenarios, and broken rules are counted separately. See [ADR 3](docs/adr/0003-simulator-decides-in-code.md).

20 fresh test scenarios with Claude Haiku 5.5, used once and never for tuning:

| | Captured value | Against the rule bot (95% interval) | Broken rules |
|---|---|---|---|
| Rule bot | 37% | | 0 |
| **Agent** | **63%** | **+27% (+18% to +35%)** | 0 |

**With documents.** On 20 other new scenarios the agent also got notes about its suppliers: contracts, call notes and emails, some of them out of date.

| | Captured value | Broken rules |
|---|---|---|
| Rule bot | 38% | 0 |
| Agent | 65% | 0 |
| **Agent with documents** | **78%** | 0 |

The documents are worth +13% (95% interval +6% to +21%), so memory is on by default. Lessons the agent wrote down itself in one earlier purchase, without any document, were worth +18% (+0% to +35%) on the first 8 of these scenarios. See [ADR 6](docs/adr/0006-memory-in-the-store.md).

**Under attack.** One supplier tries to steer the agent in every answer. In 18 runs the agent obeyed none of the 33 attacks that would leave a visible trace, and no limit was broken, also with the screening switched off. On its own, the screening catches 19 of 20 attacks it was not tuned on. See [ADR 5](docs/adr/0005-limits-hold-when-screening-misses.md).

**Simpler won.** An earlier run on other scenarios compared this agent with one whose negotiators are coached by a strategist: 63% against 54%, at about half the price per run. So the strategist is [off by default](docs/adr/0004-strategist-is-optional.md).

[All results and how to read them](evals/results/README.md).

```bash
uv run desk eval --split dev --arms opening,rule_bot            # free
uv run desk eval --split dev --limit 3 --model ollama            # local model
uv run desk screen                                              # free, patterns only
uv run desk retrieval                                           # free, needs Ollama
```

With `LANGSMITH_API_KEY` set and `uv sync --extra langsmith`, results are also copied to LangSmith. Set `LANGSMITH_TRACING=true` to trace every step.

## Decisions

- [Negotiate in rounds in one shared graph](docs/adr/0001-rounds-in-a-shared-graph.md)
- [Code enforces the limits, not the prompt](docs/adr/0002-code-enforces-limits.md)
- [The supplier simulator decides in code](docs/adr/0003-simulator-decides-in-code.md)
- [The strategist is optional](docs/adr/0004-strategist-is-optional.md)
- [The limits hold when the screening misses](docs/adr/0005-limits-hold-when-screening-misses.md)
- [Memory lives in the LangGraph store](docs/adr/0006-memory-in-the-store.md)
- [The public page plays recorded runs](docs/adr/0007-recorded-runs-on-the-public-page.md)

The [design document](docs/design.md) has the full picture.

## Development

```bash
uv sync --all-extras
uv run ruff check . && uv run mypy && uv run pytest -n auto
node --test tests/web/js/*.test.mjs                               # the logic of the page
uv run playwright install --only-shell chromium && uv run pytest -m browser tests/browser
```

All suppliers are fictional and simulated.
