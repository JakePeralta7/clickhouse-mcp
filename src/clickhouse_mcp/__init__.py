"""clickhouse-mcp: an MCP server (stdio) for ClickHouse."""

from __future__ import annotations

__version__ = "0.1.0"

from clickhouse_mcp.server import main

__all__ = ["__version__", "main"]
