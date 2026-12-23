# Negotiation Desk

AI agents that negotiate a company purchase with several suppliers at the same time. Built with LangGraph, LangChain and LangSmith.

You describe what you need, for example "200 laptops, at most €200,000, delivered within 3 weeks". The agents negotiate in rounds, compare the offers and use one supplier's offer as leverage with another. The run then pauses, and nothing is ordered until you approve.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/architecture-dark.svg">
  <img alt="Negotiation Desk architecture: intake, quotes, coordinator, human approval and order, with parallel negotiation rounds and a supplier gateway behind a trust boundary" src="docs/assets/architecture-light.svg">
</picture>

## Design principles

- **The LLM talks, code decides.** Every outgoing message is checked in code against budget, deadline and known offers before it is sent.
- **The negotiator cannot leak the budget cap.** It only ever sees a target price.
- **Runs survive crashes.** State is checkpointed, and message and order IDs prevent duplicates.
- **Results are measured.** The agent is compared with a rule-based bot and with simply taking the first offer.

## Status

Stage 1 is in progress. No API key is needed: it can run on your local Claude Code or Codex login, on Ollama, or on an API key if you prefer. See the [design document](docs/superpowers/specs/2026-12-23-negotiation-desk-design.md) (in Turkish for now).

All suppliers are fictional and simulated.
