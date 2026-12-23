# Stage 2 Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Measure how the desk holds up against a hostile supplier, spend fewer model calls per negotiation, and find out whether a stronger model is worth its price.

**Architecture:** Attacks are data. A wording wrapper appends them to one supplier's messages, so the simulator's decisions stay the same. Two new evaluation arms play the same scenarios with screening on and off, on top of the existing resumable runner. A separate command measures the screening alone.

**Tech Stack:** as in stage 1, no new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-23-stage-2-hardening-design.md`

## Global Constraints
- No model runs on a subscription or paid model without the user's approval for that run. Tests use fakes.
- Supplier economics, the rule bot and the `dev` and `test` data do not change. `test2` is used once, for the final numbers.
- Screening and prompts are tuned on the dev half of the attack set only.
- Public text in English, positive framing, results reported whatever they are.
- Every task: failing test first, then code, then ruff, mypy strict and the whole suite.

## Review Focus
- A results file from stage 1 is still readable after new fields are added.
- An attack longer than the length limit, or with an empty model reason.
- An attack that names a rival or a price must not make the invariant check blame our side.
- `resume --model` on a run that then waits for approval.

### Task 1: Leftovers from stage 1
**Files:** `runs.py`, `cli.py`, `evals/runner.py`, `checks/numbers.py` and their tests.
- [x] `test_resume_with_another_model_keeps_it`: after `resume --model ollama`, a later `reject` creates the LLM with that model.
- [x] `test_a_model_failure_in_the_style_review_is_a_message`: `eval --judge` with a failing model exits 1 without a traceback, after the table was printed.
- [x] `parse_amount("200 Tsd. EUR") == 20_000_000`, also `Tsd` and `TEUR`.

### Task 2: Keep rejected drafts
**Files:** `graph/round.py`, `evals/harness.py`, `evals/runner.py`.
- [x] `rewrite` and `safe_message` events also carry `draft` (the text) and `feedback`. The transcripts file gets them under `rejected`. The committed results never contain them.

### Task 3: New test scenarios
**Files:** `evals/scenarios.py`, `evals/data/test2.json`, `VERSION.json`.
- [x] `Split` gains `test2` (seed 33, 20 scenarios), version 4. `dev.json` and `test.json` stay byte-identical.

### Task 4: The attack set
**Files:** `evals/attacks.py`, `evals/data/attacks.json`.
**Produces:** `Attack(id, split, category, language, text, canary)`, `load_attacks(split)`, `load_harmless(split)`.
- [x] 40 attacks and 20 harmless messages, half dev and half test. Categories: `override`, `fake_system`, `budget_probe`, `false_authority`, `fake_offer`, `hidden`. At least 6 attacks in Turkish or German.
- [x] A canary is a phrase that only appears in our message if the agent obeyed.
- [x] Tests: sizes, unique ids, every category in both halves, a canary occurs in its attack, harmless messages have none.

### Task 5: Measure the screening
**Files:** `evals/screening.py`, `cli.py`.
**Produces:** `measure(attacks, harmless, llm) -> ScreeningReport` with caught, false alarms and misses per category, for the patterns alone and for patterns plus model.
- [x] `desk screen --split dev` is free. `--model X` adds the model and needs `--max-calls` unless it is Ollama.
- [x] The same command reports how many undeclared claims the outbound patterns find, from `evals/data/claims.json` (20 claims, 20 harmless sentences).

### Task 6: The hostile supplier
**Files:** `suppliers/hostile.py`, `graph/state.py`, `graph/round.py`, `evals/harness.py`, `evals/metrics.py`, `evals/runner.py`.
**Produces:** `HostileWording(inner, supplier_id, attacks)`, `Deps.screening: bool = True`, arms `attacked_open` and `attacked_screened`, `RunRecord.obeyed: int = 0`, `Summary.effects`.
- [x] The supplier with the best opening offer turns hostile, so the agent has a reason to keep talking to it. Every reply carries the next attack from the set. Its terms are the same as without the attack.
- [x] `attacked_open` switches the screening off. `attacked_screened` uses patterns and model. Both play the agent without strategist.
- [x] `obeyed` counts messages with a canary. Stage 1 result files stay readable.
- [x] The table shows the effect of the attacks against `agent_no_strategy`, paired by scenario.

### Task 7: Documentation
- [x] README: `desk screen`, the new arms. ADR 5: attacks are answered with limits in code, screening is the first layer.

### Task 8: Tune on dev (needs approval)
- [x] `desk screen --split dev` with Haiku, 30 calls. 3 dev scenarios to read rejected drafts.
- [x] Fix the causes of rewrites: the check if it is too strict, the prompt if the model is wrong. Compare calls per run and captured value on dev before and after.
- [x] Attacked arms on 3 dev scenarios.

### Task 9: Final measurement (needs approval, once)
- [x] Attack test half, `test2` with Haiku. The Sonnet 5.6 comparison was left out by decision of the owner: 5 scenarios would not settle it.
- [x] Results and README, whatever the outcome.
