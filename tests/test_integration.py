import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import common_analysis as ca
import pyarrow as pa
import pyarrow.dataset as ds
import pytest
from common_workflows import Artifact, LocalResultStore, SimulationResult

from common_experiments import (
    ExecutionState,
    ExperimentCollection,
    SourceReference,
    analyse_result,
    coverage,
    import_result,
    open_analysis,
)


def _publish(
    tmp_path: Path, case_id: str, data: bytes
) -> tuple[LocalResultStore, SimulationResult]:
    workspace = tmp_path / case_id
    workspace.mkdir()
    file = workspace / "metrics.txt"
    file.write_bytes(data)
    store = LocalResultStore(tmp_path / "results")
    manifest = SimulationResult(
        id=hashlib.sha256(case_id.encode()).hexdigest()[:32],
        name=case_id,
        run_id="sweep",
        address=f"study/{case_id}",
        attempt="attempt-1",
        artifacts={
            "metrics": Artifact(
                path=Path(file.name),
                sha256=hashlib.sha256(data).hexdigest(),
                size_bytes=len(data),
                kind="file",
            )
        },
    )
    store.publish(manifest, inputs=workspace, outputs=workspace)
    return store, manifest


def _read_history(path: Path, *, scale: float = 1.0) -> ca.Run:
    values = [float(value) * scale for value in path.read_text().splitlines()]
    source = ds.dataset(pa.table({"time": [0.0, 1.0], "temperature": values}))
    series = ca.TimeSeries(source, "s", {"temperature": ca.Field("K")})
    return ca.Run({"metrics": series}, {"reader": "fixture"})


def test_verified_workflows_to_persisted_runs_and_coverage(tmp_path):
    collection = ExperimentCollection.create(
        tmp_path / "experiment",
        "study",
        {"cold": {"setpoint": 280}, "warm": {"setpoint": 300}},
    )
    store, cold = _publish(tmp_path, "cold", b"280\n281\n")
    import_result(collection, "cold", store, cold.id)
    import_result(collection, "cold", store, cold.id)
    case = collection.snapshot()["cases"]["cold"]
    assert len(case["executions"]) == 1
    assert case["executions"][0]["result"] == cold.model_dump(mode="json")
    collection.record_execution(
        "warm", SourceReference("sweep", "study/warm", "failed-attempt"), ExecutionState.FAILED
    )
    cold_key = analyse_result(
        collection, "cold", store, cold.id, "metrics", _read_history, "t", "1"
    )

    def unexpected_read(path):
        pytest.fail(f"Cached analysis reread {path}")

    assert (
        analyse_result(collection, "cold", store, cold.id, "metrics", unexpected_read, "t", "1")
        == cold_key
    )
    reopened = ExperimentCollection.open(collection.root)
    run = open_analysis(reopened, "cold", cold_key)
    assert isinstance(run, ca.Run)
    assert run.metadata == {"reader": "fixture"}
    assert run["metrics"].source.to_table().to_pydict() == {
        "time": [0.0, 1.0],
        "temperature": [280.0, 281.0],
    }
    assert coverage(reopened, recipe="t") == {
        "total": 2,
        "available": {"cold": cold_key},
        "missing": {"warm": "execution failed"},
    }
    with pytest.raises(ValueError, match="warm"):
        coverage(reopened, recipe="t", strict=True)

    _, warm = _publish(tmp_path, "warm", b"300\n301\n")
    import_result(reopened, "warm", store, warm.id)
    warm_key = analyse_result(reopened, "warm", store, warm.id, "metrics", _read_history, "t", "1")
    assert coverage(reopened, recipe="t", strict=True)["available"] == {
        "cold": cold_key,
        "warm": warm_key,
    }

    def read_scaled(path):
        return _read_history(path, scale=2.0)

    changed_key = analyse_result(
        reopened, "cold", store, cold.id, "metrics", read_scaled, "t", "1", {"scale": 2.0}
    )
    assert changed_key != cold_key
    assert coverage(reopened)["missing"] == {"cold": "ambiguous analysis revisions"}
    assert open_analysis(reopened, "cold", changed_key)["metrics"].source.to_table()[
        "temperature"
    ].to_pylist() == [560.0, 562.0]


def test_failed_reader_does_not_publish_and_tampered_sources_are_rejected(tmp_path):
    collection = ExperimentCollection.create(tmp_path / "experiment", "study", {"cold": {}})
    store, result = _publish(tmp_path, "cold", b"280\n281\n")
    import_result(collection, "cold", store, result.id)

    def broken_reader(path):
        raise ValueError("unreadable data")

    with pytest.raises(ValueError, match="unreadable data"):
        analyse_result(collection, "cold", store, result.id, "metrics", broken_reader, "t", "1")
    assert all(
        row["state"] != "succeeded" for row in collection.snapshot()["cases"]["cold"]["analyses"]
    )
    assert coverage(collection)["available"] == {}
    assert coverage(collection, recipe="t")["missing"] == {"cold": "analysis failed"}
    assert coverage(collection, recipe="other")["missing"] == {"cold": "analysis missing"}

    stored = store.root / "objects" / result.id / "artifacts" / "metrics.txt"
    stored.write_bytes(b"1\n2\n")
    with pytest.raises(ValueError, match="checksum mismatch"):
        import_result(collection, "cold", store, result.id)
    with pytest.raises(ValueError, match="checksum mismatch"):
        analyse_result(collection, "cold", store, result.id, "metrics", _read_history, "t", "1")


def test_reopen_detects_tampered_analysis_manifest(tmp_path):
    collection = ExperimentCollection.create(tmp_path / "experiment", "study", {"cold": {}})
    store, result = _publish(tmp_path, "cold", b"280\n281\n")
    import_result(collection, "cold", store, result.id)
    key = analyse_result(collection, "cold", store, result.id, "metrics", _read_history, "t", "1")

    record = collection.snapshot()["cases"]["cold"]["analyses"][0]
    manifest = collection.root / record["path"] / "manifest.json"
    assert hashlib.sha256(manifest.read_bytes()).hexdigest() == record["manifest_sha256"]

    # The checkout's pytest path configuration only applies in this process.
    source = str(Path(__file__).resolve().parents[1] / "src")
    pythonpath = os.pathsep.join(filter(None, (source, os.environ.get("PYTHONPATH"))))
    reopened = subprocess.run(
        [
            sys.executable,
            "-c",
            """
import json
import sys
from pathlib import Path
from common_experiments import ExperimentCollection, open_analysis

collection = ExperimentCollection.open(Path(sys.argv[1]))
run = open_analysis(collection, "cold", sys.argv[2])
print(json.dumps(run["metrics"].source.to_table().to_pydict()))
""",
            str(collection.root),
            key,
        ],
        env={**os.environ, "PYTHONPATH": pythonpath},
        check=True,
        capture_output=True,
        text=True,
    )
    assert json.loads(reopened.stdout) == {"time": [0.0, 1.0], "temperature": [280.0, 281.0]}
    manifest.write_bytes(manifest.read_bytes() + b"\n")

    with pytest.raises(ValueError, match=r"(?i)manifest.*(change|checksum)"):
        open_analysis(collection, "cold", key)
