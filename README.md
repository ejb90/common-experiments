# common-experiments

A Python prototype for organizing related simulation cases and linking verified workflow results to persisted analysis runs. The collection records expected cases and scalar parameters in a local JSON store.

## Try the prototype

For development, install [uv](https://docs.astral.sh/uv/) and run
`uv sync --locked`. The lockfile pins the common-analysis and common-workflows
revisions used by the prototype. Run [the local sweep example](examples/local_sweep.py)
with `uv run --locked python examples/local_sweep.py`. It executes one Bash task in a temporary
directory, imports the published result, saves a common-analysis Run, and
prints coverage for two expected cases. The example uses `import_run_status`
to link the successful task result to its case.

## Python API

Create or reopen an `ExperimentCollection`, import a verified result for a case,
then analyse a selected artifact with a caller-supplied reader:

```python
from pathlib import Path
from common_experiments import (
    ExperimentCollection,
    import_result,
    analyse_result,
    coverage,
    open_analysis,
)

collection = ExperimentCollection.create(
    Path("experiment"),
    "inlet-study",
    {"low-inlet": {"inlet": 1.0}, "high-inlet": {"inlet": 2.0}},
)
import_result(collection, "low-inlet", result_store, result_id)
key = analyse_result(
    collection,
    "low-inlet",
    result_store,
    result_id,
    artifact="metrics",
    reader=reader,
    recipe="mean-velocity",
    version="1",
    options={},
)
run = open_analysis(collection, "low-inlet", key)
report = coverage(collection, recipe="mean-velocity")
```

Supply an actual published result ID, its named artifact and a reader that
returns a common-analysis `Run`. Reopen an existing collection with
`ExperimentCollection.open(Path("experiment"))`.

Coverage includes expected cases without analysis. Use `strict=True` to require
exactly one successful revision for every case. Multiple matching revisions
are reported as ambiguous; choose one explicitly by key with `open_analysis`.
Reader failures are recorded separately from execution failures and raised to
the caller.

## Limits

The prototype provides a Python API and local, single-writer storage.
`import_run_status(collection, run_directory, case_addresses, result_store)`
reads saved common-workflows diagnostics and imports terminal task states,
including failures. It returns current nonterminal states without persisting
them. Coverage reads the collection record, while `open_analysis` verifies the
saved analysis files.
See [Architecture](docs/architecture.md) and [Plan](PLAN.md).

## Development checks

```sh
uv run --locked pytest --cov
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked ty check src examples
uv build
```

To work against local sibling checkouts, install them into the environment with
`uv pip install -e ../common-analysis -e ../common-workflows`. Use `uv run --no-sync`
for those checks to keep the local overrides. Update the pinned revisions in
`pyproject.toml` and regenerate `uv.lock` when adopting sibling changes.
