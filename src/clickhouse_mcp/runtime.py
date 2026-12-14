"""Shared runtime state for clickhouse-mcp.

This module is the leaf dependency for tool helpers: it owns the single MCP
server instance, the injected ClickHouse client handle, the per-call correlation
ID, and error mapping. Keeping it separate from ``server.py`` avoids the import
cycle the reference repo has between its entrypoint and helper modules.
"""

from __future__ import annotations

import inspect
import logging
import re
import uuid
from collections.abc import Callable
from contextvars import ContextVar
from functools import wraps
from typing import TYPE_CHECKING, Any

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from clickhouse_mcp._version import __version__

if TYPE_CHECKING:
    from clickhouse_mcp.client import ClientHandle

_NAME = "clickhouse-mcp"

logger = logging.getLogger(__name__)

mcp = MCPServer(
    _NAME,
    title="ClickHouse",
    description=(
        "ClickHouse SQL access over MCP with per-call database selection and read-only defaults."
    ),
    instructions=(
        "ClickHouse MCP. Every database-touching tool requires `database` as a "
        "simple identifier (letters, digits and underscores). Start with "
        "list_databases, then list_tables or describe_table, then execute_sql. "
        "execute_sql runs exactly one SQL statement and is read-only unless "
        "CLICKHOUSE_ALLOW_WRITE_ACCESS=true; query-level SETTINGS are disabled "
        "in read-only mode. Results are capped by CLICKHOUSE_MAX_ROWS; use "
        "limit/offset to page list results."
    ),
    version=__version__,
)
READ_ONLY = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=True,
)
WRITE_CAPABLE = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=True,
    idempotent_hint=False,
    open_world_hint=True,
)

correlation_id: ContextVar[str | None] = ContextVar("correlation_id", default=None)

# Set in ``server.main`` from settings (``CLICKHOUSE_ALLOW_WRITE_ACCESS``).
# Registration-time gating is the primary write gate: ``execute_sql`` is only
# advertised when this is False. The per-call checks in ``client.execute``
# remain as defense in depth.
READ_ONLY_MODE = True

_client: ClientHandle | None = None

_SENSITIVE_KEY = re.compile(r"(token|secret|password|passwd|pwd|credential)", re.IGNORECASE)
_SENSITIVE_VALUE = re.compile(
    r"(?i)\b(password|passwd|pwd|token|secret|credential)\s*[:=]\s*([^\s,;]+)"
)
_URL_USERINFO = re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://[^/\s:@]+):([^@\s/]+)@")
_BEARER = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+")
_QUOTED = re.compile(r"'([^'\\]|\\.)*'|\"([^\"\\]|\\.)*\"|`([^`\\]|\\.)*`")
_DOLLAR_QUOTED = re.compile(r"(\$(?:[A-Za-z_][A-Za-z0-9_]*)?\$).*?\1", re.DOTALL)
_IDENTIFIERISH = re.compile(r"[A-Za-z_][A-Za-z0-9_.]*")
_DIAGNOSTIC_CONTEXT = re.compile(
    r"(?i)\b(table|column|setting|identifier|unknown|expression|database|"
    r"function|type|position|syntax|cluster|partition|codec|ttl)\b"
)


class ClickhouseMcpError(ToolError):
    """An anticipated tool failure with a machine-readable code."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}")


def set_client(client: ClientHandle | None) -> None:
    """Inject the client handle. Production wiring does this in ``main()``."""
    global _client
    _client = client


def set_read_only(value: bool) -> None:
    """Record whether the process is running read-only."""
    global READ_ONLY_MODE
    READ_ONLY_MODE = value


def is_read_only() -> bool:
    """Return whether the process is running read-only."""
    return READ_ONLY_MODE


def get_client() -> ClientHandle:
    """Return the injected client handle, failing closed if none was wired."""
    if _client is None:
        raise ClickhouseMcpError("CONFIG_ERROR", "ClickHouse client is not configured")
    return _client


def new_correlation_id() -> str:
    """Generate a short ID used in logs and as the ClickHouse query_id."""
    return uuid.uuid4().hex[:12]


def get_correlation_id() -> str | None:
    """Return the correlation ID for the current tool call, if any."""
    return correlation_id.get()


def current_query_id() -> str:
    """Return the current correlation ID for use as the ClickHouse query_id."""
    return get_correlation_id() or ""


def _safe_args(
    fn: Callable[..., Any], args: tuple[Any, ...], kwargs: dict[str, Any]
) -> dict[str, Any]:
    """Build a log-safe argument summary; SQL text is never logged."""
    bound: dict[Any, Any]
    try:
        bound = inspect.signature(fn).bind_partial(*args, **kwargs).arguments
    except TypeError:
        bound = dict(enumerate(args)) | kwargs

    safe: dict[str, Any] = {}
    for key, value in bound.items():
        if key == "client":
            continue
        if key in {"sql", "parameters"} or _SENSITIVE_KEY.search(str(key)):
            safe[str(key)] = "[REDACTED]"
        else:
            safe[str(key)] = str(value)[:200]
    return safe


def _redact_quoted(match: re.Match[str]) -> str:
    """Redact literals but keep short identifiers that aid diagnostics."""
    token = match.group(0)
    inner = token[1:-1]
    if _SENSITIVE_KEY.search(inner):
        return "[REDACTED]"
    if token.startswith("`"):
        return token
    if (
        len(inner) <= 64
        and _IDENTIFIERISH.fullmatch(inner)
        and _DIAGNOSTIC_CONTEXT.search(match.string)
    ):
        return token
    return "[REDACTED]"


def _safe_message(exc: BaseException) -> str:
    """Redact credentials and long literals from a driver message."""
    text = str(exc).strip() or exc.__class__.__name__
    text = _URL_USERINFO.sub(r"\1:[REDACTED]@", text)
    text = _BEARER.sub("Bearer [REDACTED]", text)
    text = _SENSITIVE_VALUE.sub(r"\1=[REDACTED]", text)
    text = _DOLLAR_QUOTED.sub("[REDACTED]", text)
    text = _QUOTED.sub(_redact_quoted, text)
    return text[:300]


def clickhouse_errors(fn: Callable[..., Any]) -> Callable[..., Any]:
    """Map helper failures to ``ToolError`` so the model sees a useful message."""

    @wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        cid = new_correlation_id()
        token = correlation_id.set(cid)
        logger.debug(
            "tool_call_start",
            extra={
                "correlation_id": cid,
                "tool": fn.__name__,
                "safe_args": _safe_args(fn, args, kwargs),
            },
        )
        try:
            result = fn(*args, **kwargs)
        except ClickhouseMcpError, ToolError:
            logger.error("tool_call_error", extra={"correlation_id": cid, "tool": fn.__name__})
            raise
        except ValueError as exc:
            message = str(exc).strip() or exc.__class__.__name__
            logger.error(
                "tool_call_error",
                extra={"correlation_id": cid, "tool": fn.__name__, "error": message},
            )
            raise ClickhouseMcpError("INVALID_INPUT", message) from exc
        except Exception as exc:  # driver/network failures
            message = _safe_message(exc)
            logger.error(
                "tool_call_error",
                extra={
                    "correlation_id": cid,
                    "tool": fn.__name__,
                    "error": f"{exc.__class__.__name__}: {message}",
                },
            )
            raise ClickhouseMcpError(
                "QUERY_FAILED", f"{exc.__class__.__name__}: {message}"
            ) from exc
        else:
            logger.debug(
                "tool_call_end",
                extra={"correlation_id": cid, "tool": fn.__name__, "success": True},
            )
            return result
        finally:
            correlation_id.reset(token)

    return wrapper
