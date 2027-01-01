"""Bridge published workflow results to persisted common-analysis runs."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as package_version
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Protocol
from uuid import uuid4

from .collection import ExperimentCollection
from .models import ExecutionState, JSONScalar, SourceReference


class ResultStore(Protocol):
    """Public methods of common-workflows.ResultStore used here."""

    def verify(self, result_id: str) -> Any: ...

    def materialize(
        self, result_id: str, destination: Path, *, inputs: list[str], artifacts: list[str]
    ) -> None: ...


def _manifest(store: ResultStore, result_id: str) -> dict[str, Any]:
    data = store.verify(result_id).model_dump(mode="json")
    if data["id"] != result_id:
        raise ValueError(f"Verified result ID disagrees with {result_id}")
    return data


def _digest(data: Mapping[str, Any]) -> str:
    encoded = json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(encoded).hexdigest()


def _file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _version(name: str) -> str:
    try:
        return package_version(name)
    except PackageNotFoundError:
        return "source-checkout"


def import_result(
    collection: ExperimentCollection, case_id: str, store: ResultStore, result_id: str
) -> None:
    """Link a case to one fully verified published result."""
    data = _manifest(store, result_id)
    source = SourceReference(data["run_id"], data["address"], data["attempt"], data["id"])
    collection.record_execution(case_id, source, ExecutionState.SUCCEEDED, data)


def import_run_status(
    collection: ExperimentCollection,
    run_directory: Path,
    case_addresses: Mapping[str, str],
    store: ResultStore,
) -> dict[str, str]:
    """Import terminal task states from a saved workflow run.

    Nonterminal states are returned but not persisted, since a later status
    update should not overwrite immutable execution evidence.
    """
    from common_workflows import diagnose

    if len(set(case_addresses.values())) != len(case_addresses):
        raise ValueError("Each case must map to a distinct task address")
    report = diagnose(Path(run_directory))
    steps = {step.address: step for step in report.steps if step.kind == "task"}
    observed: dict[str, str] = {}
    for case_id, address in case_addresses.items():
        if case_id not in collection.snapshot()["cases"]:
            raise KeyError(f"Unknown case ID: {case_id!r}")
        if address not in steps:
            raise ValueError(f"No task at address {address!r} in workflow run")
        step = steps[address]
        observed[case_id] = step.state
        if step.state == "succeeded" and step.result_id:
            import_result(collection, case_id, store, step.result_id)
        elif step.state in {"succeeded", "failed", "cancelled", "skipped"}:
            source = SourceReference(report.run_id, address, step.attempt_id or None, None)
            collection.record_execution(case_id, source, ExecutionState(step.state))
    return observed


def analyse_result(
    collection: ExperimentCollection,
    case_id: str,
    store: ResultStore,
    result_id: str,
    artifact: str,
    reader: Callable[[Path], Any],
    recipe: str,
    version: str,
    options: Mapping[str, JSONScalar] | None = None,
) -> str:
    """Read a verified artifact and publish a durable analysis revision.

    Options that affect the reader's output must be supplied here so the key
    changes when they change. The caller owns the recipe and version names.
    """
    import common_analysis as ca

    if not recipe or not version:
        raise ValueError("recipe and version must be nonempty")
    data = _manifest(store, result_id)
    case = collection.snapshot()["cases"][case_id]
    if not any(
        row["source"]["result_id"] == result_id and row["result"] == data
        for row in case["executions"]
    ):
        raise ValueError(f"Result {result_id} has not been imported for case {case_id}")
    try:
        item = data["artifacts"][artifact]
    except KeyError as exc:
        raise ValueError(f"Unknown artifact {artifact!r} in result {result_id}") from exc
    settings = dict(options or {})
    if any(not isinstance(k, str) or not k for k in settings):
        raise ValueError("option names must be nonempty strings")
    if any(v is not None and type(v) not in (str, int, float, bool) for v in settings.values()):
        raise TypeError("options must contain JSON scalars")
    software = {"common-analysis": _version("common-analysis")}
    key = _digest(
        {
            "result_id": result_id,
            "source_sha256": item["sha256"],
            "source_kind": item["kind"],
            "artifact": artifact,
            "recipe": recipe,
            "version": version,
            "options": settings,
            "software_versions": software,
        }
    )
    relative = f"analyses/{key}"
    existing = next((row for row in case["analyses"] if row["key"] == key), None)
    if existing is not None:
        open_analysis(collection, case_id, key)
        return key

    root = collection.root
    (root / "analyses").mkdir(exist_ok=True)
    with TemporaryDirectory(dir=root / "analyses", prefix=".staging-") as staged:
        stage = Path(staged)
        store.materialize(result_id, stage / "source", inputs=[], artifacts=[artifact])
        try:
            run = ca.read(stage / "source" / item["path"], reader=reader)
            run.write(stage / "run")
        except Exception as exc:
            collection.record_analysis(
                case_id,
                {
                    "key": f"failure-{uuid4().hex}",
                    "result_id": result_id,
                    "state": "failed",
                    "recipe": recipe,
                    "version": version,
                    "artifact": artifact,
                    "options": settings,
                    "error": f"{type(exc).__name__}: {exc}",
                },
            )
            raise
        checksum = _file_digest(stage / "run" / "manifest.json")
        destination = root / relative
        if destination.exists():
            if _file_digest(destination / "manifest.json") != checksum:
                raise ValueError(f"Conflicting analysis output at {destination}")
        else:
            (stage / "run").rename(destination)

    collection.record_analysis(
        case_id,
        {
            "key": key,
            "result_id": result_id,
            "state": "succeeded",
            "recipe": recipe,
            "version": version,
            "artifact": artifact,
            "options": settings,
            "path": relative,
            "manifest_sha256": checksum,
            "source_sha256": item["sha256"],
            "source_kind": item["kind"],
            "software_versions": software,
        },
    )
    return key


def open_analysis(collection: ExperimentCollection, case_id: str, key: str) -> Any:
    """Reopen a stored Run after checking its collection link and manifest."""
    import common_analysis as ca

    case = collection.snapshot()["cases"][case_id]
    record = next((row for row in case["analyses"] if row["key"] == key), None)
    if record is None or record["state"] != "succeeded":
        raise KeyError(f"No successful analysis {key!r} for case {case_id!r}")
    root = collection.root.resolve()
    path = root / record["path"]
    if not path.resolve().is_relative_to(root):
        raise ValueError("Analysis path escapes the collection")
    if _file_digest(path / "manifest.json") != record["manifest_sha256"]:
        raise ValueError(f"Analysis manifest changed for {key}")
    return ca.open(path)


def coverage(
    collection: ExperimentCollection, *, recipe: str | None = None, strict: bool = False
) -> dict[str, Any]:
    """Report available analyses and missing or ambiguous cases."""
    cases = collection.snapshot()["cases"]
    available: dict[str, str] = {}
    missing: dict[str, str] = {}
    for case_id, case in cases.items():
        matches = [
            row
            for row in case["analyses"]
            if row["state"] == "succeeded" and (recipe is None or row["recipe"] == recipe)
        ]
        if len(matches) == 1:
            available[case_id] = matches[0]["key"]
        elif len(matches) > 1:
            missing[case_id] = "ambiguous analysis revisions"
        elif any(
            row["state"] == "failed" and (recipe is None or row["recipe"] == recipe)
            for row in case["analyses"]
        ):
            missing[case_id] = "analysis failed"
        elif any(row["source"]["result_id"] for row in case["executions"]):
            missing[case_id] = "analysis missing"
        elif any(row["state"] == "failed" for row in case["executions"]):
            missing[case_id] = "execution failed"
        elif any(row["state"] == "cancelled" for row in case["executions"]):
            missing[case_id] = "execution cancelled"
        elif any(row["state"] == "skipped" for row in case["executions"]):
            missing[case_id] = "execution skipped"
        else:
            missing[case_id] = "no verified result"
    if strict and missing:
        raise ValueError(f"Incomplete experiment: {missing}")
    return {"total": len(cases), "available": available, "missing": missing}
