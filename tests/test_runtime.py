from __future__ import annotations

import asyncio
import logging

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from clickhouse_mcp import helpers, runtime
from clickhouse_mcp.runtime import ClickhouseMcpError
from tests.fakes import FakeDriver, make_handle


def test_error_carries_code_and_is_a_tool_error() -> None:
    error = ClickhouseMcpError("QUERY_FAILED", "cannot connect")
    assert isinstance(error, ToolError)
    assert error.code == "QUERY_FAILED"
    assert error.message == "cannot connect"
    assert str(error) == "QUERY_FAILED: cannot connect"


def test_value_error_is_wrapped() -> None:
    @runtime.clickhouse_errors
    def fails() -> None:
        raise ValueError("bad identifier")

    with pytest.raises(ClickhouseMcpError) as caught:
        fails()
    assert caught.value.code == "INVALID_INPUT"
    assert "bad identifier" in str(caught.value)


def test_driver_error_is_wrapped_and_redacted() -> None:
    @runtime.clickhouse_errors
    def fails() -> None:
        raise RuntimeError("connect failed password=hunter2")

    with pytest.raises(ClickhouseMcpError) as caught:
        fails()
    assert caught.value.code == "QUERY_FAILED"
    assert "hunter2" not in str(caught.value)
    assert "[REDACTED]" in str(caught.value)


def test_anticipated_tool_error_is_preserved() -> None:
    sentinel = ToolError("known failure")

    @runtime.clickhouse_errors
    def fails() -> None:
        raise sentinel

    with pytest.raises(ToolError) as caught:
        fails()
    assert caught.value is sentinel


def test_correlation_id_is_set_during_call_and_reset_after() -> None:
    @runtime.clickhouse_errors
    def current() -> str | None:
        return runtime.get_correlation_id()

    cid = current()
    assert cid is not None
    assert len(cid) == 12
    assert runtime.get_correlation_id() is None


def test_sql_is_redacted_from_logs(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, logger="clickhouse_mcp.runtime")

    @runtime.clickhouse_errors
    def tool(database: str, sql: str) -> str:
        return "ok"

    assert tool(database="analytics", sql="SELECT secret_literal") == "ok"
    safe_args = next(record.safe_args for record in caplog.records if hasattr(record, "safe_args"))
    assert safe_args["sql"] == "[REDACTED]"
    assert "secret_literal" not in str(safe_args)


def test_positional_sql_is_also_redacted(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, logger="clickhouse_mcp.runtime")

    @runtime.clickhouse_errors
    def tool(database: str, sql: str) -> str:
        return "ok"

    assert tool("analytics", "SELECT secret_literal") == "ok"
    safe_args = next(record.safe_args for record in caplog.records if hasattr(record, "safe_args"))
    assert safe_args["sql"] == "[REDACTED]"
    assert "secret_literal" not in str(safe_args)


def test_driver_message_redacts_quoted_literals() -> None:
    @runtime.clickhouse_errors
    def fails() -> None:
        raise RuntimeError("Syntax error near 'top_secret_value'")

    with pytest.raises(ClickhouseMcpError) as caught:
        fails()
    assert "top_secret_value" not in str(caught.value)
    assert "[REDACTED]" in str(caught.value)


def test_driver_message_redacts_dollar_literals() -> None:
    @runtime.clickhouse_errors
    def fails() -> None:
        raise RuntimeError("Syntax error near $$top_secret_value$$")

    with pytest.raises(ClickhouseMcpError) as caught:
        fails()
    assert "top_secret_value" not in str(caught.value)
    assert "[REDACTED]" in str(caught.value)


def test_driver_message_redacts_url_credentials() -> None:
    @runtime.clickhouse_errors
    def fails() -> None:
        raise RuntimeError("connect to http://alice:s3cr3t@ch.internal failed")

    with pytest.raises(ClickhouseMcpError) as caught:
        fails()
    assert "s3cr3t" not in str(caught.value)
    assert "alice:[REDACTED]@" in str(caught.value)


def test_driver_message_redacts_bearer_tokens() -> None:
    @runtime.clickhouse_errors
    def fails() -> None:
        raise RuntimeError("Authorization: Bearer abc.def-123")

    with pytest.raises(ClickhouseMcpError) as caught:
        fails()
    assert "abc.def-123" not in str(caught.value)
    assert "Bearer [REDACTED]" in str(caught.value)


def test_driver_message_keeps_diagnostic_identifiers() -> None:
    @runtime.clickhouse_errors
    def fails(message: str) -> None:
        raise RuntimeError(message)

    for message, expected in [
        ("Unknown table 'analytics.events'", "analytics.events"),
        ("Cannot modify 'max_threads' setting in readonly mode", "max_threads"),
        ("Syntax error: failed at position 1 ('SELEC')", "SELEC"),
    ]:
        with pytest.raises(ClickhouseMcpError) as caught:
            fails(message)
        assert expected in str(caught.value)


def test_get_client_fails_closed_without_wiring() -> None:
    runtime.set_client(None)
    with pytest.raises(ClickhouseMcpError) as caught:
        runtime.get_client()
    assert caught.value.code == "CONFIG_ERROR"


def test_tool_call_log_carries_the_query_id(
    caplog: pytest.LogCaptureFixture,
) -> None:
    helpers.register_writes()
    driver = FakeDriver(rows=[["click", 42]], columns=("event", "count"))
    runtime.set_client(make_handle(driver))
    caplog.set_level(logging.DEBUG, logger="clickhouse_mcp.runtime")
    try:
        asyncio.run(
            runtime.mcp.call_tool(
                "execute_sql",
                {"database": "analytics", "sql": "SELECT event, count FROM events"},
            )
        )
    finally:
        runtime.set_client(None)

    query_id = driver.query_calls[0]["settings"]["query_id"]
    assert query_id
    records = [r for r in caplog.records if r.name == "clickhouse_mcp.runtime"]
    assert records
    assert {getattr(record, "correlation_id", None) for record in records} == {query_id}


@pytest.fixture(autouse=True)
def clear_client() -> object:
    runtime.set_client(None)
    yield
    runtime.set_client(None)
