# Evaluations

`clickhouse.xml` contains ten read-only questions over the seed dataset in
`tests/integration/seed.sql`. Start the fixture and run the MCP server against
it:

```powershell
docker compose up -d
$env:CLICKHOUSE_HOST = "localhost"
$env:CLICKHOUSE_PORT = "18123"
$env:CLICKHOUSE_USER = "mcp_reader"
$env:CLICKHOUSE_PASSWORD = "mcp_reader"
```

Use the evaluation runner from the MCP builder skill, or answer the questions
manually with `list_databases`, `list_tables`, `describe_table` and
`execute_sql`. Every answer is stable for the seed data.
