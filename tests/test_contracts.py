"""Structural contracts: registry, docs, env, and module boundaries."""

from __future__ import annotations

import asyncio
import re
import subprocess
import sys
from pathlib import Path

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from clickhouse_mcp import helpers, runtime
from clickhouse_mcp.settings import load_settings
from tests.fakes import FakeDriver, make_handle

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "clickhouse_mcp"
README = (ROOT / "README.md").read_text(encoding="utf-8", errors="replace")
ENV_EXAMPLE = (ROOT / ".env.example").read_text(encoding="utf-8")

EXPECTED_TOOLS = {
    "list_databases",
    "list_tables",
    "describe_table",
    "execute_sql",
}
DB_TOOLS = {"list_tables", "describe_table", "execute_sql"}
READ_ONLY_TOOLS = {"list_databases", "list_tables", "describe_table"}
_ENV_LITERAL_KEY = r"""["']([A-Za-z_][A-Za-z0-9_]*)["']"""
_ENV_READ = re.compile(
    rf"(?:os\.environ|env)(?:\[{_ENV_LITERAL_KEY}\]|\.get\(\s*{_ENV_LITERAL_KEY})"
)


def _tools() -> object:
    # Contract tests inspect the full registry, so register the deferred
    # write tool first. Registration tests cover the read-only tool list.
    helpers.register_writes()
    return asyncio.run(runtime.mcp.list_tools())


def test_registered_tool_names_match_the_plan() -> None:
    names = {tool.name for tool in _tools()}
    assert names == EXPECTED_TOOLS


def test_database_is_required_on_every_db_touching_tool() -> None:
    for tool in _tools():
        required = tool.input_schema.get("required", [])
        if tool.name in DB_TOOLS:
            assert "database" in required, tool.name
        else:
            assert "database" not in required, tool.name


def test_read_only_annotations_match_tool_behaviour() -> None:
    for tool in _tools():
        read_only = tool.name in READ_ONLY_TOOLS
        annotations = tool.annotations
        assert annotations is not None, tool.name
        assert bool(annotations.read_only_hint) == read_only, tool.name
        assert bool(annotations.destructive_hint) != read_only, tool.name
        assert bool(annotations.idempotent_hint) == read_only, tool.name
        assert annotations.open_world_hint is True, tool.name


def test_server_metadata_is_exposed() -> None:
    assert runtime.mcp.name == "clickhouse-mcp"
    assert runtime.mcp.description
    assert runtime.mcp.instructions
    assert runtime.mcp.version


def test_output_schemas_describe_the_envelopes() -> None:
    expected = {
        "list_databases": {
            "items",
            "returned_count",
            "has_more",
            "next_offset",
            "query_id",
        },
        "list_tables": {
            "items",
            "returned_count",
            "has_more",
            "next_offset",
            "query_id",
        },
        "describe_table": {"items", "returned_count", "truncated", "query_id"},
        "execute_sql": {
            "database",
            "query_id",
            "columns",
            "data",
            "row_count",
            "truncated",
            "summary",
            "statistics",
        },
    }
    for tool in _tools():
        assert tool.output_schema is not None, tool.name
        assert set(tool.output_schema["properties"]) == expected[tool.name], tool.name


def test_input_parameters_have_descriptions() -> None:
    described = {
        "database",
        "table",
        "sql",
        "max_rows",
        "limit",
        "offset",
    }
    for tool in _tools():
        for name, schema in tool.input_schema.get("properties", {}).items():
            if name in described:
                assert schema.get("description"), f"{tool.name}.{name}"


def test_tool_descriptions_are_one_line() -> None:
    for tool in _tools():
        assert tool.description
        assert "\n" not in tool.description, tool.name


def test_readme_tool_table_matches_registry() -> None:
    documented = set(re.findall(r"^\|\s+`([a-z_]+)\(", README, re.MULTILINE))
    assert documented == EXPECTED_TOOLS


def test_env_contract() -> None:
    documented = set(re.findall(r"^([A-Z][A-Z0-9_]*)=", ENV_EXAMPLE, re.MULTILINE))
    used: set[str] = set()
    for path in SRC.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        # Literal tokens catch indirect reads such as env_bool(name, env, default).
        used.update(re.findall(r"CLICKHOUSE_[A-Z0-9_]+", text))
        # Read sites catch keys of any prefix, so a new variable cannot bypass the list.
        for match in _ENV_READ.finditer(text):
            key = match.group(1) or match.group(2)
            if key:
                used.add(key)
    assert used <= documented, f"undocumented env vars: {sorted(used - documented)}"


def test_only_client_imports_the_driver() -> None:
    importers = {
        path.name
        for path in SRC.rglob("*.py")
        if "clickhouse_connect" in path.read_text(encoding="utf-8")
    }
    assert importers == {"client.py"}, importers


def test_helpers_do_not_read_the_environment() -> None:
    for path in (SRC / "helpers").glob("*.py"):
        assert "os.environ" not in path.read_text(encoding="utf-8"), path.name


def test_boot_check_with_env_example() -> None:
    env = dict(re.findall(r"^([A-Z][A-Z0-9_]*)=(.*)$", ENV_EXAMPLE, re.MULTILINE))
    settings = load_settings(env)
    assert settings.host == "localhost"
    assert settings.user == "mcp_reader"
    assert settings.allow_write_access is False
    # Fresh process through load_settings + register_helpers with the env
    # example: read-only boot advertises only the read tools. (_tools()
    # force-registers writes for the full-registry tests and cannot pin
    # this list; registration tests cover the env-driven wiring too.)
    code = (
        "import asyncio, re\n"
        "from pathlib import Path\n"
        "from clickhouse_mcp import runtime, server\n"
        "from clickhouse_mcp.settings import load_settings\n"
        "text = Path('.env.example').read_text(encoding='utf-8')\n"
        "env = dict(re.findall(r'^([A-Z][A-Z0-9_]*)=(.*)$', text, re.MULTILINE))\n"
        "settings = load_settings(env)\n"
        "server.register_helpers(settings.allow_write_access)\n"
        "names = [tool.name for tool in asyncio.run(runtime.mcp.list_tools())]\n"
        "print(settings.allow_write_access, ' '.join(names))\n"
    )
    result = subprocess.run(
        [sys.executable, "-B", "-c", code],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    tokens = result.stdout.split()
    assert tokens[0] == "False"
    assert set(tokens[1:]) == READ_ONLY_TOOLS


def test_invalid_database_surfaces_a_coded_tool_error() -> None:
    helpers.register_writes()
    runtime.set_client(make_handle(FakeDriver()))
    try:
        with pytest.raises(ToolError) as caught:
            asyncio.run(
                runtime.mcp.call_tool("execute_sql", {"database": "bad-name", "sql": "SELECT 1"})
            )
        assert "INVALID_INPUT" in str(caught.value)
    finally:
        runtime.set_client(None)
