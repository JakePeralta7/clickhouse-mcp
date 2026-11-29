"""The only place clickhouse-mcp talks to ClickHouse.

The production driver is wrapped in a small handle that carries the validated
settings alongside the driver. Every statement goes through :func:`execute`,
which validates the per-call database identifier, routes the statement through
transport settings, caps time and rows, and returns one result envelope.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import clickhouse_connect

from clickhouse_mcp import __version__

if TYPE_CHECKING:
    from clickhouse_mcp.server import Settings

_NAME = "clickhouse-mcp"

_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_FIRST_WORD = re.compile(r"^\s*([A-Za-z]+)")
_ROW_STATEMENT_KEYWORDS = frozenset(
    {"SELECT", "SHOW", "DESCRIBE", "DESC", "EXPLAIN", "WITH"}
)
_STATISTIC_KEYS = (
    "read_rows",
    "read_bytes",
    "written_rows",
    "written_bytes",
    "elapsed_ns",
)


@dataclass(frozen=True)
class ClientHandle:
    """Injected driver plus the settings that govern every statement."""

    driver: Any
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


def _returns_rows(statement: str) -> bool:
    """Choose the driver method by the statement's first keyword."""
    match = _FIRST_WORD.match(statement)
    keyword = match.group(1).upper() if match else ""
    return keyword in _ROW_STATEMENT_KEYWORDS


def _command_summary(value: Any) -> str:
    if isinstance(value, (str, int)):
        return str(value)[:200]
    return "OK"


def execute(
    handle: ClientHandle,
    database: str,
    sql: str,
    *,
    max_rows: int | None = None,
    query_id: str | None = None,
    parameters: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Execute one statement in ``database`` and return the standard envelope."""
    database = validate_identifier(database, "database")
    statement = validate_sql(sql)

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
        "result_overflow_mode": "break",
    }
    if query_id:
        settings["query_id"] = query_id

    if _returns_rows(statement):
        result = handle.driver.query(
            statement,
            parameters=parameters,
            settings=settings,
        )
        columns = list(result.column_names or ())
        rows = [list(row) for row in (result.result_rows or [])]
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

    statistics = {
        key: summary[key] for key in _STATISTIC_KEYS if key in summary
    }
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
