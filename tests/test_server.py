"""Integration tests against the real demo SQLMesh project in examples/demo_project.

These call the underlying tool functions directly (not through the MCP
protocol layer -- see test_protocol.py for that) to keep them fast and
focused on our own logic.

See TEST_CASES.md for a plain-English index of every case covered here and
in test_protocol.py.
"""

import json
from pathlib import Path

import pytest
from mcp.server.mcpserver.exceptions import ToolError

DEMO_PROJECT = Path(__file__).parent.parent / "examples" / "demo_project"


@pytest.fixture(autouse=True)
def project_env(monkeypatch):
    monkeypatch.setenv("SQLMESH_PROJECT_PATH", str(DEMO_PROJECT))
    # The Context is cached; make sure each test starts with a fresh one.
    from sqlmesh_mcp.context import clear_context

    clear_context()
    yield
    clear_context()


# ---------------------------------------------------------------------------
# Read-only tools that don't require a prior plan/apply
# ---------------------------------------------------------------------------


def test_list_models_returns_the_demo_project_models():
    from sqlmesh_mcp.server import list_models

    models = list_models()
    names = {m["name"] for m in models}
    assert "sqlmesh_example.full_model" in names
    assert "sqlmesh_example.incremental_model" in names
    assert "sqlmesh_example.seed_model" in names

    full_model = next(m for m in models if m["name"] == "sqlmesh_example.full_model")
    assert full_model["kind"] == "FULL"
    assert "num_orders" in full_model["columns"]


def test_get_model_includes_rendered_query():
    from sqlmesh_mcp.server import get_model

    model = get_model("sqlmesh_example.incremental_model")
    assert model["kind"] == "INCREMENTAL_BY_TIME_RANGE"
    assert "seed_model" in model["query"]


def test_render_model_supports_execution_time():
    from sqlmesh_mcp.server import render_model

    rendered = render_model("sqlmesh_example.full_model", execution_time="2026-10-19")
    assert rendered["model"] == "sqlmesh_example.full_model"
    assert "incremental_model" in rendered["query"]


FAKE_SECRET = "sqlmesh-mcp-test-secret"


@pytest.fixture
def extended_project(tmp_path, monkeypatch):
    """A copy of the demo project with discovery edge cases and a secret-bearing gateway.

    Adds an inline audit plus a built-in audit on a new model, a unit test in
    a nested folder with a .yml extension, and a second gateway whose
    connection settings contain a fake secret that must never leave the server.
    """
    import shutil

    from sqlmesh_mcp.context import clear_context

    root = tmp_path / "project"
    shutil.copytree(DEMO_PROJECT, root, ignore=shutil.ignore_patterns(".cache", "logs"))
    config = (root / "config.yaml").read_text()
    # SQLMesh reuses DuckDB connections by configured path within a process, so
    # a relative "db.db" here would be the same database the other tests use.
    assert "database: db.db" in config
    config = config.replace("database: db.db", f"database: {root / 'db.db'}")
    config = config.replace(
        "default_gateway: duckdb",
        "  warehouse:\n"
        "    connection:\n"
        "      type: duckdb\n"
        f"      database: {FAKE_SECRET}-warehouse.db\n"
        "      connector_config:\n"
        f"        password: {FAKE_SECRET}\n"
        "\n"
        "default_gateway: duckdb",
    )
    (root / "config.yaml").write_text(config)
    (root / "models" / "inline_audit_model.sql").write_text(
        "MODEL (\n"
        "  name sqlmesh_example.inline_audit_model,\n"
        "  kind VIEW,\n"
        "  audits (assert_item_id_present, not_null(columns := (item_id)))\n"
        ");\n\n"
        "SELECT item_id FROM sqlmesh_example.full_model;\n\n"
        "AUDIT (name assert_item_id_present);\n"
        "SELECT * FROM @this_model WHERE item_id IS NULL;\n"
    )
    (root / "tests" / "nested").mkdir()
    (root / "tests" / "nested" / "test_inline.yml").write_text(
        "test_inline_audit_model:\n"
        "  model: sqlmesh_example.inline_audit_model\n"
        "  inputs:\n"
        "    sqlmesh_example.full_model:\n"
        "      rows:\n"
        "        - item_id: 1\n"
        "          num_orders: 2\n"
        "  outputs:\n"
        "    query:\n"
        "      rows:\n"
        "        - item_id: 1\n"
    )
    monkeypatch.setenv("SQLMESH_PROJECT_PATH", str(root))
    clear_context()
    return root


def test_list_audits_reports_project_audit_files_and_their_models():
    from sqlmesh_mcp.server import list_audits

    assert list_audits() == [
        {
            "name": "assert_positive_order_ids",
            "kind": "project",
            "path": str(DEMO_PROJECT / "audits" / "assert_positive_order_ids.sql"),
            "models": ["sqlmesh_example.full_model"],
        }
    ]


def test_list_audits_includes_inline_and_built_in_audits(extended_project):
    from sqlmesh_mcp.server import list_audits

    audits = {audit["name"]: audit for audit in list_audits()}
    inline = audits["assert_item_id_present"]
    assert inline["kind"] == "inline"
    assert inline["path"] == str(extended_project / "models" / "inline_audit_model.sql")
    assert inline["models"] == ["sqlmesh_example.inline_audit_model"]
    assert audits["not_null"]["kind"] == "built_in"
    assert audits["not_null"]["path"] is None
    assert audits["assert_positive_order_ids"]["kind"] == "project"


def test_list_tests_reports_demo_unit_tests():
    from sqlmesh_mcp.server import list_tests

    assert list_tests() == [
        {
            "name": "test_example_full_model",
            "path": str(DEMO_PROJECT / "tests" / "test_full_model.yaml"),
            "model": "sqlmesh_example.full_model",
        }
    ]


def test_list_tests_finds_nested_yml_files_and_filters_by_model(extended_project):
    from sqlmesh_mcp.server import list_tests

    names = {test["name"] for test in list_tests()}
    assert names == {"test_example_full_model", "test_inline_audit_model"}
    filtered = list_tests("sqlmesh_example.inline_audit_model")
    assert filtered == [
        {
            "name": "test_inline_audit_model",
            "path": str(extended_project / "tests" / "nested" / "test_inline.yml"),
            "model": "sqlmesh_example.inline_audit_model",
        }
    ]


def test_get_config_reports_only_allowlisted_fields(extended_project):
    from sqlmesh_mcp.server import get_config

    config = get_config()
    assert config["default_gateway"] == "duckdb"
    assert config["gateways"] == {
        "duckdb": {"connection_type": "duckdb"},
        "warehouse": {"connection_type": "duckdb"},
    }
    assert config["model_defaults"]["dialect"] == "duckdb"


def test_no_metadata_tool_leaks_connection_secrets(extended_project):
    from sqlmesh_mcp.server import (
        get_config,
        get_model,
        list_audits,
        list_models,
        list_tests,
        render_model,
        server_info,
    )

    outputs = [
        get_config(),
        server_info(),
        list_models(),
        get_model("sqlmesh_example.full_model"),
        render_model("sqlmesh_example.full_model"),
        list_audits(),
        list_tests(),
    ]
    serialized = json.dumps(outputs, default=str)
    assert FAKE_SECRET not in serialized
    assert "connector_config" not in serialized


