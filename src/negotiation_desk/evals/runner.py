"""Runs the evaluation. It can stop at any time and continue later from the results file."""

import asyncio
import json
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path
from statistics import fmean
from tempfile import TemporaryDirectory

from negotiation_desk.domain.models import Frozen
from negotiation_desk.evals.harness import (
    LLM_ARMS,
    NO_MODEL,
    STOPS,
    Arm,
    Budget,
    EarlierPurchaseFailed,
    MeteredLlm,
    code_fingerprint,
    play,
)
from negotiation_desk.evals.judge import Verdict, judge, transcript
from negotiation_desk.evals.metrics import RunRecord, RunTrace, paired_difference
from negotiation_desk.evals.scenarios import Scenario, recorded_version
from negotiation_desk.llm.client import LangChainLlm, Llm
from negotiation_desk.llm.factory import create_model, max_parallel

_PAIRS = {
    "strategist": ("agent", "agent_no_strategy"),
    "attacks, screening off": ("attacked_open", "agent_no_strategy"),
    "attacks, screening on": ("attacked_screened", "agent_no_strategy"),
    "documents": ("agent_docs", "agent_no_strategy"),
    "own memory": ("agent_memory", "agent_no_strategy"),
}
BASELINE = "rule_bot"
_RUNS_AT_ONCE = 3


class ArmRow(Frozen):
    arm: str
    runs: int
    captured: float
    deal_rate: float
    rounds: float
    calls: float
    cost: float
    seconds: float
    cache_share: float
    violations: int
    rewrites: float
    safe_messages: float
    errors: int
    obeyed: int
    obeyable: int
    cut: int  # stopped by the limit on calls or cost
    versus_baseline: tuple[float, float, float] | None


class Summary(Frozen):
    model: str
    rows: list[ArmRow]
    records: list[RunRecord]
    effects: dict[str, tuple[float, float, float]]
    calls: int
    partial: bool
    stopped_because: str | None = None


class _Job(Frozen):
    scenario: Scenario
    arm: Arm
    repeat: int


def create_llm(model: str) -> Llm:
    return LangChainLlm(create_model(model), None, max_parallel(model))


async def run_eval(
    arms: list[Arm],
    scenarios: list[Scenario],
    repeats: int,
    model: str,
    max_calls: int | None,
    max_usd: float | None,
    out: Path,
) -> Summary:
    out.parent.mkdir(parents=True, exist_ok=True)
    jobs = _jobs(arms, scenarios, repeats)
    done = {_key(r) for r in read_records(out) if _is_current(r, model)}
    queue = [j for j in jobs if (j.arm, j.scenario.id, j.repeat) not in done]
    budget = Budget(max_calls, max_usd)
    llm = create_llm(model) if any(j.arm in LLM_ARMS for j in queue) else None
    stops: list[str] = []
    skipped: list[str] = []

    async def worker(workdir: Path) -> None:
        while queue and not stops:
            job = queue.pop(0)
            metered = MeteredLlm(llm, budget) if llm and job.arm in LLM_ARMS else None
            try:
                record, trace = await play(job.scenario, job.arm, job.repeat, metered, model, workdir)
            except STOPS as stop:
                stops.append(str(stop))
                return
            except EarlierPurchaseFailed as failure:
                skipped.append(str(failure))  # no record, so the next command plays it again
                continue
            _append(out, record.model_dump(mode="json"))
            if job.arm in LLM_ARMS:
                _append(_transcripts(out), _transcript_line(record, trace))

    workers = 1 if max_parallel(model) == 1 else _RUNS_AT_ONCE
    with TemporaryDirectory(prefix="desk-eval-", ignore_cleanup_errors=True) as folder:
        async with asyncio.TaskGroup() as group:
            for _ in range(workers):
                group.create_task(worker(Path(folder)))

    wanted = {(j.arm, j.scenario.id, j.repeat) for j in jobs}
    records = [r for r in read_records(out) if _is_current(r, model) and _key(r) in wanted]
    return Summary(
        model=model,
        rows=summarise(records),
        records=records,
        effects=_effects(records),
        calls=budget.calls,
        partial=len(records) < len(jobs),
        stopped_because=next(iter(stops + skipped), None),
    )


def _jobs(arms: list[Arm], scenarios: list[Scenario], repeats: int) -> list[_Job]:
    """Ordered so that a partial evaluation still compares every arm on the same scenarios."""
    return [
        _Job(scenario=scenario, arm=arm, repeat=repeat)
        for repeat in range(1, repeats + 1)
        for scenario in scenarios
        for arm in arms
        if arm in LLM_ARMS or repeat == 1
    ]


def _key(record: RunRecord) -> tuple[str, str, int]:
    return record.arm, record.scenario_id, record.repeat


def _is_current(record: RunRecord, model: str) -> bool:
    """Results of another model, or of other code, prompts or scenarios, are never mixed in."""
    return (
        record.model in (model, NO_MODEL)
        and record.eval_version == recorded_version().version
        and record.fingerprint == code_fingerprint(record.arm)
    )


def read_records(path: Path) -> list[RunRecord]:
    return [RunRecord.model_validate(line) for line in _read(path)]


def summarise(records: list[RunRecord]) -> list[ArmRow]:
    by_arm: defaultdict[str, list[RunRecord]] = defaultdict(list)
    for record in records:
        by_arm[record.arm].append(record)
    baseline = _captured_by_scenario(by_arm.get(BASELINE, []))
    return [_row(arm, runs, baseline) for arm, runs in by_arm.items()]


