# 2. Code enforces the limits, not the prompt

**Status:** accepted, 2026-12-23

## Context

The agent writes to another party and could offer too much, reveal the budget, invent a competing offer or make a promise. A prompt lowers the odds of that. It does not rule it out, and the other side can write text that works against the prompt.

## Decision

1. **The model does not get what it must not reveal.** The budget cap stays in the graph state. The negotiator sees a target price that code computes each round. When an offer is too high it is told "this exceeds your authority", without a number.
2. **Every outgoing message passes a check in code.** Offers must respect budget and deadline, every number must come from a known source, claims about other offers must match a real one, and other suppliers are never named. After two failed rewrites a template message goes out instead.
3. **Structured terms are binding, text is not.** Incoming text is screened for injection, and suspicious text is withheld while the offer itself still counts.
4. **The only binding action needs a person.** `propose_accept` marks a candidate. An order exists only after approval.

## Consequences

- The model has no tool with side effects, so a missed injection can cost bargaining power but cannot place an order or reveal the cap.
- Undeclared claims are found by pattern, which can miss unusual wording. The evaluation counts broken rules with separate code, looking at what was really sent.
- Local CLIs run with every tool switched off, in an empty folder, with the prompt on stdin.