def test_resolve_model_table_reports_an_undeployed_environment():
    from sqlmesh_mcp.server import resolve_model_table

    result = resolve_model_table("sqlmesh_example.full_model", "never_applied_env")
    assert result["environment_exists"] is False
    assert result["deployed"] is False
    assert result["physical_table"] is None
    assert result["virtual_view"] is None
    assert result["physical_schema"] == "sqlmesh__sqlmesh_example"


def test_model_freshness_reports_unsupported_for_models_without_time_column():
    from sqlmesh_mcp.server import model_freshness

    result = model_freshness("sqlmesh_example.full_model")
    assert result["supported"] is False


def test_model_freshness_reports_nothing_processed_before_deployment():
    from sqlmesh_mcp.server import model_freshness

    result = model_freshness("sqlmesh_example.incremental_model", "never_applied_env")
    assert result["supported"] is True
    assert result["time_column"] == "event_date"
    assert result["deployed"] is False
    assert result["latest_processed_date"] is None
    assert result["has_gaps"] is None


def test_model_freshness_reports_gaps_in_processed_history(extended_project):
    from sqlmesh.utils.date import to_timestamp

    from sqlmesh_mcp.context import get_context
    from sqlmesh_mcp.server import apply_plan, model_freshness, plan

    name = "sqlmesh_example.incremental_model"
    apply_plan(plan(environment="prod")["plan_id"], confirm=True)
    before = model_freshness(name)
    assert before["has_gaps"] is False

    ctx = get_context()
    snapshot = ctx.get_snapshot(name, raise_if_missing=True)
    february = (to_timestamp("2020-02-01"), to_timestamp("2020-03-01"))
    ctx.state_sync.remove_intervals([(snapshot, february)])

    after = model_freshness(name)
    assert before["gaps"] == []
    assert after["has_gaps"] is True
    assert after["gap_count"] == 1
    assert after["gaps"] == [
        {"from": "2020-02-01T00:00:00+00:00", "until": "2020-03-01T00:00:00+00:00"}
    ]
    assert after["processed_from"] == before["processed_from"]
    assert after["latest_processed_date"] == before["latest_processed_date"]


def test_list_missing_intervals_reports_unprocessed_ranges(extended_project):
    from sqlmesh.utils.date import to_timestamp

    from sqlmesh_mcp.context import get_context
    from sqlmesh_mcp.server import apply_plan, list_missing_intervals, plan

    name = "sqlmesh_example.incremental_model"
    apply_plan(plan(environment="prod")["plan_id"], confirm=True)
    assert list_missing_intervals(model_name=name)["up_to_date"] is True

    ctx = get_context()
    snapshot = ctx.get_snapshot(name, raise_if_missing=True)
    february = (to_timestamp("2020-02-01"), to_timestamp("2020-03-01"))
    ctx.state_sync.remove_intervals([(snapshot, february)])

    result = list_missing_intervals()
    assert result["up_to_date"] is False
    assert result["models"] == [
        {
            "model": name,
            "interval_count": 29,
            "range_count": 1,
            "ranges": [{"from": "2020-02-01T00:00:00+00:00", "until": "2020-03-01T00:00:00+00:00"}],
        }
    ]
    assert list_missing_intervals(model_name="sqlmesh_example.full_model")["models"] == []


def test_list_missing_intervals_rejects_unknown_and_disallowed_environments(monkeypatch):
    from sqlmesh_mcp.server import list_missing_intervals

    with pytest.raises(ToolError, match="was not found"):
        list_missing_intervals("never_applied_env")
    monkeypatch.setenv("SQLMESH_ALLOWED_ENVIRONMENTS", "staging")
    with pytest.raises(ToolError):
        list_missing_intervals("prod")


def test_evaluate_model_runs_unplanned_changes_with_a_row_cap_and_masking(extended_project):
    from sqlmesh_mcp.context import get_context
    from sqlmesh_mcp.server import apply_plan, evaluate_model, plan

    apply_plan(plan(environment="prod")["plan_id"], confirm=True)
    path = extended_project / "models" / "incremental_model.sql"
    original = path.read_text()
    changed = original.replace("'@example.com'", "'@changed.example'").replace(
        "  item_id,", "  item_id + 1000 AS item_id,"
    )
    assert "item_id + 1000" in changed
    path.write_text(changed)

    name = "sqlmesh_example.incremental_model"
    result = evaluate_model(name, start="2020-01-01", end="2020-01-31", limit=2)
    assert len(result["rows"]) == 2
    assert all(row["item_id"] > 1000 for row in result["rows"])
    assert all(row["customer_email"] == "[REDACTED]" for row in result["rows"])
    # Nothing was saved: the deployed table still has the original values.
    deployed = get_context().fetchdf(f"SELECT MAX(item_id) AS item_id FROM {name}")
    assert deployed["item_id"][0] < 1000


def test_evaluate_model_enforces_preview_limits(monkeypatch):
    from sqlmesh_mcp.server import evaluate_model

    monkeypatch.setenv("SQLMESH_MAX_RESULT_ROWS", "5")
    monkeypatch.delenv("SQLMESH_ALLOW_UNMASKED_PREVIEW", raising=False)
    with pytest.raises(ToolError, match="between 1 and 5"):
        evaluate_model("sqlmesh_example.full_model", limit=6)
    with pytest.raises(ToolError, match="SQLMESH_ALLOW_UNMASKED_PREVIEW"):
        evaluate_model("sqlmesh_example.full_model", limit=1, mask_sensitive=False)


def test_evaluate_model_refuses_models_that_could_have_side_effects(extended_project):
    from sqlmesh_mcp.server import evaluate_model

    (extended_project / "models" / "side_effect_model.sql").write_text(
        "MODEL (name sqlmesh_example.side_effect_model, kind FULL);\n\n"
        "CREATE TABLE should_never_exist (id INT);\n\n"
        "SELECT 1 AS id;\n"
    )
    with pytest.raises(ToolError, match="pre- or post-statements"):
        evaluate_model("sqlmesh_example.side_effect_model")
    with pytest.raises(ToolError, match="not a SQL model"):
        evaluate_model("sqlmesh_example.seed_model")


def test_evaluate_model_hides_raw_warehouse_errors(extended_project):
    from sqlmesh_mcp.server import evaluate_model

    (extended_project / "models" / "broken_model.sql").write_text(
        "MODEL (name sqlmesh_example.broken_model, kind FULL, columns (id INT));\n\n"
        f"SELECT CAST('{FAKE_SECRET}' AS INT) AS id;\n"
    )
    with pytest.raises(ToolError, match="could not evaluate") as error:
        evaluate_model("sqlmesh_example.broken_model")
    assert FAKE_SECRET not in str(error.value)


def test_lint_models_passes_on_the_demo_project():
    from sqlmesh_mcp.server import lint_models

    assert lint_models() == {
        "linter_enabled": True,
        "passed": True,
        "violation_count": 0,
        "violations": [],
    }


