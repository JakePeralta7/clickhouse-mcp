"""Registration-time write gating for ``execute_sql``.

Read-only absence is checked in a fresh subprocess because the MCP registry
is process-global: once a test registers write tools here, they cannot be
unregistered. The per-call SQL gate in ``client.execute`` is covered by
``test_queries.py`` (defense in depth, unchanged).
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from clickhouse_mcp import runtime, server

ROOT = Path(__file__).resolve().parents[1]
READ_TOOLS = {"list_databases", "list_tables", "describe_table"}


def _fresh_tool_names(
    code: str,
    env_overrides: dict[str, str] | None = None,
) -> list[str]:
    # Start from the ambient env minus the gate variable so each case pins
    # CLICKHOUSE_ALLOW_WRITE_ACCESS explicitly (unset unless overridden).
    env = {
        key: value for key, value in os.environ.items() if key != "CLICKHOUSE_ALLOW_WRITE_ACCESS"
    }
    env.update(env_overrides or {})
    result = subprocess.run(
        [sys.executable, "-B", "-c", code],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
        env=env,
    )
    return result.stdout.split()


_ENV_BASE = {"CLICKHOUSE_HOST": "localhost", "CLICKHOUSE_USER": "mcp_reader"}

_MAIN_WIRING = (
    "import asyncio\n"
    "from clickhouse_mcp import runtime, server\n"
    "server.create_client = lambda settings: object()\n"
    "runtime.mcp.run = lambda **kwargs: None\n"
    "server.main()\n"
    "names = [tool.name for tool in asyncio.run(runtime.mcp.list_tools())]\n"
    "print(runtime.is_read_only(), ' '.join(names))\n"
)


def test_read_only_import_does_not_advertise_execute_sql() -> None:
    code = (
        "import asyncio\n"
        "from clickhouse_mcp import runtime\n"
        "names = ' '.join(tool.name for tool in asyncio.run(runtime.mcp.list_tools()))\n"
        "print(runtime.READ_ONLY_MODE, runtime.is_read_only(), names)\n"
    )
    tokens = _fresh_tool_names(code)

    assert tokens[:2] == ["True", "True"]  # fresh runtime defaults to read-only
    names = tokens[2:]
    assert "execute_sql" not in names
    assert READ_TOOLS <= set(names)


def test_register_writes_advertises_execute_sql_once_in_fresh_process() -> None:
    code = (
        "import asyncio\n"
        "from clickhouse_mcp import helpers, runtime\n"
        "helpers.register_writes()\n"
        "helpers.register_writes()\n"
        "print(' '.join(tool.name for tool in asyncio.run(runtime.mcp.list_tools())))\n"
    )
    names = _fresh_tool_names(code)

    assert names.count("execute_sql") == 1
    assert READ_TOOLS <= set(names)


@pytest.mark.parametrize(
    ("allow_write", "expected_read_only", "expected_tools"),
    [
        (None, True, READ_TOOLS),
        ("true", False, READ_TOOLS | {"execute_sql"}),
    ],
)
def test_main_wiring_registers_execute_sql_only_when_env_allows_writes(
    allow_write: str | None,
    expected_read_only: bool,
    expected_tools: set[str],
) -> None:
    env = dict(_ENV_BASE)
    if allow_write is not None:
        env["CLICKHOUSE_ALLOW_WRITE_ACCESS"] = allow_write
    tokens = _fresh_tool_names(_MAIN_WIRING, env_overrides=env)

    assert tokens[0] == str(expected_read_only)
    assert set(tokens[1:]) == expected_tools


def test_register_helpers_sets_flags_from_write_access() -> None:
    try:
        server.register_helpers(allow_write_access=False)
        assert runtime.is_read_only() is True
        assert runtime.READ_ONLY_MODE is True

        server.register_helpers(allow_write_access=True)
        assert runtime.is_read_only() is False
    finally:
        runtime.set_read_only(True)
