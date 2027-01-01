# Test cases

Plain-English index of every case the test suite covers, and why it exists.
Both files run against `examples/demo_project`, a real SQLMesh project
(generated with `sqlmesh init duckdb`, not hand-written fixtures) backed by
DuckDB.

Run everything: `pytest`. Run just one file: `pytest tests/test_server.py`.

## `tests/test_server.py` — direct function calls

Calls the tool functions directly, bypassing the MCP protocol layer. Fast,
and proves our own logic is correct in isolation.

| Test | What it checks |
|---|---|
| `test_list_models_returns_the_demo_project_models` | All three demo models are returned, with correct kind and columns |
| `test_get_model_includes_rendered_query` | Full model detail includes the actual rendered SQL query |
| `test_render_model_supports_execution_time` | `render_model` renders a model for an explicit `execution_time` and the SQL references its upstream model |
| `test_list_audits_reports_project_audit_files_and_their_models` | `list_audits` reports the demo's project audit file, its path, kind `project`, and the model that attaches it |
| `test_list_audits_includes_inline_and_built_in_audits` | In an extended copy of the demo project, an audit declared inside a model file is reported as `inline` with the model file's path, and a built-in `not_null` audit is reported as `built_in` with no path |
| `test_list_tests_reports_demo_unit_tests` | `list_tests` returns the demo's unit test with its name, file path, and model, using SQLMesh's own test discovery |
| `test_list_tests_finds_nested_yml_files_and_filters_by_model` | A test in a nested folder with a `.yml` extension is discovered, and the `model_name` filter returns only that model's tests |
| `test_get_config_reports_only_allowlisted_fields` | `get_config` reports each gateway's connection type and nothing else from the connection settings |
| `test_no_metadata_tool_leaks_connection_secrets` | With a gateway whose database name and connector settings contain a fake secret, none of `get_config`, `server_info`, `list_models`, `get_model`, `render_model`, `list_audits`, or `list_tests` ever returns that secret |
| `test_resolve_model_table_reports_an_undeployed_environment` | For an environment that was never applied, the resolver says so and returns no table or view names instead of failing |
| `test_model_freshness_reports_unsupported_for_models_without_time_column` | A FULL model has no time column, so freshness is reported as unsupported rather than guessed |
| `test_model_freshness_reports_nothing_processed_before_deployment` | Before an environment exists, freshness names the time column but reports no processed dates, and `has_gaps` is null |
| `test_model_freshness_reports_gaps_in_processed_history` | In an isolated project copy, removing February 2020 from the processed state turns `has_gaps` from false to true and lists that month in `gaps`, while the first and latest processed dates stay the same |
| `test_list_missing_intervals_reports_unprocessed_ranges` | A fully applied project is up to date; after removing February 2020, exactly that month is reported as 29 intervals in one range, and only for the affected model |
| `test_list_missing_intervals_rejects_unknown_and_disallowed_environments` | An environment that does not exist, or is outside the allowlist, is refused |
| `test_evaluate_model_runs_unplanned_changes_with_a_row_cap_and_masking` | Evaluating an edited, unplanned model returns the new values, capped and masked, and leaves the deployed table unchanged |
| `test_evaluate_model_enforces_preview_limits` | Evaluation obeys `SQLMESH_MAX_RESULT_ROWS` and the unmasked-preview opt-in |
| `test_evaluate_model_refuses_models_that_could_have_side_effects` | Models with pre- or post-statements, and models that are not SQL, are refused |
| `test_evaluate_model_hides_raw_warehouse_errors` | A failing query returns a clear error without the warehouse's raw message |
| `test_lint_models_passes_on_the_demo_project` | The demo project has no lint violations |
| `test_lint_models_reports_violations_and_filters_by_model` | A violation is reported with its model, rule, level, and file; filtering works and does not shrink the cached project |
| `test_lint_models_says_when_the_linter_is_disabled` | With the linter off, `passed` is null rather than a misleading true |
| `test_get_model_dependencies_returns_upstream_and_downstream_models` | Direct upstream dependencies of `full_model` include `incremental_model` |
| `test_model_impact_returns_transitive_dependencies` | `seed_model`'s transitive downstream impact reaches `full_model` |
| `test_get_job_status_rejects_unknown_job` | Asking for a job ID that was never issued raises `ToolError` |
| `test_start_plan_completes_as_a_background_job` | `start_plan` returns a job ID immediately and the job completes with the requested environment |
| `test_environment_health_reports_missing_environment` | A missing environment is reported as not existing and not healthy |
| `test_read_only_mode_rejects_mutating_tools` | With `SQLMESH_READ_ONLY=true`, `apply_plan`, writing `format`, and `run` are all refused even with `confirm=true` |
| `test_server_info_reports_project_and_result_limit` | `server_info` reports model count, the configured row limit, and the transport |
| `test_fetch_model_data_enforces_the_configured_row_limit` | Previews larger than `SQLMESH_MAX_RESULT_ROWS` are refused |
| `test_fetch_model_data_rejects_unknown_columns` | Asking to preview a column the model does not have is refused |
| `test_fetch_model_data_requires_opt_in_for_unmasked_values` | Unmasked previews are refused unless `SQLMESH_ALLOW_UNMASKED_PREVIEW` is set |
| `test_table_diff_enforces_the_global_row_limit` | Table-diff samples larger than `SQLMESH_MAX_RESULT_ROWS` are refused |
| `test_environment_allowlist_rejects_unapproved_environment` | With `SQLMESH_ALLOWED_ENVIRONMENTS` set, an environment outside the list is refused |
| `test_plan_requires_an_explicit_environment_when_allowlist_is_configured` | With an allowlist set, `plan` refuses to fall back to a default environment |
| `test_remote_http_binding_is_rejected_without_explicit_opt_in` | Binding HTTP to a non-loopback host without any bearer token refuses to start |
| `test_bearer_auth_middleware_rejects_missing_or_wrong_tokens` | A wrong bearer token gets a 401 and never reaches the MCP app |
| `test_bearer_auth_middleware_sets_named_client_identity` | A valid named-client token sets that client's ID and scopes for the request |
| `test_read_scope_cannot_apply_a_plan` | A client with only the `read` scope cannot call `apply_plan` |
| `test_audit_records_include_authenticated_client_identity` | Audit records carry the authenticated client ID |
| `test_approval_records_restore_with_original_ids_and_restrictive_permissions` | Persisted approvals reload with their original IDs and approvers, and the file has owner-only permissions |
| `test_format_check_reports_sql_files_without_writing_them` | `format` in check mode reports files that need formatting without changing them |
| `test_format_refuses_to_write_without_confirm` | Writing formatted files requires `confirm=true` |
| `test_get_model_raises_tool_error_with_the_real_message_for_unknown_model` | Looking up a nonexistent model raises `ToolError`, not a generic exception |
| `test_lineage_traces_column_to_upstream_model` | Column-level lineage correctly traces `full_model.num_orders` back to `incremental_model` |
| `test_run_test_passes_on_the_untouched_demo_project` | Unit tests run and pass against the unmodified demo project |
| `test_list_environments_is_empty_before_anything_is_applied` | No environments exist before any plan has been applied |
| `test_plan_previews_the_initial_environment_without_applying` | `plan()` shows all three models as new, normalizes their names to plain `schema.model` form, and does **not** apply anything |
| `test_apply_plan_refuses_without_confirm` | `apply_plan()` without `confirm=true` raises `ToolError`, nothing gets applied |
| `test_apply_plan_rejects_unknown_plan_id` | Applying a `plan_id` that was never previewed raises `ToolError` rather than silently doing nothing |
| `test_apply_plan_rejects_an_expired_cached_plan` | A previewed plan older than `SQLMESH_PLAN_TTL_SECONDS` can no longer be applied |
| `test_apply_plan_actually_applies_when_confirmed` | With `confirm=true`, the plan is actually applied and removed from the in-memory cache |
| `test_run_audit_passes_once_the_project_has_been_applied` | Audits pass against real, versioned data (previously **completely untested** — calling this against an unapplied project raises SQLMesh's own `ConfigError`, which the test now confirms is avoided by applying first) |
| `test_diff_environment_shows_no_diff_immediately_after_apply` | Diffing an environment right after applying it correctly shows no changes |
| `test_table_diff_returns_structured_equal_table_summary` | Diffing a table against itself returns a structured result with no schema changes and every row matching |
| `test_resolve_model_table_returns_deployed_table_and_view_names` | After deploying prod, the resolver returns the real physical table and virtual view as plain strings, and confirms the local files match what is deployed. This replaces a weaker check that let a method object slip through as the table name |
| `test_model_freshness_reports_last_processed_date_not_exclusive_end` | After deploying prod, the latest processed date is the day before the exclusive interval end, not the end itself |
| `test_fetch_model_data_masks_sensitive_columns_by_default` | Previewing `customer_email` returns `[REDACTED]` by default |
| `test_list_environments_shows_the_applied_environment` | Once a plan is applied, the environment shows up in `list_environments()` |
| `test_run_reports_nothing_to_do_immediately_after_apply` | Running right after `apply_plan` (which already backfilled everything) correctly reports `NOTHING_TO_DO`, not an error |
| `test_run_refuses_without_confirm` | Same `confirm=true` gate as `apply_plan`, verified independently for `run` |
| `test_profile_model_requires_an_applied_model` | Profiling a model with no physical snapshot yet raises `ToolError` with a clear "apply a plan first" message, not a raw DuckDB `CatalogException` |
| `test_profile_model_never_contains_a_literal_email` | `profile_model` on `incremental_model`'s synthetic `customer_email` column returns a generalized format signature (`aaaaa@aaaaaaa.aaa`) and numeric/null stats, but never the literal fabricated email value or even the constant `@example.com` suffix |
| `test_propose_cleansing_plan_tags_the_synthetic_email_column` | `customer_email` is tagged `PII:EMAIL`; `event_date` (a DATE column) is correctly tagged `none`, not a false-positive phone match; the returned `operation_vocabulary` includes `mask`/`drop_column` |
| `test_apply_cleansing_plan_refuses_without_confirm` | Same `confirm=true` gate as `apply_plan`/`run` |
| `test_apply_cleansing_plan_rejects_unknown_operation_before_touching_data` | A plan referencing an operation outside dataveil's closed vocabulary (e.g. `drop_table`) raises `ToolError` before any data is touched |
| `test_apply_cleansing_plan_masks_the_synthetic_email_column` | A `mask`/`hash` plan step actually rewrites `customer_email` to an md5 digest in the model's physical table, verified by reading it back |
| `test_profile_classify_and_apply_are_all_audit_logged` | A `profile_model` → `propose_cleansing_plan` → `apply_cleansing_plan` sequence appends exactly one `profile`/`classify`/`execute_plan` entry each to the audit log (an isolated `tmp_path` file via `DATAVEIL_AUDIT_LOG_PATH`), and the log never contains the literal email value. Runs before the masking tests below, since it needs `customer_email` still unmasked to see it classified `PII:EMAIL`. |
| `test_register_cleansing_plan_validates_the_plan_immediately` | Registering a plan with an unknown operation raises `ToolError` right away, before any approval step — a reviewer should never approve something that would fail later |
| `test_register_cleansing_plan_returns_an_unapproved_pending_plan` | A freshly registered plan comes back with a `plan_id` and `approved: False` |
| `test_approve_cleansing_plan_unknown_id_raises` | Approving a `plan_id` that was never registered raises `ToolError`, not a silent no-op |
| `test_apply_cleansing_plan_requires_plan_id_when_approval_is_required` | With `DATAVEIL_REQUIRE_PLAN_APPROVAL=true`, passing `plan` directly (the default-mode path) is refused — the server must be told to use `plan_id` instead |
| `test_apply_cleansing_plan_rejects_an_unapproved_plan_id` | A registered-but-not-yet-approved `plan_id` is refused, even with `confirm=true` — approval and `confirm=true` are two independent gates |
| `test_apply_cleansing_plan_rejects_a_plan_id_registered_for_a_different_model` | Passing a `plan_id` registered against `incremental_model` while specifying `model_name="full_model"` is refused, catching a caller mismatch rather than silently applying to the wrong table |
| `test_register_approve_and_apply_cleansing_plan_end_to_end` | The full gated flow: register → approve (by someone) → apply with `plan_id` + `confirm=true` actually masks `customer_email`, and the plan is discarded afterward — replaying the same `plan_id` is refused |
| `test_package_version_matches_pyproject` | The installed package's `__version__` matches `pyproject.toml`. An earlier hardcoded version string drifted two releases behind |

## `tests/test_protocol.py` — real MCP client over stdio

Spawns the server as a real subprocess and talks to it the way an actual MCP
client (Claude Desktop, etc.) would — a real JSON-RPC handshake, not a
Python function call. This is the file that caught the most important bug
found during development.

| Test | What it checks |
|---|---|
| `test_lists_all_thirty_eight_tools` | The server advertises exactly the thirty-eight tools it should, over the real protocol |
| `test_mutating_tools_are_flagged_destructive_and_not_read_only` | `apply_plan`, `run`, and `apply_cleansing_plan` all carry `destructive_hint=True`, `read_only_hint=False` in their MCP tool annotations — the signal a client uses to warn a user before calling them |
| `test_approve_cleansing_plan_is_neither_read_only_nor_destructive` | A third annotation shape: `approve_cleansing_plan` mutates server-side approval state (`read_only_hint=False`) but never touches real data (`destructive_hint=False`) |
| `test_async_run_and_cancel_are_flagged_as_mutating` | `start_run` is destructive, and `cancel_job` mutates server state without being destructive |
| `test_format_is_mutating_but_not_destructive` | `format` can change project files, so it is not read-only, but it never touches warehouse data |
| `test_read_only_tools_are_flagged_read_only` | Every other tool, including `profile_model`/`propose_cleansing_plan`/`register_cleansing_plan`, is correctly flagged `read_only_hint=True` |
| `test_list_models_call_round_trips_real_data` | A real tool call over stdio returns real model data, not just a well-formed empty response |
| `test_new_metadata_tools_return_structured_json_over_the_wire` | Every discovery tool returns valid JSON over the real protocol. A raw SQLMesh object in a result would only show up here |
| `test_lint_violations_do_not_corrupt_the_stdio_stream` | SQLMesh prints lint violations to its console; the stdio session still returns the result and keeps working |
| `test_lists_resources_and_prompts` | The `models` resource and the `explain_model` and `review_plan` prompts are advertised |
| `test_reads_model_resource_over_the_protocol` | Reading a model resource returns its metadata and columns |
| `test_gets_model_explanation_prompt_over_the_protocol` | The `explain_model` prompt is filled in with the requested model |
| `test_apply_plan_without_confirm_is_a_tool_error_with_the_real_message` | **The regression this file exists to catch.** Without raising `ToolError` specifically, the MCP SDK replaces *any* exception with the generic string `"Error executing tool <name>"` and drops the real message entirely — an agent calling `apply_plan` without `confirm=true` would see no indication of what to fix. This test confirms the actual "confirm=true" guidance reaches the client. |
| `test_get_model_for_unknown_model_is_a_tool_error_with_the_real_message` | Same check for SQLMesh's own error message ("Cannot find model...") — confirms the `_translate_errors` decorator correctly forwards `SQLMeshError` text instead of it being swallowed |
| `test_apply_cleansing_plan_without_confirm_is_a_tool_error_with_the_real_message` | Same regression check as `apply_plan`, for the new dataveil-backed tool — confirms `_translate_errors` also forwards `ExecutionError`'s "confirm=true" message over the wire |
| `test_approve_cleansing_plan_unknown_id_is_a_tool_error_with_the_real_message` | Same regression check for `ApprovalError` — confirms its "no pending plan" message reaches the client, not a generic failure |
| `test_register_cleansing_plan_rejects_unknown_operation_over_the_wire` | Confirms `PlanValidationError`'s "unknown operation" message survives the real protocol round trip too |
| `test_session_survives_a_tool_error_and_keeps_working` | A tool error doesn't crash the server process or corrupt the session — proven by making a real, successful call immediately after two failures |

Note: `test_protocol.py` deliberately never calls `apply_plan`/`apply_cleansing_plan` with `confirm=true` against `prod` — unlike `test_server.py`'s direct-call tests (each call clears `get_context`'s cache per test but still shares one real `db.db`), subprocess-spawned sessions here share that same file across the whole file, and an early protocol test actually applying a plan broke `test_server.py`'s later ordering-sensitive "nothing applied yet" assumptions when both files ran in one `pytest` session. Keep it that way, or give any such test its own isolated project directory.