def test_lint_models_reports_violations_and_filters_by_model(extended_project):
    from sqlmesh_mcp.server import lint_models, list_models

    path = extended_project / "models" / "star_model.sql"
    path.write_text(
        "MODEL (name sqlmesh_example.star_model, kind VIEW, columns (id INT));\n\n"
        "SELECT * FROM some_schema.unknown_table;\n"
    )
    result = lint_models("sqlmesh_example.star_model")
    assert result["passed"] is False
    violation = result["violations"][0]
    assert violation["model"] == "sqlmesh_example.star_model"
    assert violation["rule"] == "invalidselectstarexpansion"
    assert violation["level"] == "error"
    assert violation["path"] == str(path)
    assert lint_models("sqlmesh_example.full_model")["passed"] is True
    # Linting one model must not shrink the shared cached context.
    assert len(list_models()) == 5


def test_lint_models_says_when_the_linter_is_disabled(extended_project):
    from sqlmesh_mcp.server import lint_models

    config = extended_project / "config.yaml"
    text = config.read_text()
    assert "enabled: true" in text
    config.write_text(text.replace("enabled: true", "enabled: false"))
    assert lint_models() == {
        "linter_enabled": False,
        "passed": None,
        "violation_count": 0,
        "violations": [],
    }


def test_get_model_dependencies_returns_upstream_and_downstream_models():
    from sqlmesh_mcp.server import get_model_dependencies

    dependencies = get_model_dependencies("sqlmesh_example.full_model")
    assert dependencies["model"] == "sqlmesh_example.full_model"
    assert any("incremental_model" in name for name in dependencies["upstream"])


def test_model_impact_returns_transitive_dependencies():
    from sqlmesh_mcp.server import model_impact

    impact = model_impact("sqlmesh_example.seed_model")
    assert any("full_model" in name for name in impact["downstream"])


def test_get_job_status_rejects_unknown_job():
    from sqlmesh_mcp.server import get_job_status

    with pytest.raises(ToolError, match="No job"):
        get_job_status("not-a-real-job")


def test_start_plan_completes_as_a_background_job():
    from time import monotonic, sleep

    from sqlmesh_mcp.server import get_job_status, start_plan

    submitted = start_plan(environment="background_check")
    deadline = monotonic() + 5
    status = get_job_status(submitted["job_id"])
    while status["status"] in {"queued", "running"} and monotonic() < deadline:
        sleep(0.02)
        status = get_job_status(submitted["job_id"])
    assert status["status"] == "completed"
    assert status["result"]["environment"] == "background_check"


def test_environment_health_reports_missing_environment():
    from sqlmesh_mcp.server import environment_health

    result = environment_health("not_created")
    assert result == {"environment": "not_created", "exists": False, "healthy": False}


def test_read_only_mode_rejects_mutating_tools(monkeypatch):
    from sqlmesh_mcp.server import apply_plan, format, run

    monkeypatch.setenv("SQLMESH_READ_ONLY", "true")
    with pytest.raises(ToolError, match="SQLMESH_READ_ONLY"):
        apply_plan("fake", confirm=True)
    with pytest.raises(ToolError, match="SQLMESH_READ_ONLY"):
        format(check=False, confirm=True)
    with pytest.raises(ToolError, match="SQLMESH_READ_ONLY"):
        run(environment="prod", confirm=True)


def test_server_info_reports_project_and_result_limit(monkeypatch):
    from sqlmesh_mcp.server import server_info

    monkeypatch.setenv("SQLMESH_MAX_RESULT_ROWS", "7")
    info = server_info()
    assert info["model_count"] == 3
    assert info["max_result_rows"] == 7
    assert info["transport"] == "stdio"


def test_fetch_model_data_enforces_the_configured_row_limit(monkeypatch):
    from sqlmesh_mcp.server import fetch_model_data

    monkeypatch.setenv("SQLMESH_MAX_RESULT_ROWS", "1")
    with pytest.raises(ToolError, match="between 1 and 1"):
        fetch_model_data("sqlmesh_example.seed_model", limit=2)


def test_fetch_model_data_rejects_unknown_columns():
    from sqlmesh_mcp.server import fetch_model_data

    with pytest.raises(ToolError, match="Unknown preview columns"):
        fetch_model_data("sqlmesh_example.seed_model", columns=["not_a_column"])


def test_fetch_model_data_requires_opt_in_for_unmasked_values():
    from sqlmesh_mcp.server import fetch_model_data

    with pytest.raises(ToolError, match="ALLOW_UNMASKED_PREVIEW"):
        fetch_model_data("sqlmesh_example.seed_model", mask_sensitive=False)


def test_table_diff_enforces_the_global_row_limit(monkeypatch):
    from sqlmesh_mcp.server import table_diff

    monkeypatch.setenv("SQLMESH_MAX_RESULT_ROWS", "1")
    with pytest.raises(ToolError, match="between 1 and 1"):
        table_diff("source", "target", limit=2)


def test_environment_allowlist_rejects_unapproved_environment(monkeypatch):
    from sqlmesh_mcp.server import diff_environment

    monkeypatch.setenv("SQLMESH_ALLOWED_ENVIRONMENTS", "prod,staging")
    with pytest.raises(ToolError, match="not allowed"):
        diff_environment("development")


def test_plan_requires_an_explicit_environment_when_allowlist_is_configured(monkeypatch):
    from sqlmesh_mcp.server import plan

    monkeypatch.setenv("SQLMESH_ALLOWED_ENVIRONMENTS", "prod,staging")
    with pytest.raises(ToolError, match="explicit environment"):
        plan()


def test_remote_http_binding_is_rejected_without_explicit_opt_in(monkeypatch):
    from sqlmesh_mcp import server as server_module

    monkeypatch.setenv("MCP_TRANSPORT", "streamable-http")
    monkeypatch.setenv("MCP_HOST", "0.0.0.0")
    monkeypatch.delenv("MCP_ALLOW_REMOTE_UNAUTHENTICATED", raising=False)
    with pytest.raises(ValueError, match="requires MCP_AUTH_TOKEN"):
        server_module.main()


async def test_bearer_auth_middleware_rejects_missing_or_wrong_tokens():
    from sqlmesh_mcp.server import _BearerAuthMiddleware

    called = False

    async def app(scope, receive, send):
        nonlocal called
        called = True

    responses = []

    async def send(message):
        responses.append(message)

    middleware = _BearerAuthMiddleware(
        app,
        {"client": {"token": "secret-token", "scopes": {"read"}, "expires_at": None}},
    )
    scope = {"type": "http", "headers": [(b"authorization", b"Bearer wrong-token")]}
    await middleware(scope, None, send)
    assert responses[0]["status"] == 401
    assert called is False


async def test_bearer_auth_middleware_sets_named_client_identity():
    from sqlmesh_mcp.server import _AUTH_CONTEXT, _BearerAuthMiddleware

    observed = {}

    async def app(scope, receive, send):
        observed.update(_AUTH_CONTEXT.get() or {})

    async def send(message):
        return None

    middleware = _BearerAuthMiddleware(
        app,
        {"analyst": {"token": "analyst-token", "scopes": {"read"}, "expires_at": None}},
    )
    scope = {"type": "http", "headers": [(b"authorization", b"Bearer analyst-token")]}
    await middleware(scope, None, send)
    assert observed == {"client_id": "analyst", "scopes": {"read"}}


def test_read_scope_cannot_apply_a_plan():
    import sqlmesh_mcp.server as server_module
    from sqlmesh_mcp.server import apply_plan

    token = server_module._AUTH_CONTEXT.set({"client_id": "analyst", "scopes": {"read"}})
    try:
        with pytest.raises(ToolError, match="lacks scope 'mutate'"):
            apply_plan("not-a-real-plan", confirm=True)
    finally:
        server_module._AUTH_CONTEXT.reset(token)


