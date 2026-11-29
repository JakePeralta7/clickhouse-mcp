# clickhouse-mcp

An MCP server (stdio) for [ClickHouse](https://clickhouse.com). The database is
a **required argument on every database-touching tool call**, not server state:
one server can answer questions about many databases without reconnecting.

Built with the official [`mcp`](https://pypi.org/project/mcp/) SDK v2 and
[`clickhouse-connect`](https://pypi.org/project/clickhouse-connect/). Connection
details come from environment variables; the per-call `database` is validated
as a simple identifier and routed through the driver's per-query database
setting. It is never interpolated into SQL.

> **Safety model:** `execute_sql` runs full SQL, including DDL and DML. Access
> control lives in ClickHouse, not in this server. Deploy it with a dedicated,
> least-privilege ClickHouse user; the configured credentials can read or change
> any database whose name passes identifier validation. Queries are capped by
> `CLICKHOUSE_TIMEOUT` and `CLICKHOUSE_MAX_ROWS`.

## Configuration (environment variables)

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `CLICKHOUSE_HOST` | yes | — | ClickHouse hostname or IP |
| `CLICKHOUSE_USER` | yes | — | ClickHouse user |
| `CLICKHOUSE_PASSWORD` | no | empty | Password for the user |
| `CLICKHOUSE_PORT` | no | driver default | HTTP/HTTPS port (`8123` / `8443`) |
| `CLICKHOUSE_SECURE` | no | `false` | Use HTTPS/TLS |
| `CLICKHOUSE_VERIFY` | no | `true` | Verify TLS certificate |
| `CLICKHOUSE_TIMEOUT` | no | `30` | Connect/read timeout and max execution time, seconds |
| `CLICKHOUSE_MAX_ROWS` | no | `1000` | Hard cap on rows returned per call |

There is intentionally **no** `CLICKHOUSE_DATABASE` variable. Booleans accept
`true/false/1/0/yes/no` (case-insensitive); invalid values abort startup.
`.env.example` is the canonical list of variables.

## Tools

| Tool | Description | Read-only |
| --- | --- | --- |
| `list_databases()` | List databases visible to the configured user | yes |
| `list_tables(database)` | List tables in `database` | yes |
| `describe_table(database, table)` | Describe one table in `database` | yes |
| `execute_sql(database, sql, max_rows)` | Run one SQL statement in `database` (SELECT, DDL or DML) | no |

`database` and `table` must be simple identifiers: letters, digits and
underscores, starting with a letter or underscore, at most 128 characters.
Quoted, dotted or Unicode names are rejected. This is a deliberate ceiling: it
keeps caller-controlled names safe without a parser. `sql` must contain exactly
one statement; trailing semicolons are ignored, semicolons inside string
literals are fine, and a second statement is rejected.

List tools return `{"items": [...], "total_count": n}`. `execute_sql` returns:

```json
{
  "database": "analytics",
  "query_id": "abc123def456",
  "columns": ["event", "count"],
  "data": [["click", 42]],
  "row_count": 1,
  "truncated": false,
  "summary": "OK",
  "statistics": {"read_rows": 100, "elapsed_ns": 1234567}
}
```

For DDL/DML, `columns` and `data` are empty, `row_count` is 0, and `summary`
carries the driver's result. Each call gets a correlation ID that is also sent
to ClickHouse as `query_id`, so stderr logs and `system.query_log` line up.
Logs go to stderr only; stdout is reserved for MCP stdio transport. SQL arguments
are never logged, and credentials/quoted literals in driver messages are
redacted.

Failures are surfaced as MCP tool errors with a code prefix:
`INVALID_INPUT` (including invalid database/table names), `QUERY_FAILED` or
`CONFIG_ERROR`. Driver messages are redacted before they reach the model.

## Example client configuration

```json
{
  "mcpServers": {
    "clickhouse": {
      "command": "uvx",
      "args": ["clickhouse-mcp"],
      "env": {
        "CLICKHOUSE_HOST": "clickhouse.internal",
        "CLICKHOUSE_USER": "mcp_reader",
        "CLICKHOUSE_PASSWORD": "from-your-secret-store"
      }
    }
  }
}
```

Docker:

```json
{
  "mcpServers": {
    "clickhouse": {
      "command": "docker",
      "args": ["run", "--rm", "-i",
               "-e", "CLICKHOUSE_HOST", "-e", "CLICKHOUSE_USER",
               "-e", "CLICKHOUSE_PASSWORD", "ghcr.io/<owner>/clickhouse-mcp:latest"]
    }
  }
}
```

## Development

- `uv sync --group dev`
- `uv run pytest -q` (tests, including the tool-contract checks)
- `uv run pyright` (type check)
- `uv run python -m clickhouse_mcp` (fails fast without host/user)

See `AGENTS.md` for the module layout, verification tiers and the add-a-tool
recipe.
