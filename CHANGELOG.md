# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [0.4.2] - Unreleased

### Added

- `list_models` accepts `search`, `kind`, `tag`, `owner`, `limit`, `offset`,
  and `include_columns`, so agents can work with large projects in small
  responses. Without arguments it still returns every model.
- `project_overview` summarizes a project in one small response: model counts
  by kind, schema, owner, and tag, and the most depended-on models.
- `lineage` accepts `depth`, to follow a column back through several models and
  say why tracing stopped.
- `plan` returns `has_breaking_changes`, `changes` (each edited model's SQLMesh
  change category and downstream model count), and `indirectly_modified_count`.
- `list_missing_intervals` and `lint_models` accept `limit` and `offset`, and
  return the full count.
- `list_jobs` lists background jobs. With per-client tokens, a client sees only
  its own jobs unless it has the `operate` scope.

### Changed

- Only one change runs at a time per server process, across `apply_plan`,
  `run`, `start_run`, `apply_cleansing_plan`, and `format` with `check=false`.
  A direct call is refused while another change is running; `start_run` jobs
  queue, and can be cancelled until they start.
- `apply_plan` refuses a plan if project files changed after it was previewed.
- Only the last 100 finished jobs are kept in memory.
- `model_impact` indexes dependencies once instead of rescanning every model
  at each step.

### Fixed

- Edited, added, and deleted project files are picked up by the next call.
  Previously the server kept using the files it read at startup, so `plan`
  could report no changes after an edit.
- `cancel_job` no longer hangs, blocking every later job call, when the job is
  already running or finished.
- `get_model_dependencies` returns downstream models. The list was always empty.
- `model_impact` follows dependencies between catalogs.
- `lineage` names an unknown column instead of returning a generic error.
- Expired plan previews are released from memory.

## [0.4.1] - 2026-12-27

### Added

- `model_freshness` returns `has_gaps`, `gap_count`, and `gaps`, the
  unprocessed periods between `processed_from` and `processed_until`.
  `has_gaps` is null when nothing has been processed.
- `list_missing_intervals` lists what an environment has not processed yet,
  per model, without running anything.
- `evaluate_model` runs a model's current query, including unplanned changes,
  and returns a sample without saving it.
- `lint_models` returns violations of the project's configured linter rules.
- Dependabot checks Python, GitHub Actions, and Docker dependencies weekly.

### Security

- `evaluate_model` uses the same row cap, masking, and audit log as
  `fetch_model_data`. It refuses models that are not SQL or that have pre- or
  post-statements, and does not pass raw warehouse errors to the client.

## [0.4.0] - 2026-12-27

### Added

- Discovery tools that never run anything: `render_model` for a date range
  or execution time, `list_audits`, `list_tests`, `get_config`,
  `resolve_model_table`, and `model_freshness`.
- `list_audits` reports project audit files, audits declared inside model
  files, SQLMesh built-in audits, and standalone audits, each with the models
  that use it.
- `list_tests` uses SQLMesh's own test discovery, so `.yml` files and nested
  test folders are found, and it can filter by model.
- Docker image: non-root user, digest-pinned base image, healthcheck, and all
  runtime writes (SQLMesh cache, relative DuckDB files, audit and approval
  records) under `/var/lib/sqlmesh-mcp` so the project can be mounted
  read-only.
- CI job that builds the image and smoke-tests it over HTTP against the demo
  project mounted read-only.

### Security

- `get_config` exposes an explicit allowlist (gateway names and connection
  types, model defaults, linter rules) and never returns connection settings.
  A regression test confirms a fake secret placed in a gateway's connection
  settings never appears in any metadata tool's output.

### Fixed

- `resolve_model_table` returned a method object instead of the physical table
  name. It now reads the deployed snapshot for the requested environment and
  reports the local table separately, with whether the two match.
- `model_freshness` reported the exclusive end of the last processed interval
  as the latest date, one interval too late. It now reports
  `latest_processed_date` alongside the raw `processed_from` and
  `processed_until`, read from SQLMesh interval state for an environment.

## [0.3.0] - 2026-10-19

### Added

- Expanded SQLMesh MCP tools for model dependencies, bounded data previews,
  asynchronous plans/runs, job status, environment health, audit history, and
  transitive model impact analysis.
- MCP resources and prompts for model metadata, rendered SQL, lineage, model
  explanations, and plan reviews.
- Streamable HTTP transport with bearer authentication, named clients, token
  expiry, and scoped authorization.
- Persistent cleansing-plan approvals with atomic writes and restrictive file
  permissions.
- Read-only deployment mode, environment allowlists, plan expiry, preview
  masking, column filters, and identity-aware audit records.

### Changed

- Added Uvicorn as the HTTP transport runtime dependency.
- Added comprehensive direct and protocol-level regression coverage for the
  expanded tool and security surface.

## [0.2.0] - 2026-10-03

### Added

- `profile_model`, `propose_cleansing_plan`, `apply_cleansing_plan` -- local,
  aggregate-only data profiling, PII classification, and plan-based
  cleansing (mask/drop/impute/...), powered by
  [`dataveil`](https://github.com/Zain-ul-Abdin45/dataveil). No raw row ever
  reaches this server's profiling path, and a cleansing plan can only
  reference a small, pre-tested operation vocabulary -- never SQL or code an
  LLM wrote itself. `apply_cleansing_plan` requires `confirm=true`. Every
  call to these three tools is appended to a local JSON-lines audit log
  (`.dataveil/audit.jsonl` next to the project by default, override with
  `DATAVEIL_AUDIT_LOG_PATH`) -- who/what/when, never a literal cell value.
- `register_cleansing_plan`, `approve_cleansing_plan` -- an optional second
  gate in front of `apply_cleansing_plan`, independent of `confirm=true`.
  Off by default; set `DATAVEIL_REQUIRE_PLAN_APPROVAL=true` to require a
  plan be registered and approved (by a separate call, potentially a
  separate reviewer) before `apply_cleansing_plan` will run it by
  `plan_id`. Useful once this touches anything with real compliance stakes.

### Changed

- Depends on `dataveil[sqlmesh]>=0.2.0` from PyPI. Format signatures and
  numeric stats follow dataveil 0.2.0's fixes; see its release notes.

## [0.1.0] - 2026-09-17

Initial release.

### Added

- `list_models`, `get_model` -- model metadata and rendered queries.
- `plan`, `apply_plan` -- preview and (with `confirm=true`) apply a plan.
- `lineage` -- column-level lineage for a model's column.
- `run_audit`, `run_test` -- run a model's audits / unit tests.
- `diff_environment`, `list_environments` -- inspect environment state.
- `run` -- execute due scheduled runs for an environment (requires `confirm=true`).
- Protocol-level test suite (`tests/test_protocol.py`) spawning the server
  as a real MCP client would, alongside direct function-call tests.
