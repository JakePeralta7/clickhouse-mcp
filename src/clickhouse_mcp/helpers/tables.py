"""Table discovery tools."""

from __future__ import annotations

from typing import Any

from clickhouse_mcp import runtime
from clickhouse_mcp.client import ClientHandle, execute, validate_identifier


@runtime.clickhouse_errors
def do_list_tables(client: ClientHandle, database: str) -> dict[str, Any]:
    """List tables in ``database`` through ``system.tables``."""
    result = execute(
        client,
        database,
        "SELECT name, engine, comment FROM system.tables "
        "WHERE database = {database:String} ORDER BY name",
        query_id=runtime.current_query_id(),
        parameters={"database": database},
    )
    items = [
        {"name": row[0], "engine": row[1], "comment": row[2]}
        for row in result["data"]
    ]
    return {"items": items, "total_count": len(items)}


@runtime.clickhouse_errors
def do_describe_table(client: ClientHandle, database: str, table: str) -> dict[str, Any]:
    """Describe one table in ``database``."""
    safe_table = validate_identifier(table, "table")
    result = execute(
        client,
        database,
        f"DESCRIBE TABLE `{safe_table}`",
        query_id=runtime.current_query_id(),
    )
    items = [
        {
            "name": row[0],
            "type": row[1],
            "default_type": row[2],
            "default_expression": row[3],
            "comment": row[4],
        }
        for row in result["data"]
    ]
    return {"items": items, "total_count": len(items)}


@runtime.mcp.tool(annotations=runtime.READ_ONLY)
def list_tables(database: str) -> dict[str, Any]:
    """List tables in ``database``; ``database`` is required on every call."""
    runtime.logger.debug(
        "list_tables",
        extra={"correlation_id": runtime.current_query_id(), "database": database},
    )
    return do_list_tables(runtime.get_client(), database=database)


@runtime.mcp.tool(annotations=runtime.READ_ONLY)
def describe_table(database: str, table: str) -> dict[str, Any]:
    """Describe ``table`` in ``database``; both names must be simple identifiers."""
    runtime.logger.debug(
        "describe_table",
        extra={
            "correlation_id": runtime.current_query_id(),
            "database": database,
            "table": table,
        },
    )
    return do_describe_table(runtime.get_client(), database=database, table=table)
