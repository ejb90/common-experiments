import json

import pytest

from common_experiments import ExecutionState, ExperimentCollection, SourceReference


def test_reopen_preserves_cases_and_immutable_evidence(tmp_path):
    collection = ExperimentCollection.create(
        tmp_path,
        "study",
        {"cold": {"temperature": 283.5, "enabled": True}, "warm": {"temperature": 300}},
    )
    source = SourceReference("workflow", "study/cold", "attempt", "published")
    result = {"id": "published", "metadata": {"configuration": "cold"}}
    collection.record_execution("cold", source, ExecutionState.SUCCEEDED, result)
    collection.record_execution("cold", source, ExecutionState.SUCCEEDED, result)
    result["metadata"]["configuration"] = "edited"

    reopened = ExperimentCollection.open(tmp_path)
    evidence = reopened.snapshot()
    cold = evidence["cases"]["cold"]
    assert cold["parameters"] == {"temperature": 283.5, "enabled": True}
    assert cold["executions"] == [
        {
            "source": {
                "workflow_run": "workflow",
                "address": "study/cold",
                "attempt": "attempt",
                "result_id": "published",
            },
            "state": "succeeded",
            "result": {"id": "published", "metadata": {"configuration": "cold"}},
        }
    ]
    assert evidence["cases"]["warm"] == {
        "parameters": {"temperature": 300},
        "executions": [],
        "analyses": [],
    }
    cold["executions"].clear()
    assert reopened.snapshot() == collection.snapshot()


def test_conflicting_results_and_attempts_leave_manifest_unchanged(tmp_path):
    collection = ExperimentCollection.create(tmp_path, "study", {"cold": {}, "warm": {}})
    source = SourceReference("workflow", "study/cold", "attempt", "published")
    result = {"id": "published", "metadata": {"configuration": "cold"}}
    collection.record_execution("cold", source, ExecutionState.SUCCEEDED, result)
    original = collection.snapshot()

    with pytest.raises(ValueError, match="Conflicting"):
        collection.record_execution(
            "cold", source, ExecutionState.SUCCEEDED, {"id": "published", "metadata": {}}
        )
    with pytest.raises(ValueError, match="another execution"):
        collection.record_execution(
            "warm",
            SourceReference("workflow", "study/warm", "attempt", "published"),
            ExecutionState.SUCCEEDED,
            result,
        )
    with pytest.raises(ValueError, match="another execution"):
        collection.record_execution(
            "cold",
            SourceReference("workflow", "study/cold", "new-attempt", "published"),
            ExecutionState.SUCCEEDED,
            result,
        )
    with pytest.raises(ValueError, match="result ID"):
        collection.record_execution("cold", source, ExecutionState.SUCCEEDED, {"id": "wrong"})
    assert ExperimentCollection.open(tmp_path).snapshot() == original


def test_failed_write_leaves_manifest_and_snapshot_unchanged(tmp_path, monkeypatch):
    collection = ExperimentCollection.create(tmp_path, "study", {"cold": {}})
    manifest = tmp_path / "collection.json"
    before = manifest.read_bytes()

    def fail_replace(source, destination):
        raise OSError("simulated replace failure")

    monkeypatch.setattr("common_experiments.collection.os.replace", fail_replace)
    with pytest.raises(OSError, match="simulated replace failure"):
        collection.record_execution("cold", SourceReference("run", "cold"), ExecutionState.FAILED)

    assert manifest.read_bytes() == before
    assert list(tmp_path.iterdir()) == [manifest]
    assert collection.snapshot()["cases"]["cold"]["executions"] == []


@pytest.mark.parametrize("case_id", ["..", "nested/case", r"nested\case", "C:escape"])
def test_rejects_unsafe_case_ids_and_nonfinite_parameters(tmp_path, case_id):
    with pytest.raises(ValueError, match="case ID"):
        ExperimentCollection.create(tmp_path, "study", {case_id: {}})
    with pytest.raises(ValueError, match="finite"):
        ExperimentCollection.create(tmp_path, "study", {"cold": {"value": float("nan")}})
    assert not (tmp_path / "collection.json").exists()


def test_rejects_unsupported_manifest_version(tmp_path):
    manifest = tmp_path / "collection.json"
    manifest.write_text(json.dumps({"schema_version": 2, "experiment_id": "study", "cases": {}}))
    with pytest.raises(ValueError, match="schema version"):
        ExperimentCollection.open(tmp_path)


def test_analysis_requires_a_linked_result_and_immutable_key(tmp_path):
    collection = ExperimentCollection.create(tmp_path, "study", {"cold": {}, "warm": {}})
    collection.record_execution(
        "cold",
        SourceReference("run", "cold", "attempt", "published"),
        ExecutionState.SUCCEEDED,
        {"id": "published"},
    )
    record = {
        "key": "analysis",
        "result_id": "published",
        "state": "succeeded",
        "recipe": "history",
        "version": "1",
        "artifact": "metrics",
        "options": {},
        "path": "analyses/run",
    }
    with pytest.raises(ValueError, match="execution result"):
        collection.record_analysis("warm", record)
    with pytest.raises(ValueError, match="relative"):
        collection.record_analysis("cold", {**record, "path": "../run"})

    collection.record_analysis("cold", record)
    collection.record_analysis("cold", record)
    with pytest.raises(ValueError, match="Conflicting"):
        collection.record_analysis("cold", {**record, "version": "2"})
    assert ExperimentCollection.open(tmp_path).snapshot()["cases"]["cold"]["analyses"] == [record]
