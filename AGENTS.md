# AGENTS.md

## Purpose

An MCP server (stdio) for ClickHouse. The database is a required argument on every
database-touching tool call, not server state, so one server can query many databases.
See `README.md` (config, tools, envelopes) and `docs/architecture.md` (detailed
architecture, SDK v2, ClickHouse and testing rationale).

## Commands and verification tiers

- Install: `uv sync --group dev` (Python >= 3.14; creates `.venv`).
- `check` (edit loop): `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src`.
- `check:commit`: same as `check`, then `uv run pytest -q`.
- `check:full`: same as `check:commit` (CI runs the Python 3.14 and 3.15 matrix).
- Narrow loop: `uv run pytest tests/test_contracts.py -q` after changing a tool signature, env var, or module boundary.
- Run server: `uv run python -m clickhouse_mcp` with `CLICKHOUSE_HOST` and `CLICKHOUSE_USER` set. Logs go to stderr; stdout is MCP stdio only.
- Build image: `docker build -t clickhouse-mcp:dev .`.
- mypy config is `[tool.mypy]` in `pyproject.toml`; install deps before trusting editor "import could not be resolved" diagnostics.
- Dev shell is Windows PowerShell: prefer temp `.py` files over inline `python -c "..."`.

## Layout and module boundaries

Follows `forgejo-mcp` conventions; deviations: leaf `runtime.py` (no import cycle), ClickHouse client handle (no global HTTP client).

Under `src/clickhouse_mcp/`:

- `settings.py`: frozen `Settings`, `load_settings(env)` validation.
- `server.py`: thin wiring `load_settings(env)` -> `Settings` -> `create_client` -> stderr logging -> `runtime.mcp.run(transport="stdio")`.
- `runtime.py`: single `MCPServer`, injected client handle, `ContextVar` correlation ID, `ClickhouseMcpError`, `clickhouse_errors` decorator; helpers import it, it imports no helpers.
- `client.py`: ONLY module importing `clickhouse_connect`; owns identifier/SQL validation, read-only write gate, per-call DB routing, time/row caps, driver-method choice, result envelope.
- `schema.py`: shared `Annotated` argument aliases (descriptions, constraints). `results.py`: TypedDict result envelopes; return these (not `dict[str, Any]`) so the SDK publishes `outputSchema` and validates `structuredContent`.
- `helpers/`: one module per domain (`databases`, `tables`, `queries`); plain sync `do_*(client, ...)` helpers; read-only `@mcp.tool` wrappers register at import; deferred write-capable `execute_sql` wrapper registered by `helpers.register_writes()`; tests call `do_*` with a fake driver.
- Entrypoint: `python -m clickhouse_mcp` -> `__main__.py` -> `server.main()`; importing `clickhouse_mcp.helpers.*` registers tools as a side effect.
- `database` is NEVER global state; no `CLICKHOUSE_DATABASE` setting; every DB-touching tool requires a `database` argument.

## Config / env conventions

- `.env.example` is the canonical list; `load_settings(env)` accepts a mapping so tests do not monkeypatch `os.environ`.
- Required: `CLICKHOUSE_HOST`, `CLICKHOUSE_USER`. Optional: `CLICKHOUSE_PASSWORD`, `CLICKHOUSE_PORT`, `CLICKHOUSE_SECURE`, `CLICKHOUSE_VERIFY`, `CLICKHOUSE_TIMEOUT`, `CLICKHOUSE_MAX_ROWS`, `CLICKHOUSE_ALLOW_WRITE_ACCESS` (defaults in `README.md`).
- Writes/DDL off by default: `client.execute` rejects non-read statements and sends `readonly=1`/`allow_ddl=0` unless `CLICKHOUSE_ALLOW_WRITE_ACCESS` is true. Local keyword gate is defense-in-depth, not access control; the ClickHouse user/profile is authoritative.
- Booleans accept `true/false/1/0/yes/no/on/off` (case-insensitive); invalid values raise `RuntimeError` at startup.
- `tests/test_contracts.py` scans source env read sites with literal keys (plus `CLICKHOUSE_` tokens for indirect reads) and fails on a variable missing from `.env.example`.

## Key rules and pitfalls

