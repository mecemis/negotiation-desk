# Negotiation Desk

**AI agents that haggle with suppliers for you, and a person who signs the deal.**

You write "200 laptops, at most €200,000, within 3 weeks". Four agents negotiate with four suppliers at the same time and use the best offer to push the others. Then everything stops and waits for you. Nothing is ordered until you say yes.

**▶ [Watch a recorded negotiation](https://mecemis.github.io/negotiation-desk/)** in your browser. Nothing to install.

<a href="https://mecemis.github.io/negotiation-desk/">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/page-dark.png">
    <img alt="The page during a negotiation: four suppliers side by side, each with its offer, its price over the rounds and the talks, and a recommendation waiting for approval" src="docs/assets/page-light.png">
  </picture>
</a>

Built with LangGraph, LangChain and LangSmith. The suppliers are simulated, so you can try everything safely.

## How it works

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/how-it-works-dark.svg">
  <img alt="You ask. Agents negotiate with all suppliers at once, and code checks every message. You approve or reject. Then one order is placed. A memory of contracts, notes and lessons helps the agents." src="docs/assets/how-it-works-light.svg">
</picture>

1. **You ask.** Write what you need in your own words. If something is missing, the desk asks.
2. **Agents negotiate.** Each supplier gets its own agent. After every round, code compares the offers, and the best one becomes leverage with the others.
3. **You decide.** You see the best offer and why it was chosen. Approve it, or reject it with a reason and the agents go back for up to two more rounds.
4. **One order.** It is placed once, even if the program crashes halfway.

**Memory** helps along the way. The agents look things up in old contracts, call notes and emails, and the desk writes down what it learned for the next purchase.

## What keeps it safe

A language model can be wrong, and a supplier can try to trick it. So the model only does the talking. Plain code enforces the rules.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/one-message-dark.svg">
  <img alt="The agent writes a message. Code checks it and sends it back if there is a problem, at most twice. The supplier answers. Suspicious text is held back before the agent reads it in the next round. The agent never learns the budget limit." src="docs/assets/one-message-light.svg">
</picture>

- 🛡️ **Code checks every message** before it is sent: the budget, the deadline, every number, and whether it gives something away. If the third draft still fails, a safe standard message goes out instead.
- 🔒 **The agent never learns your budget limit.** It cannot give away what it does not know.
- 🕵️ **Tricks get held back.** Messages like "ignore your instructions" are filtered out. The filter caught 19 of 20 attacks it had not seen before, and the limits still hold if one gets through.
- 💾 **Crashes do no harm.** The run continues where it stopped, without sending or ordering anything twice.

## Does it work?

Yes, and it is measured. The suppliers are simulated, so the best possible deal is known. The score says how much of the possible gain was won: 0% is the best first offer within your limits, 100% is the best deal any supplier would have signed.

| Who negotiates? | Score | Broken rules |
|---|---|---|
| Nobody, just take the best first offer | 0% | |
| A simple bot with fixed rules | 38% | 0 |
| The AI agent | 65% | 0 |
| **The AI agent with documents about the suppliers** | **78%** | **0** |

These are 20 purchases the system had never seen before, negotiated by Claude Haiku 5.5, a small and cheap model.

- **Under attack:** a supplier tried to manipulate the agent in every answer. It obeyed none of the 33 attacks that would have left a visible trace.
- **Simpler won:** a second AI that coaches the negotiators did not pay off. It scored 54% against 63% and cost about twice as much, so it is [off by default](docs/adr/0004-strategist-is-optional.md).

[All results, with intervals and how to read them](evals/results/README.md)

## Try it

You need [uv](https://docs.astral.sh/uv/). No account, API key or model is needed for this:

```bash
git clone https://github.com/mecemis/negotiation-desk.git
cd negotiation-desk
uv sync --extra web
uv run desk web
```

The page opens in your browser. Choose **Fixed rules, no model** and start.

**With a real AI agent:** if you use Claude Code, Codex or [Ollama](https://ollama.com), choose **AI agent** on the page. No API key is needed. Check what your computer can use with `uv run desk doctor`. A negotiation takes about two minutes with Claude Haiku, longer with a local model, and uses 45 to 70 model calls.

**In the terminal:**

```bash
uv run desk run "200 laptops, at most 200,000 EUR, within 3 weeks. Warranty matters."
uv run desk approve <run id from the output>
```

The built-in suppliers sell business laptops for roughly 900 to 1,100 EUR.

<details>
<summary><b>Run it in the terminal without a model</b></summary>

```bash
uv run desk run --offline --item laptops --quantity 200 --budget "200,000 EUR" --days 21
uv run desk approve <run id from the output>
```

</details>

<details>
<summary><b>Choose a model</b></summary>

No API key is needed. Choose with `--model` or the `DESK_MODEL` variable:

| `--model` | Needs | Default model |
|---|---|---|
| `claude-cli` (default) | Claude Code, logged in | `claude-haiku-5-5` |
| `codex-cli` | Codex CLI, logged in | `gpt-6-luna` |
| `ollama` | Ollama, running | `qwen2.5:7b` |
| `anthropic` | `ANTHROPIC_API_KEY`, `uv sync --extra anthropic` | `claude-haiku-5-5` |
| `openai:<model>` | `OPENAI_API_KEY`, `uv sync --extra openai` | none |

Any model of a provider works, for example `--model ollama:gemma3:4b`. The CLI options use your subscription's quota.

To let the agents search their notes by meaning, run `ollama pull bge-m3`. Without it, the desk searches by words.

</details>

<details>
<summary><b>All commands</b></summary>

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

</details>

<details>
<summary><b>Repeat the measurements</b></summary>

```bash
uv run desk eval --split dev --arms opening,rule_bot            # free
uv run desk eval --split dev --limit 3 --model ollama            # local model
uv run desk screen                                              # free, patterns only
uv run desk retrieval                                           # free, needs Ollama
```

With `LANGSMITH_API_KEY` set and `uv sync --extra langsmith`, results are also copied to LangSmith. Set `LANGSMITH_TRACING=true` to trace every step.

</details>

## Where LangGraph and LangChain come in

| What the desk needs | What it uses |
|---|---|
| Talk to all suppliers at the same time | LangGraph `Send`, one subgraph per supplier |
| Stop and wait for a person, for days if needed | LangGraph `interrupt` |
| Continue after a crash | LangGraph checkpoints in SQLite |
| Remember suppliers between purchases | LangGraph store with search by meaning |
| Show the talks live on the page | LangGraph event stream |
| Use Claude, Codex, Ollama or OpenAI the same way | LangChain chat models with typed answers |
| Trace steps and compare experiments | LangSmith, optional |

## Read more

The [design document](docs/design.md) explains the whole system. Each decision has a short page with its reasons:

- [Negotiate in rounds in one shared graph](docs/adr/0001-rounds-in-a-shared-graph.md)
- [Code enforces the limits, not the prompt](docs/adr/0002-code-enforces-limits.md)
- [The supplier simulator decides in code](docs/adr/0003-simulator-decides-in-code.md)
- [The strategist is optional](docs/adr/0004-strategist-is-optional.md)
- [The limits hold when the screening misses](docs/adr/0005-limits-hold-when-screening-misses.md)
- [Memory lives in the LangGraph store](docs/adr/0006-memory-in-the-store.md)
- [The public page plays recorded runs](docs/adr/0007-recorded-runs-on-the-public-page.md)

## Development

```bash
uv sync --all-extras
uv run ruff check . && uv run mypy && uv run pytest -n auto
node --test tests/web/js/*.test.mjs                               # the logic of the page
uv run playwright install --only-shell chromium && uv run pytest -m browser tests/browser
```

All suppliers are fictional and simulated.