def test_audit_records_include_authenticated_client_identity(tmp_path, monkeypatch):
    import sqlmesh_mcp.server as server_module

    monkeypatch.setenv("DATAVEIL_AUDIT_LOG_PATH", str(tmp_path / "audit.jsonl"))
    token = server_module._AUTH_CONTEXT.set({"client_id": "auditor", "scopes": {"read"}})
    try:
        server_module._record_audit("test", "model", {"ok": True})
    finally:
        server_module._AUTH_CONTEXT.reset(token)
    assert server_module._audit_log().read_all()[0].detail["client_id"] == "auditor"


def test_approval_records_restore_with_original_ids_and_restrictive_permissions(
    tmp_path, monkeypatch
):
    from dataveil.core.approval import PendingPlan

    import sqlmesh_mcp.server as server_module

    approval_path = tmp_path / "approvals.json"
    monkeypatch.setenv("DATAVEIL_APPROVALS_PATH", str(approval_path))
    original_records = dict(server_module._PLAN_REGISTRY._plans)
    try:
        server_module._PLAN_REGISTRY._plans.clear()
        pending = PendingPlan(
            id="durable-plan",
            table="sqlmesh_example.full_model",
            plan=[],
            created_at=1.0,
            approved=True,
            approved_by="reviewer",
            approved_at=2.0,
        )
        server_module._PLAN_REGISTRY._plans[pending.id] = pending
        server_module._persist_approvals()
        server_module._PLAN_REGISTRY._plans.clear()
        server_module._load_approvals()
        restored = server_module._PLAN_REGISTRY.get("durable-plan")
        assert restored is not None
        assert restored.approved_by == "reviewer"
        assert approval_path.stat().st_mode & 0o777 == 0o600
    finally:
        server_module._PLAN_REGISTRY._plans.clear()
        server_module._PLAN_REGISTRY._plans.update(original_records)


def test_get_model_raises_tool_error_with_the_real_message_for_unknown_model():
    from sqlmesh_mcp.server import get_model

    with pytest.raises(ToolError, match="does_not_exist"):
        get_model("sqlmesh_example.does_not_exist")


def test_lineage_traces_column_to_upstream_model():
    from sqlmesh_mcp.server import lineage

    deps = lineage("sqlmesh_example.full_model", "num_orders")
    # num_orders = COUNT(DISTINCT id) from incremental_model -- id should show up
    # somewhere in the dependency map's values.
    all_upstream_cols = {col for cols in deps.values() for col in cols}
    assert any("id" in col for col in all_upstream_cols) or any(
        "incremental_model" in key for key in deps
    )


def test_run_test_passes_on_the_untouched_demo_project():
    from sqlmesh_mcp.server import run_test

    result = run_test()
    assert result["success"] is True
    assert result["tests_run"] >= 1
    assert result["failures"] == []
    assert result["errors"] == []


def test_format_check_reports_sql_files_without_writing_them():
    from sqlmesh_mcp.server import format

    result = format()
    assert result == {
        "check": True,
        "formatted": False,
        "needs_formatting": True,
    }


def test_format_refuses_to_write_without_confirm():
    from sqlmesh_mcp.server import format

    with pytest.raises(ToolError, match="confirm=true"):
        format(check=False)


def test_list_environments_is_empty_before_anything_is_applied():
    from sqlmesh_mcp.server import list_environments

    assert list_environments() == []


def test_profile_model_requires_an_applied_model():
    from sqlmesh_mcp.server import profile_model

    with pytest.raises(ToolError):
        profile_model("sqlmesh_example.incremental_model")


# ---------------------------------------------------------------------------
# plan() / apply_plan() -- the two-step preview/confirm flow
# ---------------------------------------------------------------------------


def test_plan_previews_the_initial_environment_without_applying():
    from sqlmesh_mcp.server import _PLAN_CACHE, plan

    result = plan(environment="dev")
    assert result["plan_id"]
    assert result["environment"] == "dev"
    # A brand new project planned against a fresh env should show every model as new,
    # normalized to the same plain 'schema.model' form list_models/get_model use.
    assert set(result["added_models"]) >= {
        "sqlmesh_example.full_model",
        "sqlmesh_example.incremental_model",
        "sqlmesh_example.seed_model",
    }
    # Nothing should have been applied -- the plan is only cached, not run.
    assert result["plan_id"] in _PLAN_CACHE
    assert _PLAN_CACHE[result["plan_id"]]["environment"] == "dev"
    assert _PLAN_CACHE[result["plan_id"]]["project_path"]


def test_apply_plan_refuses_without_confirm():
    from sqlmesh_mcp.server import apply_plan, plan

    p = plan(environment="dev_confirm_check")
    with pytest.raises(ToolError, match="confirm=true"):
        apply_plan(p["plan_id"], confirm=False)


def test_apply_plan_rejects_unknown_plan_id():
    from sqlmesh_mcp.server import apply_plan

    with pytest.raises(ToolError, match="No cached plan"):
        apply_plan("not-a-real-plan-id", confirm=True)


def test_apply_plan_rejects_an_expired_cached_plan(monkeypatch):
    import sqlmesh_mcp.server as server_module
    from sqlmesh_mcp.server import _PLAN_CACHE, apply_plan, plan

    result = plan(environment="expired_check")
    created_at = _PLAN_CACHE[result["plan_id"]]["created_at"]
    monkeypatch.setattr(server_module.time, "time", lambda: created_at + 901)
    with pytest.raises(ToolError, match="expired"):
        apply_plan(result["plan_id"], confirm=True)


def test_apply_plan_actually_applies_when_confirmed():
    from sqlmesh_mcp.server import _PLAN_CACHE, apply_plan, plan

    p = plan(environment="dev_apply_check")
    result = apply_plan(p["plan_id"], confirm=True)
    assert result["applied"] is True
    assert p["plan_id"] not in _PLAN_CACHE


# ---------------------------------------------------------------------------
# Tools that only make sense once a plan has actually been applied --
# run_audit and diff_environment were previously completely untested; calling
# either against an unversioned project raises a SQLMeshError (confirmed
# manually: "Cannot audit ... it has not been versioned yet. Apply a plan
# first."), so these fixtures apply a real plan before exercising them.
# ---------------------------------------------------------------------------


@pytest.fixture
def applied_prod_env():
    """Plans and applies against 'prod' so audits/diffs/runs have real, versioned data."""
    from sqlmesh_mcp.server import apply_plan, plan

    p = plan(environment="prod")
    apply_plan(p["plan_id"], confirm=True)
    return "prod"


def test_run_audit_passes_once_the_project_has_been_applied(applied_prod_env):
    from sqlmesh_mcp.server import run_audit

    result = run_audit()
    assert result["passed"] is True


def test_diff_environment_shows_no_diff_immediately_after_apply(applied_prod_env):
    from sqlmesh_mcp.server import diff_environment

    result = diff_environment(applied_prod_env)
    assert result == {"environment": "prod", "has_diff": False}


