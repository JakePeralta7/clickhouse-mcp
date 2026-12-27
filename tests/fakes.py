"""Test adapters for the ClickHouse driver seam (no network, no real driver)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from clickhouse_mcp.client import ClientHandle
from clickhouse_mcp.settings import Settings


@dataclass
class FakeResult:
    column_names: tuple[str, ...] = ()
    result_rows: list[list[Any]] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)


@dataclass
class FakeDriver:
    rows: list[list[Any]] = field(default_factory=list)
    columns: tuple[str, ...] = ()
    summary: dict[str, Any] = field(default_factory=dict)
    command_value: Any = "OK"
    error: Exception | None = None
    query_calls: list[dict[str, Any]] = field(default_factory=list)
    command_calls: list[dict[str, Any]] = field(default_factory=list)

    def query(
        self,
        statement: str,
        *,
        parameters: dict[str, Any] | None = None,
        settings: dict[str, Any] | None = None,
        transport_settings: dict[str, str] | None = None,
        **kwargs: Any,
    ) -> FakeResult:
        if self.error is not None:
            raise self.error
        self.query_calls.append(
            {
                "statement": statement,
                "parameters": parameters,
                "settings": settings,
                "transport_settings": transport_settings,
            }
        )
        return FakeResult(
            column_names=self.columns,
            result_rows=[list(row) for row in self.rows],
            summary=dict(self.summary),
        )

    def command(
        self,
        statement: str,
        *,
        parameters: dict[str, Any] | None = None,
        settings: dict[str, Any] | None = None,
        transport_settings: dict[str, str] | None = None,
        **kwargs: Any,
    ) -> Any:
        if self.error is not None:
            raise self.error
        self.command_calls.append(
            {
                "statement": statement,
                "parameters": parameters,
                "settings": settings,
                "transport_settings": transport_settings,
            }
        )
        return self.command_value


def make_handle(
    driver: FakeDriver | None = None,
    **overrides: Any,
) -> ClientHandle:
    """Build a handle with test settings; pass e.g. ``max_rows=2``."""
    values: dict[str, Any] = {
        "host": "localhost",
        "user": "tester",
        "password": "secret-value",
        "port": None,
        "secure": False,
        "verify": True,
        "timeout": 30.0,
        "max_rows": 1000,
        "allow_write_access": False,
    }
    values.update(overrides)
    return ClientHandle(driver=driver or FakeDriver(), settings=Settings(**values))
