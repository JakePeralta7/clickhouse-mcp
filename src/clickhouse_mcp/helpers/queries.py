"""Full-SQL execution tool."""

from __future__ import annotations

from clickhouse_mcp import runtime
from clickhouse_mcp.client import ClientHandle, execute
from clickhouse_mcp.results import ExecuteSqlResult


@runtime.clickhouse_errors
def do_execute_sql(
    client: ClientHandle,
    database: str,
    sql: str,
    max_rows: int | None = None,
) -> ExecuteSqlResult:
    """Run one SQL statement in ``database`` and return the standard envelope."""
    return execute(
        client,
        database,
        sql,
        max_rows=max_rows,
        query_id=runtime.current_query_id(),
    )