def test_table_diff_returns_structured_equal_table_summary(applied_prod_env):
    from sqlmesh_mcp.server import table_diff

    result = table_diff(
        "sqlmesh_example.full_model",
        "sqlmesh_example.full_model",
        on=["item_id"],
    )
    assert result["source"] == "sqlmesh_example.full_model"
    assert result["target"] == "sqlmesh_example.full_model"
    assert len(result["diffs"]) == 1
    diff = result["diffs"][0]
    assert diff["key_columns"] == ["item_id"]
    assert diff["schema"]["added"] == {}
    assert diff["schema"]["removed"] == {}
    assert diff["schema"]["modified"] == {}
    assert diff["rows"]["full_match_count"] == diff["rows"]["source_count"]


def test_list_environments_shows_the_applied_environment(applied_prod_env):
    from sqlmesh_mcp.server import list_environments

    envs = list_environments()
    names = {e["name"] for e in envs}
    assert "prod" in names


def test_resolve_model_table_returns_deployed_table_and_view_names(applied_prod_env):
    from sqlmesh_mcp.server import resolve_model_table

    result = resolve_model_table("sqlmesh_example.full_model", applied_prod_env)
    assert result["environment_exists"] is True
    assert result["deployed"] is True
    assert isinstance(result["physical_table"], str)
    assert result["physical_table"].startswith(
        "db.sqlmesh__sqlmesh_example.sqlmesh_example__full_model__"
    )
    assert result["virtual_view"] == "db.sqlmesh_example.full_model"
    assert result["local_physical_table"] == result["physical_table"]
    assert result["local_matches_deployed"] is True
    json.dumps(result)


def test_model_freshness_reports_last_processed_date_not_exclusive_end(applied_prod_env):
    import datetime

    from sqlmesh_mcp.server import model_freshness

    result = model_freshness("sqlmesh_example.incremental_model", applied_prod_env)
    assert result["deployed"] is True
    assert result["interval_count"] >= 1
    assert result["has_gaps"] is False
    assert result["processed_from"].startswith("2020-01-01")
    processed_until = datetime.datetime.fromisoformat(result["processed_until"])
    # Daily intervals end at midnight (exclusive), so the last processed date is the day before.
    assert processed_until.time() == datetime.time(0, 0)
    expected = (processed_until - datetime.timedelta(days=1)).date().isoformat()
    assert result["latest_processed_date"] == expected


def test_run_reports_nothing_to_do_immediately_after_apply(applied_prod_env):
    """apply_plan already backfilled every interval, so a run right after has nothing due."""
    from sqlmesh_mcp.server import run

    result = run(environment=applied_prod_env, confirm=True)
    assert result["status"] == "NOTHING_TO_DO"


def test_run_refuses_without_confirm(applied_prod_env):
    from sqlmesh_mcp.server import run

    with pytest.raises(ToolError, match="confirm=true"):
        run(environment=applied_prod_env, confirm=False)


# ---------------------------------------------------------------------------
# profile_model / propose_cleansing_plan / apply_cleansing_plan -- dataveil's
# aggregate-only profiling + plan-based cleansing, wired in as new tools.
# incremental_model.sql has a synthetic 'customer_email' column added
# specifically for this demo (see the model's comment).
# ---------------------------------------------------------------------------


def test_profile_model_never_contains_a_literal_email(applied_prod_env):
    from sqlmesh_mcp.server import profile_model

    profile = profile_model("sqlmesh_example.incremental_model")
    assert profile["row_count"] > 0
    columns = {c["name"]: c for c in profile["columns"]}
    assert "customer_email" in columns
    assert columns["customer_email"]["format_signatures"]

    serialized = json.dumps(profile)
    assert "user1@example.com" not in serialized
    assert "@example.com" not in serialized  # not even the constant suffix


def test_fetch_model_data_masks_sensitive_columns_by_default(applied_prod_env):
    from sqlmesh_mcp.server import fetch_model_data

    result = fetch_model_data(
        "sqlmesh_example.incremental_model",
        limit=1,
        columns=["customer_email"],
    )
    assert result["masked"] is True
    assert result["rows"][0]["customer_email"] == "[REDACTED]"


def test_propose_cleansing_plan_tags_the_synthetic_email_column(applied_prod_env):
    from sqlmesh_mcp.server import propose_cleansing_plan

    proposal = propose_cleansing_plan("sqlmesh_example.incremental_model")
    assert proposal["model"] == "sqlmesh_example.incremental_model"
    tags = {c["column"]: c["tag"] for c in proposal["classifications"]}
    assert tags["customer_email"] == "PII:EMAIL"
    assert tags["event_date"] == "none"  # a DATE column, not a false-positive phone match
    assert "mask" in proposal["operation_vocabulary"]
    assert "drop_column" in proposal["operation_vocabulary"]


def test_profile_classify_and_apply_are_all_audit_logged(applied_prod_env, tmp_path, monkeypatch):
    """Runs before the masking tests below -- it needs customer_email still
    unmasked to see PII:EMAIL classified, and it masks it itself here."""
    from dataveil.audit import AuditLog

    from sqlmesh_mcp.server import apply_cleansing_plan, profile_model, propose_cleansing_plan

    log_path = tmp_path / "audit.jsonl"
    monkeypatch.setenv("DATAVEIL_AUDIT_LOG_PATH", str(log_path))

    profile_model("sqlmesh_example.incremental_model")
    proposal = propose_cleansing_plan("sqlmesh_example.incremental_model")
    tags = {c["column"]: c["tag"] for c in proposal["classifications"]}
    assert tags["customer_email"] == "PII:EMAIL"
    mask_plan = [
        {
            "operation": "mask",
            "column": "customer_email",
            "params": {"method": "hash"},
            "rationale": "x",
        }
    ]
    apply_cleansing_plan("sqlmesh_example.incremental_model", mask_plan, confirm=True)

    events = AuditLog(log_path).read_all()
    kinds = [e.kind for e in events]
    assert kinds == ["profile", "classify", "execute_plan"]
    assert all(e.table == "sqlmesh_example.incremental_model" for e in events)
    # never a literal value -- just counts/tags/operation references
    serialized = json.dumps([e.to_dict() for e in events])
    assert "user1@example.com" not in serialized


def test_apply_cleansing_plan_refuses_without_confirm(applied_prod_env):
    from sqlmesh_mcp.server import apply_cleansing_plan

    with pytest.raises(ToolError, match="confirm=true"):
        apply_cleansing_plan("sqlmesh_example.incremental_model", [], confirm=False)


def test_apply_cleansing_plan_rejects_unknown_operation_before_touching_data(applied_prod_env):
    from sqlmesh_mcp.server import apply_cleansing_plan

    bad_plan = [
        {
            "operation": "drop_table",  # not in the vocabulary
            "column": "customer_email",
            "params": {},
            "rationale": "x",
        }
    ]
    with pytest.raises(ToolError, match="unknown operation"):
        apply_cleansing_plan("sqlmesh_example.incremental_model", bad_plan, confirm=True)


def test_apply_cleansing_plan_masks_the_synthetic_email_column(applied_prod_env):
    from sqlmesh_mcp.context import get_context
    from sqlmesh_mcp.server import apply_cleansing_plan

    plan = [
        {
            "operation": "mask",
            "column": "customer_email",
            "params": {"method": "hash"},
            "rationale": "PII:EMAIL detected at match_rate=1.0",
        }
    ]
    result = apply_cleansing_plan("sqlmesh_example.incremental_model", plan, confirm=True)
    assert result["applied_steps"][0]["operation"] == "mask"

    ctx = get_context()
    df = ctx.fetchdf("SELECT customer_email FROM sqlmesh_example.incremental_model LIMIT 1")
    value = df["customer_email"].iloc[0]
    assert value != "user1@example.com"
    assert len(value) == 32  # md5 hex digest


