"""The only place clickhouse-mcp talks to ClickHouse.

The production driver is wrapped in a small handle that carries the validated
settings alongside the driver. Every statement goes through :func:`execute`,
which validates the per-call database identifier, routes the statement through
transport settings, caps time and rows, and returns one result envelope.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import clickhouse_connect

from clickhouse_mcp._version import __version__
from clickhouse_mcp.results import ExecuteSqlResult

if TYPE_CHECKING:
    from clickhouse_mcp.settings import Settings

_NAME = "clickhouse-mcp"

_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_FIRST_WORD = re.compile(r"^\s*([A-Za-z]+)")
_ROW_STATEMENT_KEYWORDS = frozenset(
    {"SELECT", "SHOW", "DESCRIBE", "DESC", "EXPLAIN", "WITH", "EXISTS"}
)
_READ_STATEMENT_KEYWORDS = frozenset(
    {"SELECT", "SHOW", "DESCRIBE", "DESC", "EXPLAIN", "WITH", "EXISTS"}
)
_INTO_OUTFILE = re.compile(r"\bINTO\s+OUTFILE\b", re.IGNORECASE)
_DOLLAR_QUOTE = re.compile(r"\$(?:[A-Za-z_][A-Za-z0-9_]*)?\$")
_SETTINGS_CLAUSE = re.compile(r"\bSETTINGS\s+[A-Za-z_][A-Za-z0-9_]*\s*=", re.IGNORECASE)
_WRAP_ROWS_KEYWORDS = frozenset({"SELECT", "WITH", "EXPLAIN"})
_FORMAT_CLAUSE = re.compile(r"\bFORMAT\b", re.IGNORECASE)
_STATISTIC_KEYS = (
    "read_rows",
    "read_bytes",
    "written_rows",
    "written_bytes",
    "elapsed_ns",
)
_MAX_BLOCK_SIZE = 65_536


@dataclass(frozen=True)
class ClientHandle:
    """Injected driver plus the settings that govern every statement."""

    driver: Any = field(repr=False)
    settings: Settings


def create_client(settings: Settings) -> ClientHandle:
    """Build the production ClickHouse client handle from environment settings."""
    driver = clickhouse_connect.get_client(
        host=settings.host,
        port=settings.port,
        username=settings.user,
        password=settings.password,
        secure=settings.secure,
        verify=settings.verify,
        connect_timeout=settings.timeout,
        send_receive_timeout=settings.timeout,
        client_name=f"{_NAME}/{__version__}",
        # The MCP SDK runs synchronous tools on worker threads, so this one
        # client serves concurrent statements. With an auto-generated session
        # ID the driver rejects overlapping calls ("Attempt to execute
        # concurrent queries within the same session"); disabling sessions is
        # the driver's documented way to share a client across threads. No
        # statement here needs session state: every call is one statement and
        # database/language settings travel per request.
        autogenerate_session_id=False,
    )
    return ClientHandle(driver=driver, settings=settings)


def validate_identifier(name: str, label: str) -> str:
    """Accept only simple ClickHouse identifiers.

    Quoted, dotted or Unicode identifiers are rejected on purpose: the name is
    caller-controlled, so it must be safe to use without interpolation. The
    ceiling is documented in the README; a stricter parser would be needed to
    widen it.
    """
    if not isinstance(name, str) or not _IDENTIFIER.fullmatch(name) or len(name) > 128:
        raise ValueError(
            f"{label}: expected a simple identifier "
            "(letters, digits and underscores, starting with a letter or underscore)"
        )
    return name


def validate_page(limit: int, offset: int, max_rows: int) -> tuple[int, int]:
    """Validate and clamp the limit/offset pair used by paginated list tools."""
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise ValueError(f"limit: must be >= 1 (got {limit!r})")
    if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
        raise ValueError(f"offset: must be >= 0 (got {offset!r})")
    return min(limit, max_rows), offset


def _strip_comments(sql: str) -> str:
    """Blank out SQL comments while preserving quoted text and line breaks."""
    out: list[str] = []
    index = 0
    quote: str | None = None
    line_comment = False
    block_comment = False

    while index < len(sql):
        char = sql[index]
        following = sql[index + 1] if index + 1 < len(sql) else ""

        if line_comment:
            out.append("\n" if char == "\n" else " ")
            if char == "\n":
                line_comment = False
            index += 1
            continue

        if block_comment:
            if char == "*" and following == "/":
                out.extend((" ", " "))
                index += 2
                block_comment = False
            else:
                out.append("\n" if char == "\n" else " ")
                index += 1
            continue

        if quote is not None:
            out.append(char)
            if char == "\\" and quote in ("'", '"') and index + 1 < len(sql):
                out.append(sql[index + 1])
                index += 2
                continue
            if char == quote:
                quote = None
            index += 1
            continue

        if char in ("'", '"', "`"):
            quote = char
            out.append(char)
            index += 1
            continue
        if char == "$":
            match = _DOLLAR_QUOTE.match(sql, index)
            if match:
                tag = match.group(0)
                end = sql.find(tag, match.end())
                if end == -1:
                    out.append(sql[index:])
                    index = len(sql)
                else:
                    end += len(tag)
                    out.append(sql[index:end])
                    index = end
                continue
        if char == "-" and following == "-":
            line_comment = True
            out.extend((" ", " "))
            index += 2
            continue
        if char == "#":
            line_comment = True
            out.append(" ")
            index += 1
            continue
        if char == "/" and following == "*":
            block_comment = True
            out.extend((" ", " "))
            index += 2
            continue

        out.append(char)
        index += 1

    return "".join(out)


def _mask_literals(sql: str) -> str:
    """Blank quoted content so statement separators inside strings are ignored."""
    out: list[str] = []
    index = 0
    quote: str | None = None

    while index < len(sql):
        char = sql[index]
        if quote is not None:
            if char == "\\" and quote in ("'", '"') and index + 1 < len(sql):
                out.extend((" ", " "))
                index += 2
                continue
            out.append(char if char == quote else " ")
            if char == quote:
                quote = None
            index += 1
            continue
        if char in ("'", '"', "`"):
            quote = char
            out.append(char)
            index += 1
            continue
        if char == "$":
            match = _DOLLAR_QUOTE.match(sql, index)
            if match:
                tag = match.group(0)
                end = sql.find(tag, match.end())
                out.append(tag)
                if end == -1:
                    out.extend(" " * (len(sql) - match.end()))
                    index = len(sql)
                else:
                    out.extend(" " * (end - match.end()))
                    out.append(tag)
                    index = end + len(tag)
                continue
        out.append(char)
        index += 1

    return "".join(out)


def validate_sql(sql: str) -> str:
    """Validate one-statement-per-call and return the normalized statement."""
    if not isinstance(sql, str) or not sql.strip():
        raise ValueError("sql: must be a non-empty string")
    if "\x00" in sql:
        raise ValueError("sql: must not contain NUL bytes")

    statement = _strip_comments(sql).strip().rstrip(";").strip()
    if not statement:
        raise ValueError("sql: must contain a statement")

    scan = _strip_comments(_mask_literals(sql)).strip().rstrip(";").strip()
    if ";" in scan:
        raise ValueError("sql: pass exactly one statement per tool call")
    return statement


def _first_keyword(statement: str) -> str:
    """Return the statement's first keyword, or an empty string."""
    match = _FIRST_WORD.match(statement)
    return match.group(1).upper() if match else ""


