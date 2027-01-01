"""Atomic JSON persistence for a local experiment collection.

The store supports a single writer. Concurrent mutations require external
coordination because each mutation reads and replaces the manifest.
"""

import json
import os
import tempfile
from collections.abc import Callable, Mapping
from copy import deepcopy
from dataclasses import asdict
from math import isfinite
from pathlib import Path
from typing import Any

from .models import AnalysisState, ExecutionState, JSONScalar, SourceReference

_FILENAME = "collection.json"
_SCHEMA_VERSION = 1


def _require_text(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a nonempty string")
    return value


def _validate_case_id(case_id: str) -> None:
    _require_text(case_id, "case ID")
    if (
        case_id in {".", ".."}
        or any(char in case_id for char in "/\\:")
        or any(ord(char) < 32 for char in case_id)
    ):
        raise ValueError(f"Invalid case ID: {case_id!r}")


def _is_scalar(value: object) -> bool:
    return value is None or type(value) in (str, int, float, bool)


def _json_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        return _json_object(value)
    if isinstance(value, list):
        return [_json_value(item) for item in value]
    if not _is_scalar(value):
        raise ValueError("Expected a JSON value")
    if isinstance(value, float) and not isfinite(value):
        raise ValueError("JSON numbers must be finite")
    return value


def _json_object(value: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError("Expected a JSON object")
    if any(not isinstance(key, str) for key in value):
        raise ValueError("JSON object keys must be strings")
    return {key: _json_value(item) for key, item in value.items()}


def _scalar_mapping(value: Mapping[str, JSONScalar]) -> dict[str, JSONScalar]:
    mapping = _json_object(value)
    if any(not _is_scalar(item) for item in mapping.values()):
        raise ValueError("Expected a mapping of JSON scalars")
    return mapping


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError(f"Duplicate JSON object key: {key!r}")
        value[key] = item
    return value


def _json_text(value: dict[str, Any]) -> str:
    return json.dumps(value, sort_keys=True, allow_nan=False, indent=2)


def _execution_key(record: dict[str, Any]) -> tuple[str, str, str | None]:
    source = record["source"]
    return source["workflow_run"], source["address"], source["attempt"]


def _validate_execution(record: dict[str, Any]) -> None:
    if not isinstance(record, dict) or set(record) != {"source", "state", "result"}:
        raise ValueError("Invalid execution record")
    source = record["source"]
    if not isinstance(source, dict) or set(source) != {
        "workflow_run",
        "address",
        "attempt",
        "result_id",
    }:
        raise ValueError("Invalid execution source")
    SourceReference(**source)
    state = ExecutionState(record["state"])
    result = record["result"]
    if state != ExecutionState.SUCCEEDED and (
        source["result_id"] is not None or result is not None
    ):
        raise ValueError("Only successful executions can publish a result")
    if result is not None and (
        not isinstance(result, dict)
        or source["result_id"] is None
        or result.get("id") != source["result_id"]
    ):
        raise ValueError("Execution result ID must match the source result ID")
    if result is not None:
        for field, source_field in (
            ("run_id", "workflow_run"),
            ("address", "address"),
            ("attempt", "attempt"),
        ):
            if field in result and result[field] != source[source_field]:
                raise ValueError(f"Execution result {field} disagrees with its source")


def _validate_analysis(record: dict[str, Any]) -> None:
    required = {"key", "result_id", "state", "recipe", "version", "artifact", "options"}
    if not isinstance(record, dict) or not required <= record.keys():
        raise ValueError("Invalid analysis record")
    for name in ("key", "result_id", "recipe", "version", "artifact"):
        _require_text(record[name], f"analysis {name}")
    _scalar_mapping(record["options"])
    state = AnalysisState(record["state"])
    if state == AnalysisState.FAILED:
        if "path" in record:
            raise ValueError("Failed analysis cannot publish a path")
        if "error" in record and not isinstance(record["error"], str):
            raise ValueError("Analysis error must be a string")
        return
    if state != AnalysisState.SUCCEEDED:
        raise ValueError("Analysis record must be succeeded or failed")
    path = _require_text(record.get("path"), "analysis path")
    if (
        path.startswith("/")
        or "\\" in path
        or ":" in path
        or any(part in {"", ".", ".."} for part in path.split("/"))
        or any(ord(char) < 32 for char in path)
    ):
        raise ValueError("Analysis path must be relative to the collection")


def _validate_collection(data: dict[str, Any]) -> None:
    version = data.get("schema_version")
    if type(version) is not int or version != _SCHEMA_VERSION:
        raise ValueError(f"Unsupported collection schema version: {version!r}")
    _require_text(data.get("experiment_id"), "experiment ID")
    cases = data.get("cases")
    if not isinstance(cases, dict):
        raise ValueError("Collection cases must be a JSON object")
    execution_keys = set()
    result_sources = {}
    analysis_keys = set()
    for case_id, case in cases.items():
        _validate_case_id(case_id)
        if not isinstance(case, dict) or set(case) != {"parameters", "executions", "analyses"}:
            raise ValueError(f"Invalid case record: {case_id!r}")
        _scalar_mapping(case["parameters"])
        if not isinstance(case["executions"], list) or not isinstance(case["analyses"], list):
            raise ValueError(f"Execution and analysis records must be lists: {case_id!r}")
        result_ids = set()
        for record in case["executions"]:
            _validate_execution(record)
            key = _execution_key(record)
            if key in execution_keys:
                raise ValueError(f"Duplicate execution identity: {key!r}")
            execution_keys.add(key)
            result_id = record["source"]["result_id"]
            if result_id is not None:
                owner = result_sources.setdefault(result_id, (case_id, key))
                if owner != (case_id, key):
                    raise ValueError(f"Result {result_id!r} is already linked to another execution")
                result_ids.add(result_id)
        for record in case["analyses"]:
            _validate_analysis(record)
            if record["result_id"] not in result_ids:
                raise ValueError(f"Analysis must reference an execution result in case {case_id!r}")
            key = record["key"]
            if key in analysis_keys:
                raise ValueError(f"Duplicate analysis key: {key!r}")
            analysis_keys.add(key)


class ExperimentCollection:
    """Store expected cases and immutable evidence in a single local manifest."""

    def __init__(self, root: Path, data: dict[str, Any]) -> None:
        self._root = root.resolve()
        self._data = data

    @property
    def root(self) -> Path:
        """Return the resolved collection directory."""
        return self._root

    @classmethod
    def create(
        cls,
        root: Path,
        experiment_id: str,
        cases: Mapping[str, Mapping[str, JSONScalar]],
    ) -> "ExperimentCollection":
        """Create a new collection with the declared cases."""
        if not isinstance(cases, Mapping):
            raise ValueError("Expected cases must be a mapping")
        data = {
            "schema_version": _SCHEMA_VERSION,
            "experiment_id": experiment_id,
            "cases": {
                case_id: {
                    "parameters": _scalar_mapping(parameters),
                    "executions": [],
                    "analyses": [],
                }
                for case_id, parameters in cases.items()
            },
        }
        _validate_collection(data)
        collection = cls(Path(root), data)
        collection._root.mkdir(parents=True, exist_ok=True)
        path = collection._root / _FILENAME
        if path.exists() or path.is_symlink():
            raise FileExistsError(path)
        collection._write(data)
        return collection

    @classmethod
    def open(cls, root: Path) -> "ExperimentCollection":
        """Open and validate an existing manifest."""
        root = Path(root).resolve()
        path = root / _FILENAME
        if path.is_symlink():
            raise ValueError(f"Collection manifest must not be a symlink: {path}")
        with path.open(encoding="utf-8") as stream:
            data = json.load(stream, object_pairs_hook=_unique_object)
        data = _json_object(data)
        _validate_collection(data)
        return cls(root, data)

    def snapshot(self) -> dict[str, Any]:
        """Return an independent copy of the current records."""
        return deepcopy(self._data)

    def record_execution(
        self,
        case_id: str,
        source: SourceReference,
        state: ExecutionState,
        result: Mapping[str, Any] | None = None,
    ) -> None:
        """Append execution evidence, or reuse an identical existing record."""
        if not isinstance(source, SourceReference):
            raise TypeError("source must be a SourceReference")
        record = {
            "source": asdict(source),
            "state": ExecutionState(state).value,
            "result": _json_object(result) if result is not None else None,
        }
        _validate_execution(record)
        self._record(case_id, "executions", record, _execution_key)

    def record_analysis(self, case_id: str, record: Mapping[str, Any]) -> None:
        """Append analysis evidence linked to a result in the same case."""
        evidence = _json_object(record)
        _validate_analysis(evidence)
        self._record(case_id, "analyses", evidence, _analysis_key)

    def _record(
        self,
        case_id: str,
        kind: str,
        record: dict[str, Any],
        key_of: Callable[[dict[str, Any]], str | tuple[str, str, str | None]],
    ) -> None:
        _validate_case_id(case_id)
        data = self.open(self._root)._data
        cases = data["cases"]
        if case_id not in cases:
            raise KeyError(f"Unknown case ID: {case_id!r}")
        key = key_of(record)
        for existing_case, case in cases.items():
            for existing in case[kind]:
                if key_of(existing) == key:
                    if existing_case == case_id and _json_text(existing) == _json_text(record):
                        self._data = data
                        return
                    raise ValueError(f"Conflicting {kind} evidence for {key!r}")
        cases[case_id][kind].append(record)
        _validate_collection(data)
        self._write(data)

    def _write(self, data: dict[str, Any]) -> None:
        contents = _json_text(data)
        pending = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self._root, prefix=".collection-", delete=False
            ) as stream:
                pending = Path(stream.name)
                stream.write(contents)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(pending, self._root / _FILENAME)
        finally:
            if pending is not None:
                pending.unlink(missing_ok=True)
        self._data = data


def _analysis_key(record: dict[str, Any]) -> str:
    return record["key"]
