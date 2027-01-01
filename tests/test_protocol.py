"""End-to-end tests through the real MCP protocol, not just direct function calls.

These matter separately from test_server.py: calling the tool functions
directly and catching a Python exception proves our own logic is right, but
says nothing about what actually crosses the wire to an agent. This file
caught a real bug during development -- the MCP SDK silently replaces any
exception that isn't a ToolError with a generic "Error executing tool <name>"
(no further detail at all), dropping the actual message -- that no amount of
direct-call testing would have found. With ToolError, the SDK still prefixes
"Error executing tool <name>: ", but the real message now follows it.

Spawns the server as a real subprocess and talks to it over stdio, the same
way a real MCP client (Claude Desktop, etc.) would. Each test opens its own
session inline (rather than via a fixture) because sharing an async
generator fixture's stdio_client/ClientSession context managers across
pytest-asyncio's per-test task boundaries triggers anyio "cancel scope
exited in a different task" errors on teardown -- opening and closing the
session within a single test's task avoids that entirely.
"""

import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

DEMO_PROJECT = Path(__file__).parent.parent / "examples" / "demo_project"


@asynccontextmanager
async def open_session(project: Path = DEMO_PROJECT):
    env = os.environ.copy()
    env["SQLMESH_PROJECT_PATH"] = str(project)
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "sqlmesh_mcp.server"], env=env
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            yield session


async def test_lists_all_thirty_eight_tools():
    async with open_session() as session:
        tools = await session.list_tools()
        names = {t.name for t in tools.tools}
        assert names == {
            "list_models",
            "get_model",
            "get_model_dependencies",
            "fetch_model_data",
            "server_info",
            "render_model",
            "list_audits",
            "list_tests",
            "get_config",
            "resolve_model_table",
            "model_freshness",
            "list_missing_intervals",
            "evaluate_model",
            "lint_models",
            "start_plan",
            "start_run",
            "get_job_status",
            "list_jobs",
            "project_overview",
            "cancel_job",
            "model_impact",
            "environment_health",
            "audit_history",
            "plan",
            "apply_plan",
            "lineage",
            "run_audit",
            "run_test",
            "diff_environment",
            "list_environments",
            "table_diff",
            "format",
            "run",
            "profile_model",
            "propose_cleansing_plan",
            "apply_cleansing_plan",
            "register_cleansing_plan",
            "approve_cleansing_plan",
        }


async def test_mutating_tools_are_flagged_destructive_and_not_read_only():
    async with open_session() as session:
        tools = {t.name: t for t in (await session.list_tools()).tools}
        for name in ["apply_plan", "run", "apply_cleansing_plan"]:
            assert tools[name].annotations.read_only_hint is False
            assert tools[name].annotations.destructive_hint is True


async def test_approve_cleansing_plan_is_neither_read_only_nor_destructive():
    """It mutates server-side approval state (not read-only) but never
    touches real data (not destructive) -- a third category distinct from
    the other two checks here."""
    async with open_session() as session:
        tools = {t.name: t for t in (await session.list_tools()).tools}
        assert tools["approve_cleansing_plan"].annotations.read_only_hint is False
        assert tools["approve_cleansing_plan"].annotations.destructive_hint is False


async def test_read_only_tools_are_flagged_read_only():
    async with open_session() as session:
        tools = {t.name: t for t in (await session.list_tools()).tools}
        for name in [
            "list_models",
            "get_model",
            "render_model",
            "list_audits",
            "list_tests",
            "get_config",
            "resolve_model_table",
            "model_freshness",
            "list_missing_intervals",
            "evaluate_model",
            "lint_models",
            "plan",
            "start_plan",
            "get_job_status",
            "list_jobs",
            "project_overview",
            "lineage",
            "run_audit",
            "run_test",
            "diff_environment",
            "list_environments",
            "table_diff",
            "profile_model",
            "propose_cleansing_plan",
            "register_cleansing_plan",
            "model_impact",
            "environment_health",
            "audit_history",
        ]:
            assert tools[name].annotations.read_only_hint is True


async def test_async_run_and_cancel_are_flagged_as_mutating():
    async with open_session() as session:
        tools = {t.name: t for t in (await session.list_tools()).tools}
        assert tools["start_run"].annotations.destructive_hint is True
        assert tools["start_run"].annotations.read_only_hint is False
        assert tools["cancel_job"].annotations.destructive_hint is False
        assert tools["cancel_job"].annotations.read_only_hint is False


async def test_format_is_mutating_but_not_destructive():
    async with open_session() as session:
        tool = next(t for t in (await session.list_tools()).tools if t.name == "format")
        assert tool.annotations.read_only_hint is False
        assert tool.annotations.destructive_hint is False


async def test_lists_resources_and_prompts():
    async with open_session() as session:
        resources = await session.list_resources()
        assert {resource.name for resource in resources.resources} == {"models"}

        prompts = await session.list_prompts()
        assert {prompt.name for prompt in prompts.prompts} == {"explain_model", "review_plan"}


async def test_reads_model_resource_over_the_protocol():
    async with open_session() as session:
        result = await session.read_resource("sqlmesh://models/sqlmesh_example.full_model")
        assert "sqlmesh_example.full_model" in str(result.contents)
        assert "num_orders" in str(result.contents)