def _returns_rows(statement: str) -> bool:
    """Choose the driver method by the statement's first keyword."""
    return _first_keyword(statement) in _ROW_STATEMENT_KEYWORDS


def _is_read_only(statement: str) -> bool:
    """Classify a statement for the client-side write gate.

    This is defense-in-depth, not a security boundary: the ClickHouse user and
    its settings remain the authoritative access control. Quoted text and
    comments are masked so they cannot produce false keyword matches.
    """
    if _first_keyword(statement) not in _READ_STATEMENT_KEYWORDS:
        return False
    scan = _strip_comments(_mask_literals(statement))
    return _INTO_OUTFILE.search(scan) is None


def _cap_query(statement: str, limit: int) -> str:
    """Wrap row-returning SQL in an outer LIMIT so the fetch cap is real.

    ``max_result_rows``/``break`` stops at block boundaries, and some sources
    (notably memory tables) hand back a full 65k-row block. An outer LIMIT stops
    the transfer at ``limit + 1`` regardless of the source block size. FORMAT and
    SETTINGS clauses are left alone because wrapping them changes their scope.
    """
    scan = _strip_comments(_mask_literals(statement))
    if (
        _first_keyword(statement) in _WRAP_ROWS_KEYWORDS
        and _FORMAT_CLAUSE.search(scan) is None
        and _SETTINGS_CLAUSE.search(scan) is None
    ):
        return f"SELECT * FROM ({statement}) LIMIT {limit + 1}"
    return statement


