# AGENTS.md

## Purpose

An MCP server (stdio) for ClickHouse. The database is a required argument on every database-touching tool call, not server state, so one server can query many databases. See `README.md`.

## Commands and verification tiers

- Install: `uv sync --group dev` (Python >= 3.14; creates `.venv`).
- `check` (edit loop): `uv run ruff check .` then `uv run ruff format --check .`
  then `uv run mypy src`.
- `check:commit`: `uv run ruff check .`, `uv run ruff format --check .`,
  `uv run mypy src`, then `uv run pytest -q`.
- `check:full`: same as `check:commit` (CI runs the Python 3.14 and 3.15 matrix).
- Narrow loop: `uv run pytest tests/test_contracts.py -q` after changing a tool
  signature, env var, or module boundary.
- Run the server: `uv run python -m clickhouse_mcp` with `CLICKHOUSE_HOST` and
  `CLICKHOUSE_USER` set. Logs go to stderr; stdout is MCP stdio only.
- Build image: `docker build -t clickhouse-mcp:dev .`.
- mypy config lives in `pyproject.toml` (`[tool.mypy]`); install deps
  (`uv sync --group dev`, which creates `.venv`) before trusting editor
  "import could not be resolved" diagnostics.
- The dev shell is Windows PowerShell: prefer temp `.py` files over inline
  `python -c "..."` to avoid quoting problems.

## Layout / architecture

This repo follows the conventions of `forgejo-mcp` with two deliberate
deviations: a leaf `runtime.py` instead of an import cycle, and a ClickHouse
client handle instead of a global HTTP client.

- `src/clickhouse_mcp/settings.py`: frozen `Settings` and `load_settings(env)`
  validation.
- `src/clickhouse_mcp/server.py`: thin wiring/entrypoint: `load_settings(env)` ->
  frozen `Settings` -> `create_client` -> stderr logging ->
  `runtime.mcp.run(transport="stdio")`.
- `src/clickhouse_mcp/runtime.py`: the single `MCPServer`, injected client
  handle, `ContextVar` correlation ID, `ClickhouseMcpError`, and the
  `clickhouse_errors` decorator. Helpers import this module; it imports no
  helpers, so there is no cycle.
- `src/clickhouse_mcp/client.py`: the ONLY module that imports
  `clickhouse_connect`. It owns identifier/SQL validation, the read-only write
  gate, per-call database routing, time/row caps, driver-method choice, and the
  result envelope.
- `src/clickhouse_mcp/schema.py`: shared `Annotated` argument aliases used by the
  tool wrappers (descriptions, length/range constraints).
- `src/clickhouse_mcp/results.py`: TypedDict result envelopes. Returning these
  (not `dict[str, Any]`) gives the SDK a real `outputSchema` and validates
  `structuredContent`.
- `src/clickhouse_mcp/helpers/` — one module per domain (`databases`, `tables`,
  `queries`). Each has plain synchronous `do_*(client, ...)` helpers; read-only
  `@mcp.tool` wrappers register at import, and the deferred write-capable
  `execute_sql` wrapper is registered by `helpers.register_writes()`. Tests call
  `do_*` directly with a fake driver.
- Entrypoint: `python -m clickhouse_mcp` -> `__main__.py` -> `server.main()`.
  Importing `clickhouse_mcp.helpers.*` registers tools as a side effect.
- `database` is NEVER global state. There is no `CLICKHOUSE_DATABASE` setting,
  and every DB-touching tool requires a `database` argument.

## Config / env conventions

- `.env.example` is the canonical list. `load_settings(env)` accepts a mapping
  so tests do not monkeypatch `os.environ`.
- Required: `CLICKHOUSE_HOST`, `CLICKHOUSE_USER`. Optional: `CLICKHOUSE_PASSWORD`,
  `CLICKHOUSE_PORT`, `CLICKHOUSE_SECURE`, `CLICKHOUSE_VERIFY`,
  `CLICKHOUSE_TIMEOUT`, `CLICKHOUSE_MAX_ROWS`, `CLICKHOUSE_ALLOW_WRITE_ACCESS`.
- Writes and DDL are off by default: `client.execute` rejects non-read statements
  and sends `readonly=1`/`allow_ddl=0` unless `CLICKHOUSE_ALLOW_WRITE_ACCESS` is
  true. The local keyword gate is defense-in-depth, not access control; the
  ClickHouse user/profile remains authoritative.
- Booleans accept `true/false/1/0/yes/no/on/off` (case-insensitive); invalid values
  raise `RuntimeError` at startup.
- `tests/test_contracts.py` scans source for env read sites with literal keys
  (plus `CLICKHOUSE_` tokens for indirect reads) and fails on a variable missing
  from `.env.example`.

## mcp SDK v2 pitfalls

- Import is `from mcp.server import MCPServer`; `FastMCP` was removed in v2.
- Tool names are function names; descriptions come from docstrings; argument
  schemas come from annotations. Use the `schema.py` aliases so parameters carry
  descriptions and constraints.
- Return a TypedDict from `results.py`; the SDK publishes `outputSchema` and
  validates `structuredContent`. `MCPServer` carries title, description,
  instructions and version.
- Set all four annotation hints: `READ_ONLY` for read-only tools and
  `WRITE_CAPABLE` for `execute_sql` (or any future mutating tool).