- mcp SDK v2: import `from mcp.server import MCPServer` (`FastMCP` removed); tool names = function names, descriptions = docstrings, arg schemas = annotations (`schema.py` aliases); return a `results.py` TypedDict; `MCPServer` carries title, description, instructions, version.
- Set all four annotation hints: `READ_ONLY` for read-only tools, `WRITE_CAPABLE` for `execute_sql` (or any future mutating tool).
- Tools/helpers stay synchronous (SDK runs calls on an AnyIO worker thread; one injected client serves concurrent statements). Sharing is only safe with sessions disabled: `create_client` passes `autogenerate_session_id=False`. Never reintroduce a generated session ID, a lock, or per-thread clients (rationale in `docs/architecture.md`).
- Anticipated failures: raise `runtime.ClickhouseMcpError(code, message)` (a `ToolError` subclass), not plain `RuntimeError` (reaches the model as generic `Error executing tool <name>`). `clickhouse_errors` owns call logging, redaction (including positional `sql`) and the correlation ID; do not log in wrappers.
- `database` and `table` validated as simple identifiers before any driver call; values such as a table filter pass as bound query parameters.
- Per-call routing uses `settings={"database": ...}` (`settings` are HTTP query parameters in clickhouse-connect 1.13; `transport_settings` are headers). Never format `database` into SQL text.
- One statement per tool call; `client.validate_sql` blanks comments, respects quoted text, ignores trailing semicolons, rejects a second statement.
- `execute` sets `max_execution_time`, `max_result_rows`, `max_block_size`, `result_overflow_mode=break`, returns `truncated` when capped, and wraps row-returning `SELECT`/`WITH`/`EXPLAIN` in `SELECT * FROM (<sql>) LIMIT n+1`; `FORMAT`/`SETTINGS` queries are not wrapped (rationale in `docs/architecture.md`).
- Read-only mode rejects query-level `SETTINGS` locally; ClickHouse `readonly=1` is the authoritative guard. In write mode caps are best-effort.
- List tools paginate with `limit`/`offset`, return `returned_count`, `has_more`, `next_offset`, `query_id`; `limit` is clamped to `CLICKHOUSE_MAX_ROWS`.
- Query statements (`SELECT`/`SHOW`/`DESCRIBE`/`DESC`/`EXPLAIN`/`WITH`) use `client.query`; everything else `client.command` (routing heuristic, not a safety check: `execute_sql` is full SQL).
- Secrets/logging: pass live credentials via env, never in source. Logs stay on stderr; SQL arguments are never logged; driver messages redact credentials and long literals while keeping short table/column/setting names for diagnosis.

## Testing rules

- No network calls in unit tests. Use a fake driver with `query()` and `command()`, wrapped in `ClientHandle(driver=fake, settings=...)`.
- Fixtures live in test files (no `conftest.py`). Inject via `runtime.set_client(handle)`, clear with `runtime.set_client(None)`.
- `tests/test_contracts.py` checks registered tools match the README table, DB-touching tools require `database`, helpers do not import the driver or read env, tool docstrings are one-line, output schemas/annotations match envelopes, and the env contract holds.
- Live checks: `tests/test_integration.py`, skipped unless `CLICKHOUSE_INTEGRATION=1`; `compose.yaml` seeds the fixture. Eval set: `evals/clickhouse.xml`.

## Add a new tool (recipe)

1. Put `do_<tool>(client: ClientHandle, ...)` in the right helper module; call `client.execute(...)`, pass `database` through and validate other identifiers with `validate_identifier`. List tools: validate `limit`/`offset` with `validate_page` and pass `max_rows=limit` so the extra probe row survives.
2. Decorate the helper with `@runtime.clickhouse_errors`.
3. Add a thin `@runtime.mcp.tool()` wrapper with a one-line docstring; annotate args with `schema.py` aliases and return with a `results.py` TypedDict. Use `annotations=runtime.READ_ONLY` only for genuinely read-only tools. Do not log in the wrapper.
4. Require `database: DatabaseName` on every DB-touching tool.
5. Add a helper test with a fake driver in `tests/test_<domain>.py` and update output-schema assertions in `tests/test_contracts.py`.
6. Add one README tool-table row with the exact function name and args.
7. Run `uv run pytest tests/test_contracts.py -q`, then `check:commit`.

## Docs index

All Live: `README.md` (config, tools, envelopes), `.env.example` (env vars), `pyproject.toml` (dependencies, scripts, Python), `compose.yaml` (seeded ClickHouse for integration tests), `evals/clickhouse.xml` (eval questions/answers), `docs/architecture.md` (architecture/SDK/ClickHouse/testing rationale), `AGENTS.md` (commands, layout, conventions, verification tiers).

Code and this instruction file win over Live docs; Live docs win over `README.md` prose where they disagree. If you change a convention, change this file in the same commit.
