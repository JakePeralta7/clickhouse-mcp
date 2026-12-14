"""Tool domains and the write-tool registration entry point.

Importing a helper module registers its **read** tools on the shared ``mcp``
server in ``clickhouse_mcp.runtime``. The write-capable ``execute_sql`` tool
is registered by :func:`register_writes`, which ``server.main`` calls only
when ``CLICKHOUSE_ALLOW_WRITE_ACCESS`` is enabled, so read-only deployments
do not advertise it. Domain logic stays in plain ``do_*`` functions that
take a ``ClientHandle`` first, so tests never go through MCP transport.
"""

from __future__ import annotations

from clickhouse_mcp.helpers import databases, queries, tables

# Modules with write-capable tools to defer. ``databases`` and ``tables``
# register read-only tools at import and have no writes to defer.
_MODULES = (queries,)

_writes_registered = False


def register_writes() -> None:
    """Register write tools for every domain exactly once."""
    global _writes_registered
    if _writes_registered:
        return
    for module in _MODULES:
        module.register_writes()
    _writes_registered = True


def writes_registered() -> bool:
    """Report whether write tools were registered in this process."""
    return _writes_registered


__all__ = ["databases", "register_writes", "tables", "writes_registered"]