# ---------------------------------------------------------------------------
# register_cleansing_plan / approve_cleansing_plan -- the optional
# approval-gated path in front of apply_cleansing_plan, enabled by
# DATAVEIL_REQUIRE_PLAN_APPROVAL. Off by default (the tests above never set
# it), so apply_cleansing_plan keeps accepting a plan directly unless a
# server opts into this.
# ---------------------------------------------------------------------------

MASK_PLAN = [
    {
        "operation": "mask",
        "column": "customer_email",
        "params": {"method": "hash"},
        "rationale": "PII:EMAIL",
    }
]


def test_register_cleansing_plan_validates_the_plan_immediately(applied_prod_env):
    from sqlmesh_mcp.server import register_cleansing_plan

    bad_plan = [
        {"operation": "drop_table", "column": "customer_email", "params": {}, "rationale": "x"}
    ]
    with pytest.raises(ToolError, match="unknown operation"):
        register_cleansing_plan("sqlmesh_example.incremental_model", bad_plan)


def test_register_cleansing_plan_returns_an_unapproved_pending_plan(applied_prod_env):
    from sqlmesh_mcp.server import register_cleansing_plan

    result = register_cleansing_plan("sqlmesh_example.incremental_model", MASK_PLAN)
    assert result["plan_id"]
    assert result["model"] == "sqlmesh_example.incremental_model"
    assert result["approved"] is False


def test_approve_cleansing_plan_unknown_id_raises(applied_prod_env):
    from sqlmesh_mcp.server import approve_cleansing_plan

    with pytest.raises(ToolError, match="no pending plan"):
        approve_cleansing_plan("not-a-real-id", approved_by="alice@example.com")


def test_apply_cleansing_plan_requires_plan_id_when_approval_is_required(
    applied_prod_env, monkeypatch
):
    from sqlmesh_mcp.server import apply_cleansing_plan

    monkeypatch.setenv("DATAVEIL_REQUIRE_PLAN_APPROVAL", "true")
    with pytest.raises(ToolError, match="DATAVEIL_REQUIRE_PLAN_APPROVAL"):
        apply_cleansing_plan("sqlmesh_example.incremental_model", plan=MASK_PLAN, confirm=True)


def test_apply_cleansing_plan_rejects_an_unapproved_plan_id(applied_prod_env, monkeypatch):
    from sqlmesh_mcp.server import apply_cleansing_plan, register_cleansing_plan

    pending = register_cleansing_plan("sqlmesh_example.incremental_model", MASK_PLAN)
    monkeypatch.setenv("DATAVEIL_REQUIRE_PLAN_APPROVAL", "true")
    with pytest.raises(ToolError, match="has not been approved"):
        apply_cleansing_plan(
            "sqlmesh_example.incremental_model", plan_id=pending["plan_id"], confirm=True
        )


def test_apply_cleansing_plan_rejects_a_plan_id_registered_for_a_different_model(
    applied_prod_env, monkeypatch
):
    from sqlmesh_mcp.server import (
        apply_cleansing_plan,
        approve_cleansing_plan,
        register_cleansing_plan,
    )

    pending = register_cleansing_plan("sqlmesh_example.incremental_model", MASK_PLAN)
    approve_cleansing_plan(pending["plan_id"], approved_by="alice@example.com")
    monkeypatch.setenv("DATAVEIL_REQUIRE_PLAN_APPROVAL", "true")
    with pytest.raises(ToolError, match="was registered for"):
        apply_cleansing_plan("sqlmesh_example.full_model", plan_id=pending["plan_id"], confirm=True)


def test_register_approve_and_apply_cleansing_plan_end_to_end(applied_prod_env, monkeypatch):
    from sqlmesh_mcp.context import get_context
    from sqlmesh_mcp.server import (
        _PLAN_REGISTRY,
        apply_cleansing_plan,
        approve_cleansing_plan,
        register_cleansing_plan,
    )

    pending = register_cleansing_plan("sqlmesh_example.incremental_model", MASK_PLAN)
    approved = approve_cleansing_plan(pending["plan_id"], approved_by="alice@example.com")
    assert approved["approved"] is True
    assert approved["approved_by"] == "alice@example.com"

    monkeypatch.setenv("DATAVEIL_REQUIRE_PLAN_APPROVAL", "true")
    result = apply_cleansing_plan(
        "sqlmesh_example.incremental_model", plan_id=pending["plan_id"], confirm=True
    )
    assert result["applied_steps"][0]["operation"] == "mask"

    ctx = get_context()
    df = ctx.fetchdf("SELECT customer_email FROM sqlmesh_example.incremental_model LIMIT 1")
    assert len(df["customer_email"].iloc[0]) == 32  # md5 hex digest, masked again

    # the plan is discarded after a successful apply -- can't be replayed
    assert _PLAN_REGISTRY.get(pending["plan_id"]) is None
    with pytest.raises(ToolError, match="no registered plan"):
        apply_cleansing_plan(
            "sqlmesh_example.incremental_model", plan_id=pending["plan_id"], confirm=True
        )


def test_package_version_matches_pyproject():
    import re

    import sqlmesh_mcp

    pyproject = (Path(__file__).parent.parent / "pyproject.toml").read_text()
    declared = re.search(r'^version = "([^"]+)"', pyproject, re.MULTILINE).group(1)
    assert sqlmesh_mcp.__version__ == declared


# ---------------------------------------------------------------------------
# Large projects, edited files, and concurrent changes
# ---------------------------------------------------------------------------


def _names(models):
    return [m["name"] for m in models]


def test_list_models_filters_and_pages():
    from sqlmesh_mcp.server import list_models

    everything = sorted(_names(list_models()))
    assert _names(list_models(search="FULL_mod")) == ["sqlmesh_example.full_model"]
    assert _names(list_models(kind="seed")) == ["sqlmesh_example.seed_model"]
    assert list_models(tag="no-such-tag") == []
    assert list_models(owner="nobody") == []

    first = _names(list_models(limit=2))
    second = _names(list_models(limit=2, offset=2))
    assert first + second == everything
    assert "columns" not in list_models(limit=1, include_columns=False)[0]
    assert "columns" in list_models(limit=1)[0]

    with pytest.raises(ToolError, match="limit"):
        list_models(limit=0)
    with pytest.raises(ToolError, match="offset"):
        list_models(offset=-1)


def test_list_models_filters_by_tag_and_owner(extended_project):
    from sqlmesh_mcp.server import list_models

    (extended_project / "models" / "owned.sql").write_text(
        "MODEL (name sqlmesh_example.owned, kind VIEW, owner ana, tags (finance));\n"
        "SELECT 1 AS id\n"
    )
    assert _names(list_models(owner="ana")) == ["sqlmesh_example.owned"]
    assert _names(list_models(tag="finance")) == ["sqlmesh_example.owned"]


