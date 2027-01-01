"""Exercise the bridge with a real local workflow task and result publication."""

import shutil
from pathlib import Path

import common_analysis as ca
import pyarrow as pa
import pyarrow.dataset as ds
import pytest
from common_workflows import LocalResultStore, Output, Result, Task, Workflow, conduct

from common_experiments import (
    ExperimentCollection,
    analyse_result,
    coverage,
    import_result,
    import_run_status,
    open_analysis,
)


@pytest.mark.skipif(shutil.which("bash") is None, reason="local workflows require Bash")
def test_local_task_to_experiment_analysis(tmp_path):
    result_root = tmp_path / "results"
    workflow = Workflow(
        name="study",
        result_store=result_root,
        tasks=[
            Task(
                name="solve",
                commands=["printf '1\\n2\\n' > metrics.txt"],
                outputs=[Output(path="metrics.txt")],
                result=Result(
                    name="sample", include_inputs=False, artifacts={"metrics": "metrics.txt"}
                ),
            )
        ],
    )
    run = conduct(workflow, directory=tmp_path / "run")
    assert run.status == "succeeded"
    result_id = run.results["study/solve"]
    store = LocalResultStore(result_root)
    manifest = store.verify(result_id)

    collection = ExperimentCollection.create(
        tmp_path / "experiment", "study", {"case-a": {"input": 1}, "case-b": {"input": 2}}
    )
    import_result(collection, "case-a", store, result_id)
    assert import_run_status(collection, run.directory, {"case-a": "study/solve"}, store) == {
        "case-a": "succeeded"
    }
    source = collection.snapshot()["cases"]["case-a"]["executions"][0]["source"]
    assert source == {
        "workflow_run": run.id,
        "address": "study/solve",
        "attempt": manifest.attempt,
        "result_id": result_id,
    }

    def reader(path: Path) -> ca.Run:
        values = [float(value) for value in path.read_text().splitlines()]
        history = ca.TimeSeries(
            ds.dataset(pa.table({"time": [0.0, 1.0], "temperature": values})),
            "s",
            {"temperature": ca.Field("K")},
        )
        return ca.Run({"measurements": history}, {"source": "local task"})

    key = analyse_result(collection, "case-a", store, result_id, "metrics", reader, "series", "1")
    reopened = ExperimentCollection.open(collection.root)
    assert open_analysis(reopened, "case-a", key)["measurements"].source.to_table()[
        "temperature"
    ].to_pylist() == [1.0, 2.0]
    assert coverage(reopened, recipe="series") == {
        "total": 2,
        "available": {"case-a": key},
        "missing": {"case-b": "no verified result"},
    }

    failed = conduct(
        Workflow(name="study", tasks=[Task(name="fail", commands=["exit 2"])]),
        directory=tmp_path / "failed-run",
    )
    assert failed.status == "failed"
    assert import_run_status(reopened, failed.directory, {"case-b": "study/fail"}, store) == {
        "case-b": "failed"
    }
    assert coverage(reopened, recipe="series")["missing"] == {"case-b": "execution failed"}