async def test_gets_model_explanation_prompt_over_the_protocol():
    async with open_session() as session:
        result = await session.get_prompt(
            "explain_model", {"model_name": "sqlmesh_example.full_model"}
        )
        assert "sqlmesh_example.full_model" in str(result.messages)


async def test_list_models_call_round_trips_real_data():
    async with open_session() as session:
        result = await session.call_tool("list_models", {})
        assert result.is_error is not True
        assert "sqlmesh_example.full_model" in str(result.content)


async def test_apply_plan_without_confirm_is_a_tool_error_with_the_real_message():
    """The regression this file exists to catch: without ToolError, this would
    come back as only the generic "Error executing tool apply_plan" with no
    further detail -- instead of that prefix followed by the actual "Refusing
    to apply without confirm=true..." message the agent needs to see.
    """
    async with open_session() as session:
        result = await session.call_tool("apply_plan", {"plan_id": "fake", "confirm": False})
        assert result.is_error is True
        text = str(result.content)
        assert "confirm=true" in text
        assert "changes real data in the target warehouse" in text


async def test_get_model_for_unknown_model_is_a_tool_error_with_the_real_message():
    async with open_session() as session:
        result = await session.call_tool("get_model", {"model_name": "does.not_exist"})
        assert result.is_error is True
        text = str(result.content)
        assert "does.not_exist" in text or "does_not_exist" in text
        assert "Cannot find model" in text


async def test_apply_cleansing_plan_without_confirm_is_a_tool_error_with_the_real_message():
    async with open_session() as session:
        result = await session.call_tool(
            "apply_cleansing_plan",
            {"model_name": "sqlmesh_example.full_model", "plan": [], "confirm": False},
        )
        assert result.is_error is True
        text = str(result.content)
        assert "confirm=true" in text


async def test_approve_cleansing_plan_unknown_id_is_a_tool_error_with_the_real_message():
    async with open_session() as session:
        result = await session.call_tool(
            "approve_cleansing_plan", {"plan_id": "not-a-real-id", "approved_by": "alice"}
        )
        assert result.is_error is True
        assert "no pending plan" in str(result.content)


async def test_register_cleansing_plan_rejects_unknown_operation_over_the_wire():
    async with open_session() as session:
        bad_plan = [
            {"operation": "drop_table", "column": "item_id", "params": {}, "rationale": "x"}
        ]
        result = await session.call_tool(
            "register_cleansing_plan",
            {"model_name": "sqlmesh_example.full_model", "plan": bad_plan},
        )
        assert result.is_error is True
        assert "unknown operation" in str(result.content)


async def test_session_survives_a_tool_error_and_keeps_working():
    """A tool error must not take down the server process or the session --
    confirmed by making a real, successful call right after two failures.
    """
    async with open_session() as session:
        await session.call_tool("apply_plan", {"plan_id": "fake", "confirm": False})
        await session.call_tool("get_model", {"model_name": "does.not_exist"})

        result = await session.call_tool("list_models", {})
        assert result.is_error is not True


async def test_new_metadata_tools_return_structured_json_over_the_wire():
    """Each discovery tool must serialize cleanly through MCP. A raw SQLMesh
    object leaking into a result (as once happened with a snapshot method)
    would only surface here, not in direct function-call tests.
    """
    import json

    calls = {
        "render_model": {"model_name": "sqlmesh_example.full_model"},
        "list_audits": {},
        "list_tests": {},
        "get_config": {},
        "lint_models": {},
        "resolve_model_table": {
            "model_name": "sqlmesh_example.full_model",
            "environment": "never_applied_env",
        },
        "model_freshness": {
            "model_name": "sqlmesh_example.incremental_model",
            "environment": "never_applied_env",
        },
    }
    async with open_session() as session:
        for name, arguments in calls.items():
            result = await session.call_tool(name, arguments)
            assert result.is_error is not True, (name, result.content)
            payload = json.loads(result.content[0].text)
            assert "<bound method" not in json.dumps(payload), name


async def test_lint_violations_do_not_corrupt_the_stdio_stream(tmp_path):
    """SQLMesh prints lint violations to its console. Over stdio that console is
    the protocol stream, so a leak there would break the session.
    """
    import json
    import shutil

    root = tmp_path / "project"
    shutil.copytree(DEMO_PROJECT, root, ignore=shutil.ignore_patterns(".cache", "logs"))
    config = (root / "config.yaml").read_text()
    (root / "config.yaml").write_text(
        config.replace("database: db.db", f"database: {root / 'db.db'}")
    )
    (root / "models" / "star_model.sql").write_text(
        "MODEL (name sqlmesh_example.star_model, kind VIEW, columns (id INT));\n\n"
        "SELECT * FROM some_schema.unknown_table;\n"
    )
    async with open_session(root) as session:
        result = await session.call_tool("lint_models", {})
        assert result.is_error is not True, result.content
        assert json.loads(result.content[0].text)["passed"] is False
        assert (await session.call_tool("list_models", {})).is_error is not True
