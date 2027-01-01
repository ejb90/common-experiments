# Development

## Validation

```sh
uv sync --locked
uv run --locked pytest --cov
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked ty check src examples
uv build
```

## Documentation

```sh
uv run --locked --group docs mkdocs build --strict
uv run --locked --group docs mkdocs serve
```

The Documentation workflow checks pull requests and builds the site strictly.
Pushes to `main` and manual runs on `main` publish the generated site to GitHub
Pages. Deployment uses the `github-pages` environment and GitHub Actions as
the Pages source.

## Sibling checkouts

To work against local siblings, install them with
`uv pip install -e ../common-analysis -e ../common-workflows`. Use
`uv run --no-sync` for local checks to retain those overrides. Update the pinned
revisions in `pyproject.toml` and regenerate `uv.lock` when adopting sibling changes.
