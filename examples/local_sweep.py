"""Run one local case and show partial experiment coverage.

Install common-experiments with its two sibling packages, then run this file.
The demonstration uses a temporary directory and leaves no data behind.
"""

from pathlib import Path
from tempfile import TemporaryDirectory

import common_analysis as ca
import pyarrow as pa
import pyarrow.dataset as ds
from common_workflows import LocalResultStore, Output, Result, Task, Workflow, conduct

from common_experiments import ExperimentCollection, analyse_result, coverage, import_run_status


def read_metrics(path: Path) -> ca.Run:
    values = [float(line) for line in path.read_text().splitlines()]
    history = ca.TimeSeries(
        ds.dataset(pa.table({"time": [0.0, 1.0], "temperature": values})),
        "s",
        {"temperature": ca.Field("K")},
    )
    return ca.Run({"measurements": history}, {"reader": "local_sweep"})


def main() -> None:
    with TemporaryDirectory() as temporary:
        root = Path(temporary)
        result_root = root / "results"
        collection = ExperimentCollection.create(
            root / "experiment",
            "temperature-study",
            {"case-a": {"setpoint": 1}, "case-b": {"setpoint": 2}},
        )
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
        run = conduct(workflow, directory=root / "run")
        result_id = run.results["study/solve"]
        store = LocalResultStore(result_root)
        import_run_status(collection, run.directory, {"case-a": "study/solve"}, store)
        analyse_result(
            collection, "case-a", store, result_id, "metrics", read_metrics, "series", "1"
        )
        print(coverage(collection, recipe="series"))


if __name__ == "__main__":
    main()