def test_project_edits_are_visible_without_a_restart(extended_project):
    from sqlmesh_mcp.context import get_context
    from sqlmesh_mcp.server import apply_plan, get_model, list_models, plan

    apply_plan(plan(environment="prod")["plan_id"], confirm=True)
    before = get_context()
    assert get_context() is before  # Unchanged files must not trigger a reload.

    path = extended_project / "models" / "full_model.sql"
    original = path.read_text()
    changed = original.replace("COUNT(DISTINCT id)", "COUNT(DISTINCT id) * 1")
    assert changed != original
    path.write_text(changed)
    assert any("full_model" in name for name in plan(environment="prod")["modified_models"])

    added = extended_project / "models" / "added.sql"
    added.write_text("MODEL (name sqlmesh_example.added, kind VIEW);\nSELECT 1 AS id\n")
    assert get_model("sqlmesh_example.added")["kind"] == "VIEW"
    added.unlink()
    assert "sqlmesh_example.added" not in _names(list_models())


def test_macro_edits_are_visible_without_a_restart(extended_project):
    from sqlmesh_mcp.server import get_model

    macro = extended_project / "macros" / "answer.py"
    source = "from sqlmesh import macro\n\n\n@macro()\ndef answer(evaluator):\n    return {}\n"
    macro.write_text(source.format(41))
    (extended_project / "models" / "uses_macro.sql").write_text(
        "MODEL (name sqlmesh_example.uses_macro, kind VIEW);\nSELECT @answer() AS id\n"
    )
    assert "41" in get_model("sqlmesh_example.uses_macro")["query"]
    macro.write_text(source.format(1042))
    assert "1042" in get_model("sqlmesh_example.uses_macro")["query"]


def test_a_broken_edit_is_reported_and_recovers(extended_project):
    from sqlmesh_mcp.server import list_models

    count = len(list_models())
    broken = extended_project / "models" / "broken.sql"
    broken.write_text("MODEL (name sqlmesh_example.broken, kind VIEW);\nSELECT FROM WHERE (\n")
    for _ in range(2):
        with pytest.raises(ToolError, match="broken.sql"):
            list_models()
    broken.unlink()
    assert len(list_models()) == count


def test_apply_plan_refuses_when_files_changed_after_the_preview(extended_project):
    from sqlmesh_mcp.server import apply_plan, list_environments, plan

    preview = plan(environment="prod")
    (extended_project / "models" / "late.sql").write_text(
        "MODEL (name sqlmesh_example.late, kind VIEW);\nSELECT 1 AS id\n"
    )
    with pytest.raises(ToolError, match="changed after plan"):
        apply_plan(preview["plan_id"], confirm=True)
    assert list_environments() == []
    assert apply_plan(plan(environment="prod")["plan_id"], confirm=True)["applied"]


def _wait_for(job_id, *statuses):
    import time

    from sqlmesh_mcp.server import get_job_status

    deadline = time.monotonic() + 10
    while (job := get_job_status(job_id))["status"] not in statuses:
        assert time.monotonic() < deadline, job
        time.sleep(0.01)
    return job


def test_only_one_change_runs_at_a_time(monkeypatch):
    import threading

    from sqlmesh.utils import CompletionStatus

    from sqlmesh_mcp.context import get_context
    from sqlmesh_mcp.server import cancel_job, list_models, run, start_run

    started, release, calls = threading.Event(), threading.Event(), []

    def slow_run(**kwargs):
        calls.append(kwargs["environment"])
        started.set()
        assert release.wait(10)
        return CompletionStatus.SUCCESS

    monkeypatch.setattr(get_context(), "run", slow_run)
    try:
        first = start_run(environment="one", confirm=True)["job_id"]
        assert started.wait(10)
        second = start_run(environment="two", confirm=True)["job_id"]
        third = start_run(environment="three", confirm=True)["job_id"]

        with pytest.raises(ToolError, match="Another change is already running"):
            run(environment="direct", confirm=True)
        assert list_models()  # Reads carry on during a change.
        assert cancel_job(third)["status"] == "cancelled"
        assert _wait_for(second, "queued")
        assert calls == ["one"]
    finally:
        release.set()
    assert _wait_for(first, "completed", "failed")["status"] == "completed"
    assert _wait_for(second, "completed", "failed")["status"] == "completed"
    assert calls == ["one", "two"]
    assert run(environment="direct", confirm=True)["status"] == "SUCCESS"


def test_cancel_job_returns_for_a_finished_job():
    import threading

    from sqlmesh_mcp.server import _submit_job, cancel_job

    job_id = _submit_job("test", lambda: "done")
    _wait_for(job_id, "completed")
    result = {}
    # In a thread, so a deadlock fails this test instead of hanging the suite.
    thread = threading.Thread(target=lambda: result.update(cancel_job(job_id)), daemon=True)
    thread.start()
    thread.join(5)
    assert not thread.is_alive()
    assert result["status"] == "completed"


def test_model_impact_handles_branches_and_ignores_siblings(extended_project):
    from sqlmesh_mcp.server import model_impact

    impact = model_impact("sqlmesh_example.full_model")
    assert impact["upstream"] == ["sqlmesh_example.incremental_model", "sqlmesh_example.seed_model"]
    assert "sqlmesh_example.inline_audit_model" in impact["downstream"]
    assert "sqlmesh_example.full_model" not in impact["downstream"]


@pytest.fixture
def two_catalog_project(tmp_path, monkeypatch):
    """A chain of models that starts in a different catalog from the default one."""
    (tmp_path / "models").mkdir()
    (tmp_path / "config.yaml").write_text(
        "gateways:\n  duckdb:\n    connection:\n      type: duckdb\n"
        "      catalogs: {one: ':memory:', two: ':memory:'}\n"
        "default_gateway: duckdb\n"
        "model_defaults: {dialect: duckdb, start: '2026-12-25'}\n"
    )
    for name, kind, query in [
        ("two.s.a", "VIEW", "SELECT 1 AS id, 2 AS other"),
        ("s.b", "VIEW", "SELECT id, other, raw.x AS x FROM two.s.a CROSS JOIN ext.raw AS raw"),
        ("s.c", "VIEW", "SELECT id + other AS total, x FROM s.b"),
    ]:
        (tmp_path / "models" / f"{name}.sql").write_text(
            f"MODEL (name {name}, kind {kind});\n{query}\n"
        )
    monkeypatch.setenv("SQLMESH_PROJECT_PATH", str(tmp_path))
    return tmp_path


def test_dependencies_are_found_across_catalogs(two_catalog_project):
    from sqlmesh_mcp.server import get_model_dependencies, model_impact

    assert get_model_dependencies("two.s.a")["downstream"] == ["s.b"]
    assert model_impact("two.s.a")["downstream"] == ["s.b", "s.c"]
    assert model_impact("s.c")["upstream"] == ["s.b", "two.s.a"]


def test_get_model_dependencies_lists_downstream_models():
    from sqlmesh_mcp.server import get_model_dependencies

    dependencies = get_model_dependencies("sqlmesh_example.incremental_model")
    assert dependencies["downstream"] == ["sqlmesh_example.full_model"]


