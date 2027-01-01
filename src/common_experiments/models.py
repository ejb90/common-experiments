"""Immutable records for experiments and their provenance."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from math import isfinite
from types import MappingProxyType

type JSONScalar = str | int | float | bool | None


class ExecutionState(StrEnum):
    """Execution status as recorded by the collection."""

    UNKNOWN = "unknown"
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    SKIPPED = "skipped"


class AnalysisState(StrEnum):
    """Analysis status independent of execution."""

    NOT_STARTED = "not_started"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


def _require_text(value: str, name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a nonempty string")


@dataclass(frozen=True, slots=True)
class SourceReference:
    """Stable identifiers for the originating workflow item and optional result."""

    workflow_run: str
    address: str
    attempt: str | None = None
    result_id: str | None = None

    def __post_init__(self) -> None:
        _require_text(self.workflow_run, "workflow_run")
        _require_text(self.address, "address")
        if self.attempt is not None:
            _require_text(self.attempt, "attempt")
        if self.result_id is not None:
            _require_text(self.result_id, "result_id")


@dataclass(frozen=True, slots=True)
class AnalysisProvenance:
    """Identify the analysis and version that produced a collection result."""

    analysis: str
    version: str

    def __post_init__(self) -> None:
        _require_text(self.analysis, "analysis")
        _require_text(self.version, "version")


@dataclass(frozen=True, slots=True)
class ExperimentEntry:
    """A collection entry with independently recorded execution and analysis states."""

    id: str
    source: SourceReference | None = None
    execution_state: ExecutionState = ExecutionState.UNKNOWN
    analysis_state: AnalysisState = AnalysisState.NOT_STARTED
    analysis_provenance: AnalysisProvenance | None = None
    metadata: Mapping[str, JSONScalar] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_text(self.id, "id")
        if self.source is not None and not isinstance(self.source, SourceReference):
            raise TypeError("source must be a SourceReference or None")
        if not isinstance(self.execution_state, ExecutionState):
            raise TypeError("execution_state must be an ExecutionState")
        if not isinstance(self.analysis_state, AnalysisState):
            raise TypeError("analysis_state must be an AnalysisState")
        if self.analysis_provenance is not None and not isinstance(
            self.analysis_provenance, AnalysisProvenance
        ):
            raise TypeError("analysis_provenance must be an AnalysisProvenance")
        metadata = dict(self.metadata)
        for key, value in metadata.items():
            if not isinstance(key, str):
                raise TypeError("metadata keys must be strings")
            if value is not None and type(value) not in (str, int, float, bool):
                raise TypeError("metadata values must be JSON scalars")
            if isinstance(value, float) and not isfinite(value):
                raise ValueError("metadata numbers must be finite")
        object.__setattr__(self, "metadata", MappingProxyType(metadata))
