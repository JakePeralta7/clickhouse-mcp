"""Tool domains.

Importing a helper module registers its tools on the shared ``mcp`` server in
``clickhouse_mcp.runtime``. Domain logic stays in plain ``do_*`` functions that
take a ``ClientHandle`` first, so tests never go through MCP transport.
"""