def test_lineage_depth_follows_a_column_to_its_sources(two_catalog_project):
    from sqlmesh_mcp.server import lineage

    result = lineage("s.c", "total", depth=10)
    reached = {(c["model"], c["column"]): c for c in result["columns"]}
    assert set(reached) == {
        ("s.c", "total"),
        ("s.b", "id"),
        ("s.b", "other"),
        ("two.s.a", "id"),
        ("two.s.a", "other"),
    }
    assert reached["s.c", "total"]["depends_on"] == [
        {"model": "s.b", "column": "id"},
        {"model": "s.b", "column": "other"},
    ]
    assert reached["two.s.a", "id"]["level"] == 2
    assert reached["two.s.a", "id"]["stopped_because"] == "source"
    assert result["truncated"] is False

    external = lineage("s.c", "x", depth=10)["columns"][-1]
    assert external["model"].endswith("ext.raw")
    assert external["stopped_because"] == "not_in_project"


def test_lineage_depth_reports_where_it_stopped(monkeypatch):
    from sqlmesh_mcp import server

    shallow = server.lineage("sqlmesh_example.full_model", "num_orders", depth=1)["columns"]
    assert [c["stopped_because"] for c in shallow] == [None, "depth_limit"]
    full = server.lineage("sqlmesh_example.full_model", "num_orders", depth=5)["columns"]
    assert full[-1]["model"] == "sqlmesh_example.seed_model"
    assert full[-1]["stopped_because"] == "not_sql"

    monkeypatch.setattr(server, "MAX_LINEAGE_COLUMNS", 1)
    assert server.lineage("sqlmesh_example.full_model", "num_orders", depth=5)["truncated"]
    with pytest.raises(ToolError, match="depth"):
        server.lineage("sqlmesh_example.full_model", "num_orders", depth=0)
    for depth in (None, 3):
        with pytest.raises(ToolError, match="nope"):
            server.lineage("sqlmesh_example.full_model", "nope", depth=depth)


def test_project_overview_counts_models_and_ranks_by_use(extended_project):
    from sqlmesh_mcp.server import project_overview

    (extended_project / "models" / "owned.sql").write_text(
        "MODEL (name other.owned, kind VIEW, owner ana, tags (finance, daily));\nSELECT 1 AS id\n"
    )
    overview = project_overview(top=1)
    assert overview["model_count"] == 5
    assert overview["by_kind"]["counts"]["VIEW"] == 2
    assert overview["by_schema"] == {"distinct": 2, "counts": {"sqlmesh_example": 4, "other": 1}}
    assert overview["by_owner"]["counts"] == {"ana": 1}
    assert overview["without_owner"] == 4
    assert overview["by_tag"]["counts"] == {"daily": 1, "finance": 1}
    assert overview["without_upstream_models"] == 2
    assert overview["without_downstream_models"] == 2
    assert overview["most_depended_on"] == [
        {"model": "sqlmesh_example.seed_model", "direct_downstream": 1, "total_downstream": 3}
    ]
    with pytest.raises(ToolError, match="top"):
        project_overview(top=0)


def test_project_overview_caps_the_number_of_groups(monkeypatch):
    from sqlmesh_mcp import server

    monkeypatch.setattr(server, "MAX_OVERVIEW_GROUPS", 1)
    by_kind = server.project_overview()["by_kind"]
    assert by_kind["distinct"] == 3
    assert len(by_kind["counts"]) == 1


def test_missing_intervals_and_lint_results_can_be_paged(extended_project):
    from sqlmesh_mcp.server import apply_plan, lint_models, list_missing_intervals, plan

    apply_plan(plan(environment="prod")["plan_id"], confirm=True)
    everything = list_missing_intervals("prod", end="2035-01-01")
    assert everything["model_count"] == len(everything["models"]) > 1
    page = list_missing_intervals("prod", end="2035-01-01", limit=1, offset=1)
    assert page["models"] == everything["models"][1:2]
    assert page["model_count"] == everything["model_count"]
    assert page["up_to_date"] is False

    for name in ("bad_one", "bad_two"):
        (extended_project / "models" / f"{name}.sql").write_text(
            f"MODEL (name sqlmesh_example.{name}, kind VIEW);\n"
            "SELECT * FROM somewhere.unknown_table\n"
        )
    violations = lint_models()
    assert violations["violation_count"] == len(violations["violations"]) > 1
    page = lint_models(limit=1)
    assert page["violations"] == violations["violations"][:1]
    assert page["violation_count"] == violations["violation_count"]
    assert page["passed"] == violations["passed"]


def test_list_jobs_hides_results_and_other_clients_jobs(monkeypatch):
    from sqlmesh_mcp import server

    monkeypatch.setattr(server, "_JOBS", {})
    ids = {}
    for client in ("ana", "ben"):
        token = server._AUTH_CONTEXT.set({"client_id": client, "scopes": {"read"}})
        try:
            ids[client] = server._submit_job("plan", lambda: {"secret": "result"})
            _wait_for(ids[client], "completed")
            listed = server.list_jobs()
            assert [job["job_id"] for job in listed["jobs"]] == [ids[client]]
        finally:
            server._AUTH_CONTEXT.reset(token)

    token = server._AUTH_CONTEXT.set({"client_id": "ops", "scopes": {"read", "operate"}})
    try:
        everyone = server.list_jobs(limit=1)
    finally:
        server._AUTH_CONTEXT.reset(token)
    assert everyone["job_count"] == 2
    assert [job["job_id"] for job in everyone["jobs"]] == [ids["ben"]]
    assert "result" not in everyone["jobs"][0]
    assert server.list_jobs(status="failed") == {"job_count": 0, "jobs": []}
    with pytest.raises(ToolError, match="status"):
        server.list_jobs(status="lost")


def test_old_finished_jobs_are_forgotten_but_active_ones_are_kept(monkeypatch):
    import threading

    from sqlmesh_mcp import server

    monkeypatch.setattr(server, "_JOBS", {})
    monkeypatch.setattr(server, "MAX_FINISHED_JOBS", 2)
    release = threading.Event()
    try:
        active = server._submit_job("test", lambda: release.wait(10))
        finished = []
        for _ in range(5):
            finished.append(server._submit_job("test", lambda: "done"))
            _wait_for(finished[-1], "completed")
        # Cleanup happens on submit, so the newest job joins the two that were kept.
        assert set(server._JOBS) == {active, *finished[-3:]}
    finally:
        release.set()


def test_plan_reports_how_risky_each_change_is(extended_project):
    from sqlmesh_mcp.server import apply_plan, plan

    first = plan(environment="prod")
    assert first["change_count"] == 0  # New models can't break anything downstream.
    apply_plan(first["plan_id"], confirm=True)

    incremental = extended_project / "models" / "incremental_model.sql"
    original = incremental.read_text()
    assert "  item_id," in original
    incremental.write_text(original.replace("  item_id,", "  item_id * 1 AS item_id,"))
    audited = extended_project / "models" / "inline_audit_model.sql"
    audited.write_text(audited.read_text().replace("kind VIEW,", "kind VIEW, owner ana,"))

    risk = plan(environment="prod")
    assert risk["has_breaking_changes"] is True
    assert risk["change_count"] == 2
    assert risk["changes"] == [
        {
            "model": "sqlmesh_example.incremental_model",
            "category": "breaking",
            "downstream_models": 2,
        },
        {
            "model": "sqlmesh_example.inline_audit_model",
            "category": "indirect_breaking",
            "downstream_models": 0,
        },
    ]
    assert risk["indirectly_modified_count"] == 1
