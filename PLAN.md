# common-experiments plan

## Purpose

Connect workflow execution evidence to reusable analysis and experiment-level metadata. Scheduling belongs to common-workflows and numerical processing belongs to common-analysis.

## Working prototype

The Python API creates and reopens local JSON collections of expected cases and
scalar parameters. It reads saved workflow diagnostics for terminal task states,
verifies published workflow results before importing them, stages selected
artifacts for caller-supplied readers, and persists common-analysis Runs with
source and recipe provenance. Coverage reports missing and ambiguous analyses
and supports strict checks.

The implementation targets a single writer and explicitly supplied result
stores. It does not schedule jobs or run solvers. A local workflow task and
actual result publication have been tested through the full bridge; no live
Slurm site has been tested.

## Validation and next steps

- Decide whether active workflow states should be maintained as a separate
  refreshable observation layer; the current importer only persists terminal
  evidence.
- Test multiple successful attempts and parent result lineage with a real
  workflow run, including unambiguous selection rules.
- Define experiment and case revisions, parameter units, and metadata mapping
  from representative scientific campaigns.
- Add a packaged fixture reader and test against representative artifacts.
- Decide whether readers should be identified by a package/version contract
  beyond caller-supplied recipe and version strings.
- Build and install the package in a clean combined environment and add CI.
- Evaluate further readers and concurrency requirements when concrete use cases justify them.

## Open decisions

- Which artifact formats and readers should be supported out of the box?
- How should users select among multiple successful attempts and analysis revisions?
- When are distributed storage or concurrent writers needed?

A CLI, scheduler, solver and new numerical reader framework are outside the current scope.
