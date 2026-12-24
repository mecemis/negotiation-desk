# Stage 3: Memory Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The desk looks up what it knows about a supplier before it negotiates, learns from every run, and we measure whether that helps.

**Architecture:** A `knowledge` package holds notes in LangGraph's SQLite store, one namespace per supplier. A `recall` node reads at most 4 notes per supplier before the first round, a `learn` node writes after the last one. Both are plain code. Two new evaluation arms play with documents and with the desk's own memory.

**Tech Stack:** Python 3.12, LangGraph 1.3 (`AsyncSqliteStore`), SQLite FTS5, `bge-m3` through Ollama for search by meaning.

**Spec:** `docs/superpowers/specs/2026-12-23-stage-3-memory-design.md`

## Global Constraints
- Code picks the supplier's notes. A note of one supplier never reaches the talks with another.
- At most 4 notes per supplier. Each has an id, a date and a kind.
- No model call for recall or learning. No new dependency.
- Notes are framed as outside text. Their numbers never count as known in the outbound check.
- Text withheld by the screening is never stored.
- Works without Ollama. CI uses no model.
- `dev`, `test` and `test2` stay byte-identical. Existing result files stay readable.
- Model runs need the user's approval for that run. Approved so far: 30 Haiku calls to write the documents.

## Review Focus
- A run that is resumed or finished twice must not store its lessons twice.
- A supplier with no notes, and an empty store.
- Ollama stops between storing and searching.
- An attack that got past the screening is stored as a note and tries to steer the next run.
- A run started before this stage is resumed after it.

### Task 1: Suppliers with a stable character
**Files:** `evals/pool.py`, `evals/scenarios.py`, `evals/data/{know_dev,know_test}.json`, `VERSION.json`.
**Produces:** `PoolSupplier(id, name, kind, cheap_warranty, cheap_credit, cheap_speed, shares)`, `pool(half) -> list[PoolSupplier]` (6 dev, 12 test, no shared names), splits `know_dev` (10) and `know_test` (20), `Scenario.earlier: Request | None = None`, an earlier purchase of the same item from the same suppliers.
- [ ] Every scenario draws 4 suppliers of its pool. A supplier's shares are the same in every scenario.
- [ ] Every pool supplier appears at least once in `know_test`. Both scenarios and earlier requests are solvable.
- [ ] Old split files are byte-identical. Version 5.

### Task 2: Documents
**Files:** `knowledge/notes.py`, `evals/write_documents.py`, `evals/data/documents.json`, `suppliers/data/documents.json`.
**Produces:** `Note(id, supplier_id, date, kind, text)`, `Document(Note)` with `topic`, `state: current | outdated | None`, `load_documents(half)`, `demo_documents()`.
- [ ] Code draws the facts: 120 documents for the test pool, 60 for the dev pool, 16 for the demo suppliers. 4 in 10 are beside the point. Two test suppliers and one dev supplier have none.
- [ ] A quarter of the suppliers with documents have one outdated fact: half are corrected by a later document, half are not.
- [ ] A fact is a share of the price ("about 14%"). The model writes the text, code accepts it only if it holds the supplier's name and that percentage and no other percentage. Rejected texts are written again, at most 30 calls in all.
- [ ] Tests check the frozen files: counts, unique ids, percentages against the pool, outdated ones contradict it.

### Task 3: Search, measured on its own
**Files:** `knowledge/search.py`, `knowledge/store.py`, `evals/retrieval.py`, `cli.py`.
**Produces:** `rank_by_words(query, notes)`, `Memory.search(supplier_id, query, limit)`, `Memory.add(notes)`, modes `words`, `meaning`, `both` (reciprocal rank fusion), `desk retrieval`.
- [ ] About 60 questions with known documents, hit in the first 3 and mean reciprocal rank per mode. Free, local.
- [ ] Without Ollama, `words` works and the others give a clear message.
- [ ] The simplest mode within 5 points of the best becomes the default.

### Task 4: Recall
**Files:** `graph/{state,main,coordinator}.py`, `agents/{policy,llm_agent}.py`, `domain/{models,text}.py`, `llm/prompts/negotiator.md`, `report.py`.
**Produces:** `Deps.memory: Memory | None = None`, `SupplierView.notes: list[Note]`, `NegotiatorAction.sources: list[str]`, state channel `notes`.
- [ ] One search per topic (warranty, payment, delivery, bargaining), merged, newest first, at most 4.
- [ ] Notes are framed and cannot close their frame. The prompt says that notes may be out of date and that newer ones win.
- [ ] Sources that were not given are dropped. The proposal lists the used ones with date and kind.
- [ ] Without memory the prompt for the model is the same as before, except for the static rules.

### Task 5: Learn
**Files:** `knowledge/lessons.py`, `graph/main.py`.
**Produces:** `lessons(run_id, date, tracks, order) -> list[Note]`.
- [ ] Per supplier: what it answered (sentences without money), how its price moved when exactly one term changed (in percent), and how the talks ended.
- [ ] Withheld text is never stored. Same run, same ids, so a second write changes nothing.
- [ ] A hostile supplier in run 1 leaves nothing of a withheld attack in run 2.

### Task 6: CLI
**Files:** `runs.py`, `cli.py`, `doctor.py`.
- [ ] `desk run --memory/--no-memory`, off until measured. `desk notes SUPPLIER` shows what the desk knows. `doctor` names the embedding model.

### Task 7: Evaluation arms
**Files:** `evals/{harness,runner,metrics}.py`.
- [ ] `agent_docs` plays with the documents of its half. `agent_memory` first plays `Scenario.earlier` with an empty memory, then the scenario with what it learned. Calls of both runs count against the limit, the record holds the second.
- [ ] Effects "documents" and "own memory" against `agent_no_strategy`, paired. `RunRecord.outdated: bool` marks scenarios with a misleading document, the table shows both groups.

### Task 8: Documentation
- [ ] README, ADR 6, architecture picture.

### Task 9: Tune on dev (needs approval), whole-branch review

### Task 10: Final measurement (needs approval, once)
- [ ] `know_test`: `agent_no_strategy` and `agent_docs` on 20, `agent_memory` on the first 8. About 1,300 Haiku calls.
- [ ] On by default only if the 95% interval of the documents effect is above zero and no rule was broken.
