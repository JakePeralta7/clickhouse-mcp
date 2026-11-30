"""Database discovery tools."""

from __future__ import annotations

from clickhouse_mcp import runtime
from clickhouse_mcp.client import ClientHandle, execute, validate_page
from clickhouse_mcp.results import DatabaseItem, ListDatabasesResult
from clickhouse_mcp.schema import Limit, Offset


@runtime.clickhouse_errors
def do_list_databases(
    client: ClientHandle,
    limit: int = 50,
    offset: int = 0,
) -> ListDatabasesResult:
    """List databases through ``system.databases``."""
    limit, offset = validate_page(limit, offset, client.settings.max_rows)
    result = execute(
        client,
        "system",
        "SELECT name FROM system.databases ORDER BY name "
        f"LIMIT {limit + 1} OFFSET {offset}",
        max_rows=limit,
        query_id=runtime.current_query_id(),
    )
    rows = result["data"]
    has_more = result["truncated"]
    items: list[DatabaseItem] = [{"name": row[0]} for row in rows]
    return {
        "items": items,
        "returned_count": len(items),
        "has_more": has_more,
        "next_offset": offset + len(items) if has_more else None,
        "query_id": result["query_id"],
    }


@runtime.mcp.tool(annotations=runtime.READ_ONLY)
def list_databases(
    limit: Limit = 50,
    offset: Offset = 0,
) -> ListDatabasesResult:
    """List databases visible to the configured ClickHouse user."""
    return do_list_databases(
        runtime.get_client(), limit=limit, offset=offset
    )
