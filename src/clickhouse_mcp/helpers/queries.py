"""Full-SQL execution tool."""

from __future__ import annotations

from typing import Any

from clickhouse_mcp import runtime
from clickhouse_mcp.client import ClientHandle, execute


@runtime.clickhouse_errors
def do_execute_sql(
    client: ClientHandle,
    database: str,
    sql: str,
    max_rows: int | None = None,
) -> dict[str, Any]:
    """Run one SQL statement in ``database`` and return the standard envelope."""
    return execute(
        client,
        database,
        sql,
        max_rows=max_rows,
        query_id=runtime.current_query_id(),
    )


@runtime.mcp.tool()
def execute_sql(
    database: str, sql: str, max_rows: int | None = None
) -> dict[str, Any]:
    """Run one SQL statement in ``database`` (SELECT, DDL or DML)."""
    runtime.logger.debug(
        "execute_sql",
        extra={
            "correlation_id": runtime.current_query_id(),
            "database": database,
            "max_rows": max_rows,
        },
    )
    return do_execute_sql(
        runtime.get_client(), database=database, sql=sql, max_rows=max_rows
    )