## `tests/test_server.py` — large projects, edited files, and concurrent changes

| Test | What it proves |
|---|---|
| `test_list_models_filters_and_pages` | Search, kind, paging, and `include_columns` work, pages add up to the full list, and bad limits are refused |
| `test_list_models_filters_by_tag_and_owner` | Only models with the given tag or owner are returned |
| `test_project_edits_are_visible_without_a_restart` | Edited, added, and deleted models are seen by the next call, and unchanged files do not trigger a reload |
| `test_macro_edits_are_visible_without_a_restart` | Editing a Python macro changes the rendered query of a model that uses it |
| `test_a_broken_edit_is_reported_and_recovers` | A syntax error names the broken file on every call, and fixing it restores the server |
| `test_apply_plan_refuses_when_files_changed_after_the_preview` | An outdated preview is refused and applies nothing; a new preview works |
| `test_only_one_change_runs_at_a_time` | During a run, direct changes are refused, reads work, queued runs wait, and a queued run can be cancelled |
| `test_cancel_job_returns_for_a_finished_job` | Cancelling a finished job returns its status instead of deadlocking |
| `test_model_impact_handles_branches_and_ignores_siblings` | Upstream and downstream sets are exact for a model in the middle of the graph |
| `test_dependencies_are_found_across_catalogs` | Direct and transitive dependencies are found when models live in different catalogs |
| `test_get_model_dependencies_lists_downstream_models` | The downstream list is no longer always empty |
| `test_lineage_depth_follows_a_column_to_its_sources` | `depth` reaches every source column, with levels and parents, including a table outside the project |
| `test_lineage_depth_reports_where_it_stopped` | Depth limits, seed models, truncation, bad depths, and unknown columns are all reported |
| `test_project_overview_counts_models_and_ranks_by_use` | Counts and the most depended-on model are exact |
| `test_project_overview_caps_the_number_of_groups` | Many distinct groups cannot make the overview large |
| `test_missing_intervals_and_lint_results_can_be_paged` | Pages match the full result, and totals and pass/fail do not depend on the page |
| `test_list_jobs_hides_results_and_other_clients_jobs` | A client sees only its own jobs without `operate`, and results are never listed |
| `test_old_finished_jobs_are_forgotten_but_active_ones_are_kept` | Cleanup removes only old finished jobs |
| `test_plan_reports_how_risky_each_change_is` | Edited models are listed riskiest first with category and downstream count, and indirect changes are counted |

## `scripts/docker_smoke.py` — the container image in CI

The `docker` CI job builds the image, starts it with the demo project mounted
read-only and `SQLMESH_READ_ONLY=true`, and runs this script against the
HTTP endpoint. It checks that a request without a bearer token gets a 401,
that `list_models`, `get_config`, `server_info`, and `resolve_model_table`
succeed, and then that the container's healthcheck reports healthy. It exists
because the first Dockerfile failed every tool call: SQLMesh wrote its cache
into the read-only project mount. Run it locally against any running
container:

```bash
python scripts/docker_smoke.py http://127.0.0.1:8000/mcp <token>
```

## Why two files instead of one

Direct-call tests are fast and good at proving logic is right. They are
*not* sufficient on their own — this project's error-handling bug (tool
exceptions being silently replaced with a generic message unless they're a
specific SDK exception type) only exists at the protocol boundary, invisible
to any test that just calls the Python function and catches the exception
itself. Both layers are tested because each one catches a different class of
bug the other cannot see.
