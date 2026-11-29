"""Database discovery tools."""

from __future__ import annotations

from typing import Any

from clickhouse_mcp import runtime
from clickhouse_mcp.client import ClientHandle, execute


@runtime.clickhouse_errors
def do_list_databases(client: ClientHandle) -> dict[str, Any]:
    """List databases through ``system.databases``."""
    result = execute(
        client,
        "system",
        "SELECT name FROM system.databases ORDER BY name",
        query_id=runtime.current_query_id(),
    )
    items = [{"name": row[0]} for row in result["data"]]
    return {"items": items, "total_count": len(items)}


@runtime.mcp.tool(annotations=runtime.READ_ONLY)
def list_databases() -> dict[str, Any]:
    """List databases visible to the configured ClickHouse user."""
    runtime.logger.debug("list_databases", extra={"correlation_id": runtime.current_query_id()})
    return do_list_databases(runtime.get_client())
