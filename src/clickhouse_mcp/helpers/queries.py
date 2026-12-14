"""Full-SQL execution tool."""

from __future__ import annotations

from clickhouse_mcp import runtime
from clickhouse_mcp.client import ClientHandle, execute
from clickhouse_mcp.results import ExecuteSqlResult
from clickhouse_mcp.schema import DatabaseName, MaxRows, SqlText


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


def _register_execute_sql() -> None:
    @runtime.mcp.tool(annotations=runtime.WRITE_CAPABLE)
    def execute_sql(
        database: DatabaseName,
        sql: SqlText,
        max_rows: MaxRows = None,
    ) -> ExecuteSqlResult:
        """Run one SQL statement in ``database`` (read-only by default)."""
        return do_execute_sql(
            runtime.get_client(), database=database, sql=sql, max_rows=max_rows
        )


_WRITE_REGISTRARS = (_register_execute_sql,)


def register_writes() -> None:
    """Register this domain's write tools (idempotency is handled centrally)."""
    for register in _WRITE_REGISTRARS:
        register()
