# AGENTS.md

## Commands and verification tiers

- Install: `uv sync --group dev` (Python >= 3.12; creates `.venv`).
- `check` (edit loop): `uv run pyright`.
- `check:commit`: `uv run pyright` then `uv run pytest -q`.
- `check:full`: same as `check:commit` (CI adds the Python 3.12/3.13 matrix).
- Narrow loop: `uv run pytest tests/test_contracts.py -q` after changing a tool
  signature, env var, or module boundary.
- Run the server: `uv run python -m clickhouse_mcp` with `CLICKHOUSE_HOST` and
  `CLICKHOUSE_USER` set. Logs go to stderr; stdout is MCP stdio only.
- Build image: `docker build -t clickhouse-mcp:dev .`.
- Committed `pyrightconfig.json` points at `.venv`; install deps before trusting
  editor "import could not be resolved" diagnostics.
- The dev shell is Windows PowerShell: prefer temp `.py` files over inline
  `python -c "..."` to avoid quoting problems.

## Layout / architecture

This repo follows the conventions of `forgejo-mcp` with two deliberate
deviations: a leaf `runtime.py` instead of an import cycle, and a ClickHouse
client handle instead of a global HTTP client.

- `src/clickhouse_mcp/server.py`: `load_settings(env)` -> frozen `Settings` ->
  `create_client` -> stderr logging -> `runtime.mcp.run(transport="stdio")`.
- `src/clickhouse_mcp/runtime.py`: the single `MCPServer`, injected client
  handle, `ContextVar` correlation ID, `ClickhouseMcpError`, and the
  `clickhouse_errors` decorator. Helpers import this module; it imports no
  helpers, so there is no cycle.
- `src/clickhouse_mcp/client.py`: the ONLY module that imports
  `clickhouse_connect`. It owns identifier/SQL validation, per-call database
  routing, time/row caps, driver-method choice, and the result envelope.
- `src/clickhouse_mcp/helpers/` — one module per domain (`databases`, `tables`,
  `queries`). Each has plain synchronous `do_*(client, ...)` helpers plus thin
  `@mcp.tool` registrations. Tests call `do_*` directly with a fake driver.
- Entrypoint: `python -m clickhouse_mcp` -> `__main__.py` -> `server.main()`.
  Importing `clickhouse_mcp.helpers.*` registers tools as a side effect.
- `database` is NEVER global state. There is no `CLICKHOUSE_DATABASE` setting,
  and every DB-touching tool requires a `database` argument.

## Config / env conventions

- `.env.example` is the canonical list. `load_settings(env)` accepts a mapping
  so tests do not monkeypatch `os.environ`.
- Required: `CLICKHOUSE_HOST`, `CLICKHOUSE_USER`. Optional: `CLICKHOUSE_PASSWORD`,
  `CLICKHOUSE_PORT`, `CLICKHOUSE_SECURE`, `CLICKHOUSE_VERIFY`,
  `CLICKHOUSE_TIMEOUT`, `CLICKHOUSE_MAX_ROWS`.
- Booleans accept `true/false/1/0/yes/no` (case-insensitive); invalid values
  raise `RuntimeError` at startup.
- `tests/test_contracts.py` scans source for `os.environ[...]` reads and fails
  on a variable missing from `.env.example`.

## mcp SDK v2 pitfalls

- Import is `from mcp.server import MCPServer`; `FastMCP` was removed in v2.
- Tool names are function names; descriptions come from docstrings; argument
  schemas come from annotations.
- Tools and helpers stay synchronous. SDK v2 runs them on worker threads, so no
  mutable session is shared without the driver's own pooling.
- Raise `ToolError` subclasses for anticipated failures. A plain `RuntimeError`
  reaches the model as a generic `Error executing tool <name>`; use
  `runtime.ClickhouseMcpError(code, message)` instead.
- `clickhouse_errors` binds call arguments to parameter names before logging, so
  a positional `sql` argument is redacted too. Driver messages have password
  assignments and quoted literals redacted; logs stay on stderr.

## ClickHouse conventions

- `database` and `table` are validated as simple identifiers before any driver
  call; values such as a table filter are passed as bound query parameters.
- Per-call routing uses `settings={"database": ...}`. In clickhouse-connect
  1.13, `settings` become HTTP query parameters (so unqualified table names
  resolve in the requested database), while `transport_settings` are headers.
  Never format `database` into SQL text.
- One statement per tool call. `client.validate_sql` blanks comments, respects
  quoted text, ignores trailing semicolons, and rejects a second statement.
- `execute` sets `max_execution_time`, `max_result_rows` and
  `result_overflow_mode=break`; callers receive `truncated` when the cap bit.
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
  `database`, helpers do not import the driver or env, and every registered
  tool docstring is a one-line description.
- Live checks against a real ClickHouse are manual; pass credentials via env,
  never in source.

## Add a new tool (recipe)

1. Put `do_<tool>(client: ClientHandle, ...)` in the right helper module.
2. Call `client.execute(...)`; pass `database` through and validate any other
   identifier with `validate_identifier`.
3. Decorate the helper with `@runtime.clickhouse_errors`.
4. Add a thin `@runtime.mcp.tool()` wrapper with a one-line docstring; use
   `annotations=runtime.READ_ONLY` only for genuinely read-only tools.
5. Require `database: str` on every DB-touching tool.
6. Add a helper test with a fake driver in `tests/test_<domain>.py`.
7. Add one README tool-table row with the exact function name and args.
8. Run `uv run pytest tests/test_contracts.py -q`, then `check:commit`.

## Docs index

| Doc | Trust | Consult when |
| --- | --- | --- |
| `README.md` | Live | Configuring the server, tool list, result envelopes |
| `.env.example` | Live | Adding or renaming an environment variable |
| `pyproject.toml` | Live | Dependencies, scripts, Python version |
| `AGENTS.md` | Live | Commands, layout, conventions, verification tiers |

Code and this instruction file win over Live docs; Live docs win over
`README.md` prose where they disagree. If you change a convention, change this
file in the same commit.