- Tools and helpers stay synchronous. SDK v2 runs each call on an AnyIO worker
  thread, so one injected client serves concurrent statements. ClickHouse Connect
  clients are only safe to share with sessions disabled: `create_client` passes
  `autogenerate_session_id=False` (the driver's documented shared-client mode).
  Do not reintroduce a generated session ID; overlapping calls then fail with
  "Attempt to execute concurrent queries within the same session". A lock would
  serialize tool calls, and per-thread clients would multiply connection pools
  for session state nothing uses (one statement per call).
- Raise `ToolError` subclasses for anticipated failures. A plain `RuntimeError`
  reaches the model as a generic `Error executing tool <name>`; use
  `runtime.ClickhouseMcpError(code, message)` instead.
- `clickhouse_errors` binds call arguments to parameter names before logging, so
  a positional `sql` argument is redacted too. Driver messages redact credentials
  and long literals while keeping short table/column/setting names for diagnosis;
  logs stay on stderr.

## ClickHouse conventions

- `database` and `table` are validated as simple identifiers before any driver
  call; values such as a table filter are passed as bound query parameters.
- Per-call routing uses `settings={"database": ...}`. In clickhouse-connect
  1.13, `settings` become HTTP query parameters (so unqualified table names
  resolve in the requested database), while `transport_settings` are headers.
  Never format `database` into SQL text.
- One statement per tool call. `client.validate_sql` blanks comments, respects
  quoted text, ignores trailing semicolons, and rejects a second statement.
- `execute` sets `max_execution_time`, `max_result_rows`, `max_block_size` and
  `result_overflow_mode=break`; callers receive `truncated` when the cap bit.
  The matching `max_block_size` keeps `break` from returning a full 65,536-row
  block, and row-returning `SELECT`/`WITH`/`EXPLAIN` statements are wrapped in
  `SELECT * FROM (<sql>) LIMIT n+1` so the transfer cap is real. `FORMAT` and
  `SETTINGS` queries are not wrapped.
- Read-only mode also rejects query-level `SETTINGS` clauses locally; ClickHouse's
  `readonly=1` is the authoritative guard. In write mode the caps are best-effort.
- List tools paginate with `limit`/`offset` and return `returned_count`,
  `has_more`, `next_offset` and `query_id`; `limit` is clamped to
  `CLICKHOUSE_MAX_ROWS`.
- Query statements (`SELECT/SHOW/DESCRIBE/DESC/EXPLAIN/WITH`) use
  `client.query`; everything else uses `client.command`. This is a routing
  heuristic, not a safety check: `execute_sql` really is full SQL.

## Testing rules

- No network calls in unit tests. Use a fake driver object with `query()` and
  `command()` methods, wrapped in `ClientHandle(driver=fake, settings=...)`.
- Fixtures live in the test files (no `conftest.py`). Inject via
  `runtime.set_client(handle)` and clear with `runtime.set_client(None)`.
- `tests/test_contracts.py` introspects `runtime.mcp.list_tools()` and asserts
  the registered tools match the README table, every DB-touching tool requires
  `database`, helpers do not import the driver or env, every registered tool
  docstring is a one-line description, and the output schemas/annotations match
  the expected envelopes.
- Live checks live in `tests/test_integration.py` and are skipped unless
  `CLICKHOUSE_INTEGRATION=1`; `compose.yaml` seeds the fixture. The evaluation
  set is `evals/clickhouse.xml`.
- No network calls in unit tests. Pass live credentials via env, never in source.

## Add a new tool (recipe)

1. Put `do_<tool>(client: ClientHandle, ...)` in the right helper module.
2. Call `client.execute(...)`; pass `database` through and validate any other
   identifier with `validate_identifier`. For list tools, validate `limit`/`offset`
   with `validate_page` and pass `max_rows=limit` so the extra probe row survives.
3. Decorate the helper with `@runtime.clickhouse_errors`.
4. Add a thin `@runtime.mcp.tool()` wrapper with a one-line docstring; annotate
   arguments with the `schema.py` aliases and the return with a `results.py`
   TypedDict. Use `annotations=runtime.READ_ONLY` only for genuinely read-only
   tools. Do not log in the wrapper: `clickhouse_errors` owns call logging and
   the correlation ID, so logs and the ClickHouse `query_id` stay in step.
5. Require `database: DatabaseName` on every DB-touching tool.
6. Add a helper test with a fake driver in `tests/test_<domain>.py` and update the
   output-schema assertions in `tests/test_contracts.py`.
7. Add one README tool-table row with the exact function name and args.
8. Run `uv run pytest tests/test_contracts.py -q`, then `check:commit`.

## Docs index

| Doc | Trust | Consult when |
| --- | --- | --- |
| `README.md` | Live | Configuring the server, tool list, result envelopes |
| `.env.example` | Live | Adding or renaming an environment variable |
| `pyproject.toml` | Live | Dependencies, scripts, Python version |
| `compose.yaml` | Live | Running the seeded ClickHouse for integration tests |
| `evals/clickhouse.xml` | Live | Evaluation questions and stable answers |
| `AGENTS.md` | Live | Commands, layout, conventions, verification tiers |

Code and this instruction file win over Live docs; Live docs win over
`README.md` prose where they disagree. If you change a convention, change this
file in the same commit.
