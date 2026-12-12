"""Table discovery tools."""

from __future__ import annotations

from clickhouse_mcp import runtime
from clickhouse_mcp.client import (
    ClientHandle,
    execute,
    validate_identifier,
    validate_page,
)
from clickhouse_mcp.results import (
    DescribeTableItem,
    DescribeTableResult,
    ListTablesResult,
    TableItem,
)
from clickhouse_mcp.schema import DatabaseName, Limit, Offset, TableName


def _text(value: object) -> str:
    """Render a driver value as text without turning None into 'None'."""
    return "" if value is None else str(value)


@runtime.clickhouse_errors
def do_list_tables(
    client: ClientHandle,
    database: str,
    limit: int = 50,
    offset: int = 0,
) -> ListTablesResult:
    """List tables in ``database`` through ``system.tables``."""
    limit, offset = validate_page(limit, offset, client.settings.max_rows)
    result = execute(
        client,
        database,
        "SELECT name, engine, comment FROM system.tables "
        "WHERE database = {database:String} ORDER BY name "
        f"LIMIT {limit + 1} OFFSET {offset}",
        max_rows=limit,
        query_id=runtime.current_query_id(),
        parameters={"database": database},
    )
    rows = result["data"]
    has_more = result["truncated"]
    columns = result["columns"]
    items: list[TableItem] = []
    for row in rows:
        values = dict(zip(columns, row, strict=False))
        comment = values.get("comment")
        items.append(
            {
                "name": _text(values.get("name")),
                "engine": _text(values.get("engine")),
                "comment": None if comment is None else _text(comment),
            }
        )
    return {
        "items": items,
        "returned_count": len(items),
        "has_more": has_more,
        "next_offset": offset + len(items) if has_more else None,
        "query_id": result["query_id"],
    }


@runtime.clickhouse_errors
def do_describe_table(
    client: ClientHandle,
    database: str,
    table: str,
) -> DescribeTableResult:
    """Describe one table in ``database``."""
    safe_table = validate_identifier(table, "table")
    result = execute(
        client,
        database,
        f"DESCRIBE TABLE `{safe_table}`",
        query_id=runtime.current_query_id(),
    )
    columns = result["columns"]
    items: list[DescribeTableItem] = []
    for row in result["data"]:
        values = dict(zip(columns, row, strict=False))
        items.append(
            {
                "name": _text(values.get("name")),
                "type": _text(values.get("type")),
                "default_type": _text(values.get("default_type")),
                "default_expression": _text(values.get("default_expression")),
                "comment": _text(values.get("comment")),
                "codec_expression": _text(values.get("codec_expression")),
                "ttl_expression": _text(values.get("ttl_expression")),
            }
        )
    return {
        "items": items,
        "returned_count": len(items),
        "truncated": result["truncated"],
        "query_id": result["query_id"],
    }


@runtime.mcp.tool(annotations=runtime.READ_ONLY)
def list_tables(
    database: DatabaseName,
    limit: Limit = 50,
    offset: Offset = 0,
) -> ListTablesResult:
    """List tables in ``database`` (paginated)."""
    return do_list_tables(runtime.get_client(), database=database, limit=limit, offset=offset)


@runtime.mcp.tool(annotations=runtime.READ_ONLY)
def describe_table(database: DatabaseName, table: TableName) -> DescribeTableResult:
    """Describe ``table`` in ``database``."""
    return do_describe_table(runtime.get_client(), database=database, table=table)
