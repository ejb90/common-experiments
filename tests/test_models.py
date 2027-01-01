from dataclasses import FrozenInstanceError, replace

import pytest

from common_experiments import (
    AnalysisProvenance,
    AnalysisState,
    ExecutionState,
    ExperimentEntry,
    SourceReference,
)


def test_entry_tracks_independent_states_and_provenance():
    source = SourceReference("run-123", "cases/0", attempt="attempt-2", result_id="result-7")
    entry = ExperimentEntry("exp-1", source, execution_state=ExecutionState.SUCCEEDED)
    analysed = replace(
        entry,
        analysis_state=AnalysisState.SUCCEEDED,
        analysis_provenance=AnalysisProvenance("pressure", "1.2"),
    )
    assert entry.analysis_state is AnalysisState.NOT_STARTED
    assert analysed.source == source
    assert analysed.execution_state is ExecutionState.SUCCEEDED
    assert analysed.analysis_provenance.version == "1.2"


def test_metadata_is_copied_and_immutable():
    metadata = {"temperature": 300.0, "label": "A", "flag": True, "missing": None}
    entry = ExperimentEntry("exp", SourceReference("run", "case"), metadata=metadata)
    metadata["label"] = "B"
    assert entry.metadata["label"] == "A"
    with pytest.raises(TypeError):
        entry.metadata["label"] = "C"
    with pytest.raises(FrozenInstanceError):
        entry.id = "other"


@pytest.mark.parametrize("attempt", [0, -1, True, 1.5, " "])
def test_invalid_attempt(attempt):
    with pytest.raises((TypeError, ValueError), match="attempt"):
        SourceReference("run", "case", attempt=attempt)


def test_unstarted_case_has_no_workflow_source():
    entry = ExperimentEntry("case-1", metadata={"inlet": 1.0})
    assert entry.source is None
    assert entry.execution_state is ExecutionState.UNKNOWN


@pytest.mark.parametrize("value", [[], {}, float("nan"), float("inf")])
def test_invalid_metadata(value):
    with pytest.raises((TypeError, ValueError)):
        ExperimentEntry("exp", SourceReference("run", "case"), metadata={"x": value})


def test_required_identifiers_and_state_types():
    with pytest.raises(ValueError):
        SourceReference("", "case")
    with pytest.raises(ValueError):
        AnalysisProvenance("analysis", " ")
    with pytest.raises(ValueError):
        ExperimentEntry("", SourceReference("run", "case"))
    with pytest.raises(TypeError):
        ExperimentEntry("exp", SourceReference("run", "case"), execution_state="succeeded")
