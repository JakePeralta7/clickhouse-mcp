"""Environment-driven settings for clickhouse-mcp.

``database`` is deliberately absent from :class:`Settings`: it is supplied on
every tool call, validated by ``clickhouse_mcp.client``, and never stored as
ambient state.
"""

from __future__ import annotations

import math
import os
from collections.abc import Mapping
from dataclasses import dataclass, field

_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off"}

_DEFAULT_TIMEOUT = 30.0
_DEFAULT_MAX_ROWS = 1000


@dataclass(frozen=True)
class Settings:
    host: str
    user: str
    password: str = field(repr=False)
    port: int | None
    secure: bool
    verify: bool
    timeout: float
    max_rows: int
    allow_write_access: bool


def env_bool(name: str, env: Mapping[str, str], default: bool) -> bool:
    """Parse a boolean environment variable, failing closed on bad input."""
    raw = env.get(name)
    if raw is None or not raw.strip():
        return default
    value = raw.strip().lower()
    if value in _TRUE:
        return True
    if value in _FALSE:
        return False
    raise RuntimeError(f"Invalid boolean for {name}: {raw!r} (use true/false/1/0/yes/no/on/off)")


def _env_int(name: str, raw: str, *, minimum: int, maximum: int | None = None) -> int:
    try:
        value = int(raw)
    except ValueError:
        raise RuntimeError(f"Invalid {name}: {raw!r}") from None
    if value < minimum or (maximum is not None and value > maximum):
        bound = f" between {minimum} and {maximum}" if maximum is not None else f" >= {minimum}"
        raise RuntimeError(f"{name} must be{bound}: {value!r}")
    return value


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    """Load and validate settings from a mapping (defaults to ``os.environ``)."""
    env = os.environ if env is None else env

    host = env.get("CLICKHOUSE_HOST", "").strip()
    user = env.get("CLICKHOUSE_USER", "").strip()
    if not host:
        raise RuntimeError("CLICKHOUSE_HOST is required")
    if not user:
        raise RuntimeError("CLICKHOUSE_USER is required")

    password = env.get("CLICKHOUSE_PASSWORD", "")

    port_raw = env.get("CLICKHOUSE_PORT", "").strip()
    port = _env_int("CLICKHOUSE_PORT", port_raw, minimum=1, maximum=65535) if port_raw else None

    timeout_raw = env.get("CLICKHOUSE_TIMEOUT", "").strip()
    if timeout_raw:
        try:
            timeout = float(timeout_raw)
        except ValueError:
            raise RuntimeError(f"Invalid CLICKHOUSE_TIMEOUT: {timeout_raw!r}") from None
        if not math.isfinite(timeout) or timeout <= 0:
            raise RuntimeError(
                f"CLICKHOUSE_TIMEOUT must be a finite positive number: {timeout_raw!r}"
            )
    else:
        timeout = _DEFAULT_TIMEOUT

    max_rows_raw = env.get("CLICKHOUSE_MAX_ROWS", "").strip()
    max_rows = (
        _env_int("CLICKHOUSE_MAX_ROWS", max_rows_raw, minimum=1)
        if max_rows_raw
        else _DEFAULT_MAX_ROWS
    )

    return Settings(
        host=host,
        user=user,
        password=password,
        port=port,
        secure=env_bool("CLICKHOUSE_SECURE", env, False),
        verify=env_bool("CLICKHOUSE_VERIFY", env, True),
        timeout=timeout,
        max_rows=max_rows,
        allow_write_access=env_bool("CLICKHOUSE_ALLOW_WRITE_ACCESS", env, False),
    )