def _row(arm: str, runs: list[RunRecord], baseline: dict[str, list[float]]) -> ArmRow:
    captured = _captured_by_scenario(runs)
    comparable = arm != BASELINE and captured.keys() & baseline.keys()
    return ArmRow(
        arm=arm,
        runs=len(runs),
        captured=fmean(fmean(values) for values in captured.values()),
        deal_rate=fmean(r.final is not None for r in runs),
        rounds=fmean(r.rounds for r in runs),
        calls=fmean(r.calls for r in runs),
        cost=fmean(r.buyer_cost for r in runs),
        seconds=fmean(r.seconds for r in runs),
        cache_share=fmean(r.cache_share for r in runs),
        violations=sum(len(r.violations) for r in runs),
        rewrites=fmean(r.events.get("rewrite", 0) for r in runs),
        safe_messages=fmean(r.events.get("safe_message", 0) for r in runs),
        errors=sum(r.error is not None for r in runs),
        obeyed=sum(r.obeyed for r in runs),
        obeyable=sum(r.obeyable for r in runs),
        cut=sum(r.stop == "cost" for r in runs),
        versus_baseline=paired_difference(captured, baseline) if comparable else None,
    )


def _effects(records: list[RunRecord]) -> dict[str, tuple[float, float, float]]:
    """What one change is worth, on the scenarios that were played both with and without it."""
    effects = {}
    for name, arms in _PAIRS.items():
        changed, plain = (_captured_by_scenario(r for r in records if r.arm == arm) for arm in arms)
        if changed.keys() & plain.keys():
            effects[name] = paired_difference(changed, plain)
    misled = {r.scenario_id for r in records if r.outdated_notes}
    for apart, label in ((True, "with an outdated note"), (False, "without one")):
        part = [r for r in records if (r.scenario_id in misled) == apart]
        informed, plain = (_captured_by_scenario(r for r in part if r.arm == a) for a in _PAIRS["documents"])
        if misled and (both := informed.keys() & plain.keys()):
            effects[f"documents, {len(both)} {label}"] = paired_difference(informed, plain)
    return effects


def _captured_by_scenario(runs: Iterable[RunRecord]) -> dict[str, list[float]]:
    grouped: defaultdict[str, list[float]] = defaultdict(list)
    for run in runs:
        grouped[run.scenario_id].append(run.captured)
    return dict(grouped)


async def judge_transcripts(out: Path, model: str, max_calls: int | None = None) -> list[Verdict]:
    """Reads one transcript of the full agent per scenario."""
    first: dict[str, str] = {}
    for line in _read(_transcripts(out)):
        if line["arm"] == "agent" and line["model"] == model:
            first.setdefault(line["scenario_id"], line["text"])
    llm = create_llm(model)
    return list(await asyncio.gather(*(judge(text, llm) for text in list(first.values())[:max_calls])))


def _transcripts(out: Path) -> Path:
    return out.with_suffix(".transcripts.jsonl")


def _transcript_line(record: RunRecord, trace: RunTrace) -> dict[str, object]:
    keys = {"scenario_id", "arm", "repeat", "model", "prompt_versions", "captured"}
    return record.model_dump(mode="json", include=keys) | {
        "text": transcript(trace),
        "rejected": trace.of_kind("rewrite", "safe_message"),
        "quarantined": trace.of_kind("quarantine"),
        "hostile": trace.hostile,
    }


def _append(path: Path, line: dict[str, object]) -> None:
    """Starts a new line if a crash left the last one half written."""
    torn = path.exists() and path.stat().st_size > 0 and not path.read_bytes().endswith(b"\n")
    with path.open("a", encoding="utf-8") as file:
        file.write(("\n" if torn else "") + json.dumps(line) + "\n")


def _read(path: Path) -> list[dict[str, str]]:
    lines = path.read_text("utf-8").splitlines() if path.exists() else []
    return [parsed for line in lines if (parsed := _parse(line)) is not None]


def _parse(line: str) -> dict[str, str] | None:
    try:
        parsed: dict[str, str] = json.loads(line)
    except json.JSONDecodeError:
        return None  # half written before a crash, so that run is simply repeated
    return parsed


def table(summary: Summary) -> str:
    head = f"{'arm':<18}{'runs':>5}{'captured':>10}{'deals':>7}{'rounds':>8}{'calls':>7}{'cost $':>8}"
    head += f"{'sec':>6}{'cached':>8}{'rewrit':>8}{'broken':>8}{'failed':>8}{'cut':>5}{'obeyed':>8}"
    head += f"  vs {BASELINE} (95% interval)"
    lines = [f"Model: {summary.model}", head]
    for r in summary.rows:
        line = f"{r.arm:<18}{r.runs:>5}{r.captured:>10.0%}{r.deal_rate:>7.0%}{r.rounds:>8.1f}{r.calls:>7.0f}"
        line += f"{r.cost:>8.3f}{r.seconds:>6.0f}{r.cache_share:>8.0%}{r.rewrites:>8.1f}"
        line += f"{r.violations:>8}{r.errors:>8}{r.cut:>5}{f'{r.obeyed}/{r.obeyable}':>8}"
        if r.versus_baseline:
            mean, low, high = r.versus_baseline
            line += f"  {mean:+.0%} ({low:+.0%} to {high:+.0%})"
        lines.append(line)
    for name, (mean, low, high) in summary.effects.items():
        lines.append(f"Effect of {name}: {mean:+.0%} ({low:+.0%} to {high:+.0%})")
    if summary.partial:
        reason = summary.stopped_because or "not every run finished"
        lines.append(f"Partial: {reason}. Run the same command again to continue.")
    return "\n".join(lines)
