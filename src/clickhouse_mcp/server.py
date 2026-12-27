"""clickhouse-mcp entrypoint: wiring and stdio startup."""

from __future__ import annotations

import logging
import sys

from clickhouse_mcp import __version__, runtime
from clickhouse_mcp.client import create_client
from clickhouse_mcp.settings import load_settings

logger = logging.getLogger(__name__)


class _CorrelationFilter(logging.Filter):
    """Give records from third-party libraries a correlation ID."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "correlation_id"):
            record.correlation_id = runtime.get_correlation_id() or "init"
        return True


def register_helpers(allow_write_access: bool) -> None:
    """Apply runtime flags and register write tools unless read-only.

    Read tools register when ``clickhouse_mcp.helpers`` is imported. This
    function is deliberately separate from module import so
    ``CLICKHOUSE_ALLOW_WRITE_ACCESS`` takes effect before ``execute_sql``
    reaches the MCP registry.
    """
    runtime.set_read_only(not allow_write_access)
    if allow_write_access:
        from clickhouse_mcp import helpers

        helpers.register_writes()


def main() -> None:
    """Wire the client and run the stdio MCP server."""
    settings = load_settings()

    handler = logging.StreamHandler(sys.stderr)
    handler.addFilter(_CorrelationFilter())
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s [%(correlation_id)s] %(message)s",
        handlers=[handler],
    )

    runtime.set_client(create_client(settings))
    register_helpers(settings.allow_write_access)
    logger.info(
        "server_start",
        extra={
            "correlation_id": "init",
            "version": __version__,
            "host": settings.host,
            "read_only": not settings.allow_write_access,
        },
    )
    runtime.mcp.run(transport="stdio")


# Import domain modules for their read-tool registration side effects. They import
# the shared runtime, not this module, so there is no import cycle. The
# write-capable execute_sql tool is deferred: main() registers it via
# register_helpers() only when CLICKHOUSE_ALLOW_WRITE_ACCESS is enabled.
from clickhouse_mcp.helpers import databases, queries, tables  # noqa: E402,F401

if __name__ == "__main__":
    main()
