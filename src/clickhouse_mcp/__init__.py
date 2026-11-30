"""clickhouse-mcp: an MCP server (stdio) for ClickHouse."""

from __future__ import annotations

from clickhouse_mcp._version import __version__

from clickhouse_mcp.server import main

__all__ = ["__version__", "main"]
