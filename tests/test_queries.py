from __future__ import annotations

import pytest

from clickhouse_mcp.helpers.queries import do_execute_sql
from clickhouse_mcp.runtime import ClickhouseMcpError
from tests.fakes import FakeDriver, make_handle


def test_executes_one_statement_with_query_id() -> None:
    driver = FakeDriver(rows=[["click", 42]], columns=("event", "count"))
    result = do_execute_sql(
        make_handle(driver), "analytics", "SELECT event, count FROM events", max_rows=5
    )

    assert result["database"] == "analytics"
    assert result["data"] == [["click", 42]]
    assert result["query_id"]
    call = driver.query_calls[0]
    assert call["settings"]["database"] == "analytics"
    assert call["settings"]["query_id"]
    assert call["settings"]["max_result_rows"] == 6


def test_ddl_goes_through_command() -> None:
    driver = FakeDriver(command_value="OK")
    result = do_execute_sql(make_handle(driver), "analytics", "CREATE DATABASE scratch")

    assert result["row_count"] == 0
    assert result["summary"] == "OK"
    assert len(driver.command_calls) == 1


def test_driver_failures_become_query_failed() -> None:
    driver = FakeDriver(error=RuntimeError("connection refused"))
    with pytest.raises(ClickhouseMcpError) as caught:
        do_execute_sql(make_handle(driver), "analytics", "SELECT 1")
    assert caught.value.code == "QUERY_FAILED"
    assert "connection refused" in str(caught.value)


def test_bad_database_is_invalid_input() -> None:
    driver = FakeDriver()
    with pytest.raises(ClickhouseMcpError) as caught:
        do_execute_sql(make_handle(driver), "bad-name", "SELECT 1")
    assert caught.value.code == "INVALID_INPUT"
    assert not driver.query_calls
