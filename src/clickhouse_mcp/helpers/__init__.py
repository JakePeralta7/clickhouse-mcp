"""Tool domains and the write-tool registration entry point.

Importing a helper module registers its **read** tools on the shared ``mcp``
server in ``clickhouse_mcp.runtime``. The write-capable ``execute_sql`` tool
is registered by :func:`register_writes`, which ``server.main`` calls only
when ``CLICKHOUSE_ALLOW_WRITE_ACCESS`` is enabled, so read-only deployments
do not advertise it. Domain logic stays in plain ``do_*`` functions that
take a ``ClientHandle`` first, so tests never go through MCP transport.
"""

from __future__ import annotations

from clickhouse_mcp import runtime
from clickhouse_mcp.helpers import databases, queries, tables
from clickhouse_mcp.results import ExecuteSqlResult
from clickhouse_mcp.schema import DatabaseName, MaxRows, SqlText

_writes_registered = False


def register_writes() -> None:
    """Register write-capable tools exactly once."""
    global _writes_registered
    if _writes_registered:
        return

    @runtime.mcp.tool(annotations=runtime.WRITE_CAPABLE)
    def execute_sql(
        database: DatabaseName,
        sql: SqlText,
        max_rows: MaxRows = None,
    ) -> ExecuteSqlResult:
        """Run one SQL statement in ``database`` (read-only by default)."""
        return queries.do_execute_sql(
            runtime.get_client(), database=database, sql=sql, max_rows=max_rows
        )

    _writes_registered = True


def writes_registered() -> bool:
    """Report whether write tools were registered in this process."""
    return _writes_registered


__all__ = ["databases", "register_writes", "tables", "writes_registered"]
