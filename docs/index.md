# common-experiments

Common-experiments links expected simulation cases, verified workflow results
and saved analysis revisions. Its Python API stores case parameters, execution
evidence and analysis provenance in a local, single-writer collection.

[common-workflows](https://ejb90.github.io/common-workflows/) owns execution and
published result manifests. [common-analysis](https://ejb90.github.io/common-analysis/)
owns numerical processing and persisted Runs. Common-experiments connects those
records so incomplete cases and multiple analysis revisions remain visible.

## Installation

Clone the repository and install its locked development environment with
[uv](https://docs.astral.sh/uv/):

```sh
git clone https://github.com/ejb90/common-experiments.git
cd common-experiments
uv sync --locked
```

The lockfile pins the common-analysis and common-workflows revisions used by
the prototype. Python 3.12 or later is required.

## Local example

```sh
uv run --locked python examples/local_sweep.py
```

The example executes one Bash task in a temporary directory, imports its
published result and saves a common-analysis Run. It reports coverage for two
expected cases, including the case without an analysis.

## Collection lifecycle

Create a collection with stable case IDs and scalar parameters:

```python
from pathlib import Path
from common_experiments import ExperimentCollection

collection = ExperimentCollection.create(
    Path("experiment"),
    "inlet-study",
    {"low-inlet": {"inlet": 1.0}, "high-inlet": {"inlet": 2.0}},
)
```

1. Import a verified result with `import_result`, or use `import_run_status`
   with an explicit case-to-task mapping to import saved terminal task evidence.
2. Call `analyse_result` with the result ID, named artifact, a reader returning a
   common-analysis Run, and a recipe, version and options. Retain the returned
   analysis key.
3. Use `coverage` to inspect available, missing or ambiguous analyses. With
   `strict=True`, every expected case must have exactly one successful matching
   revision.
4. Reopen a selected Run with `open_analysis(collection, case_id, key)`. Reopen
   the collection itself with `ExperimentCollection.open(Path("experiment"))`.

Repeated executions can belong to the same case. Changed recipes or options
produce separate analysis records. Reader failures are recorded separately
from execution failures and raised to the caller. See the
[runnable example](https://github.com/ejb90/common-experiments/blob/main/examples/local_sweep.py)
for complete reader and result-store setup.

## Provenance and storage

Execution records retain the verified result manifest, workflow run, task
address, durable attempt ID and parent result ID. Import restart parents
explicitly when their evidence is required. Analysis records identify the
source artifact, recipe, version, options and common-analysis version.

Coverage reads collection records; reopening a saved analysis verifies its
files. The collection assumes one writer and does not schedule jobs, query a
live scheduler or discover arbitrary result directories. See
[Architecture](architecture.md) for the storage contract and scope.

The [UCNS3D integration](https://ejb90.github.io/common-tools/ucns3d/experiments/)
shows how to map workflow task outcomes and published analysis artifacts into
case coverage. It is separate from that example's QA collector and locked environment.