def _command_summary(value: Any) -> str:
    if isinstance(value, (str, int)):
        return str(value)[:200]
    return "OK"


def _json_safe(value: Any) -> Any:
    """Return a JSON-safe value, replacing non-finite floats with ``None``.

    ClickHouse can return ``nan``/``inf`` for Float columns. Python's JSON
    encoder emits those as ``NaN``/``Infinity``, which are not valid JSON and
    are rejected by many clients. ``None`` is the portable representation.
    """
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    return value


def _coerce_stat(value: Any) -> Any:
    """Convert driver summary strings to numbers when they look numeric."""
    if isinstance(value, bool) or isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            try:
                return float(value)
            except ValueError:
                return value
    return value


def execute(
    handle: ClientHandle,
    database: str,
    sql: str,
    *,
    max_rows: int | None = None,
    query_id: str | None = None,
    parameters: dict[str, Any] | None = None,
) -> ExecuteSqlResult:
    """Execute one statement in ``database`` and return the standard envelope."""
    database = validate_identifier(database, "database")
    statement = validate_sql(sql)

    # Defense in depth: registration-time gating is the primary gate
    # (execute_sql is not advertised in read-only mode); these per-call
    # checks still apply when do_execute_sql is reached directly.
    if not handle.settings.allow_write_access and not _is_read_only(statement):
        raise ValueError(
            "sql: write statements are disabled; "
            "set CLICKHOUSE_ALLOW_WRITE_ACCESS=true to enable them"
        )
    if not handle.settings.allow_write_access and _SETTINGS_CLAUSE.search(
        _strip_comments(_mask_literals(statement))
    ):
        raise ValueError(
            "sql: query-level SETTINGS are disabled while read-only; "
            "remove the SETTINGS clause or use a restricted profile"
        )

    limit = handle.settings.max_rows if max_rows is None else max_rows
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise ValueError(f"max_rows: must be >= 1 (got {limit!r})")
    if limit > handle.settings.max_rows:
        raise ValueError(
            f"max_rows: cannot exceed CLICKHOUSE_MAX_ROWS ({handle.settings.max_rows})"
        )

    # clickhouse-connect sends `settings` as HTTP query parameters, including
    # the reserved `database` and `query_id` keys. Its `transport_settings` are
    # HTTP *headers* in v1.13, so database routing must go through `settings`
    # to affect unqualified table names.
    settings: dict[str, Any] = {
        "database": database,
        "max_execution_time": handle.settings.timeout,
        "max_result_rows": limit + 1,
        # `break` is block-granular; a small block size makes the row cap
        # effective instead of returning the default 65,536-row block. Cap the
        # block size so a very large CLICKHOUSE_MAX_ROWS cannot create huge
        # blocks; the outer LIMIT in `_cap_query` is the hard transfer bound.
        "max_block_size": min(limit + 1, _MAX_BLOCK_SIZE),
        "result_overflow_mode": "break",
    }
    if not handle.settings.allow_write_access:
        # Tighten the query, never loosen it: when writes are enabled we omit
        # both settings so a restricted ClickHouse user/profile stays in force.
        settings["readonly"] = 1
        settings["allow_ddl"] = 0
    if query_id:
        settings["query_id"] = query_id

    if _returns_rows(statement):
        query_statement = _cap_query(statement, limit)
        result = handle.driver.query(
            query_statement,
            parameters=parameters,
            settings=settings,
        )
        columns: list[str] = list(result.column_names or ())
        rows = [[_json_safe(cell) for cell in row] for row in (result.result_rows or [])]
        summary = dict(result.summary or {})
        summary_text = "OK"
    else:
        value = handle.driver.command(
            statement,
            parameters=parameters,
            settings=settings,
        )
        columns = []
        rows = []
        summary = {}
        summary_text = _command_summary(value)

    truncated = len(rows) > limit
    if truncated:
        rows = rows[:limit]

    statistics = {key: _coerce_stat(summary[key]) for key in _STATISTIC_KEYS if key in summary}
    return {
        "database": database,
        "query_id": query_id or str(summary.get("query_id") or ""),
        "columns": columns,
        "data": rows,
        "row_count": len(rows),
        "truncated": truncated,
        "summary": summary_text,
        "statistics": statistics,
    }
