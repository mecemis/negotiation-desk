import sys
from types import SimpleNamespace

from negotiation_desk.evals import langsmith_sync
from negotiation_desk.evals.harness import play
from negotiation_desk.evals.scenarios import load


class FakeClient:
    def __init__(self) -> None:
        self.datasets, self.examples = [], []

    def has_dataset(self, dataset_name):
        return dataset_name in self.datasets

    def create_dataset(self, dataset_name, description=None):
        self.datasets.append(dataset_name)

    def create_examples(self, dataset_name, examples):
        self.examples += examples


async def test_each_arm_becomes_an_experiment_on_recorded_results(tmp_path, monkeypatch):
    client, experiments = FakeClient(), []

    async def aevaluate(target, data, evaluators, experiment_prefix, metadata, num_repetitions, client):
        results = []
        for example in client.examples:
            for _ in range(num_repetitions):
                outputs = await target(example["inputs"])
                results.append({s["key"]: s["score"] for s in evaluators[0](outputs=outputs)["results"]})
        experiments.append((experiment_prefix, data, results))

    fake = SimpleNamespace(Client=lambda: client, aevaluate=aevaluate)
    monkeypatch.setitem(sys.modules, "langsmith", fake)
    scenarios = load("dev")[:2]
    records = [
        (await play(s, arm, 1, None, "none", tmp_path))[0]
        for s in scenarios
        for arm in ("opening", "rule_bot")
    ]
    await langsmith_sync.upload(records, scenarios)
    await langsmith_sync.upload(records, scenarios)

    assert len(client.datasets) == 1, "the dataset is created once"
    assert len(client.examples) == 2
    assert len(experiments) == 4
    prefix, _, results = experiments[1]
    assert prefix.startswith("rule_bot")
    recorded = [r.captured for r in records if r.arm == "rule_bot"]
    assert [r["captured_value"] for r in results] == recorded
