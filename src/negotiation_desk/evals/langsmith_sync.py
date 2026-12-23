"""Copies finished results to LangSmith: scenarios as a dataset, each arm as an experiment.

The target only looks up what was already measured, so an upload never pays for a run twice.
"""

from collections import defaultdict
from typing import Any

from negotiation_desk.evals.metrics import RunRecord
from negotiation_desk.evals.scenarios import Scenario, recorded_version


async def upload(records: list[RunRecord], scenarios: list[Scenario]) -> None:
    from langsmith import Client, aevaluate  # an optional dependency

    client = Client()
    split = scenarios[0].id.split("-")[0]
    dataset = f"negotiation-desk-{split}-{len(scenarios)}-v{recorded_version().version}"
    if not client.has_dataset(dataset_name=dataset):
        client.create_dataset(dataset, description="Purchase requests for Negotiation Desk")
        client.create_examples(dataset_name=dataset, examples=[_example(s) for s in scenarios])

    by_arm: defaultdict[str, defaultdict[str, list[RunRecord]]] = defaultdict(lambda: defaultdict(list))
    for record in records:
        by_arm[record.arm][record.scenario_id].append(record)
    for arm, runs in by_arm.items():
        sample = next(iter(runs.values()))[0]
        await aevaluate(
            _lookup(runs),
            data=dataset,
            evaluators=[_scores],
            experiment_prefix=f"{arm}-{sample.model}",
            metadata={"arm": arm, "model": sample.model, "prompts": sample.prompt_versions},
            num_repetitions=max(len(r) for r in runs.values()),
            client=client,
        )


def _example(scenario: Scenario) -> dict[str, Any]:
    return {
        "inputs": {"scenario_id": scenario.id, "request": scenario.request.model_dump(mode="json")},
        "outputs": {},
    }


def _lookup(runs: dict[str, list[RunRecord]]) -> Any:
    remaining = {scenario_id: list(records) for scenario_id, records in runs.items()}

    async def target(inputs: dict[str, Any]) -> dict[str, Any]:
        records = remaining.get(inputs["scenario_id"], [])
        if not records:
            raise LookupError(f"{inputs['scenario_id']} was not measured")
        return records.pop(0).model_dump(mode="json")

    return target


def _scores(outputs: dict[str, Any]) -> dict[str, Any]:
    return {
        "results": [
            {"key": "captured_value", "score": outputs["captured"]},
            {"key": "deal", "score": int(outputs["final"] is not None)},
            {"key": "violations", "score": len(outputs["violations"])},
        ]
    }
