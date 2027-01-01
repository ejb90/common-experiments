# Architecture

## Boundaries

Common-workflows owns execution and publishes verified SimulationResult v1 records on task success. These identify the result, workflow run, address, attempt, parent and metadata. Common-analysis owns numerical processing and Run objects containing named histories and scalar metadata.

Common-experiments stores expected cases, scalar parameters, links to verified results and analysis provenance. Its local JSON collection is created or reopened through ExperimentCollection.create and ExperimentCollection.open. Storage assumes one writer.

## From case to analysis

A sweep might contain `low-inlet` and `high-inlet` with different inlet values. Importing a result for the first case verifies the workflow result and associates it with that case. Analysis stages the selected artifact, passes it to the supplied reader and persists the resulting Run. The recipe, version and options describe the analysis. Open a saved Run with open_analysis using its case ID and analysis key.

The collection stores the full verified result manifest with the execution
link, including the durable attempt ID and parent result ID. It stores an
analysis key derived from the result ID, selected artifact digest, recipe,
version, options and common-analysis package version. A changed recipe or
options produces a separate record. Identical imports and analyses reuse the
existing record. Stored Runs use common-analysis's Parquet format; reopening
checks the recorded manifest digest and common-analysis validates the saved
data.

## Status and coverage

Execution and analysis are separate. A case may have no verified result yet, or
a successful execution may still need analysis. Reader failures create a failed
analysis record without publishing a successful Run. Expected cases remain
visible in a partial sweep. `import_run_status` reads saved workflow diagnostics
and imports terminal states for explicitly mapped task addresses. Active states
are returned but are not persisted as immutable evidence.

Coverage can be filtered by recipe. Partial coverage reports available and
missing analyses. Strict coverage requires exactly one successful matching
analysis for every expected case. Several matching revisions are ambiguous
until the caller chooses a key. Coverage describes collection records and does
not reverify source or analysis files. It does not query a live scheduler.

## Limits

The prototype uses a caller-supplied reader and local storage. It does not provide a scheduler, solver, distributed locking or automatic discovery of arbitrary result directories. Real-site execution and additional reader contracts remain future work.
