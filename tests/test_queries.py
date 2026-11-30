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
    result = do_execute_sql(
        make_handle(driver, allow_write_access=True),
        "analytics",
        "CREATE DATABASE scratch",
    )

    assert result["row_count"] == 0
    assert result["summary"] == "OK"
    assert len(driver.command_calls) == 1


def test_read_queries_send_readonly_settings() -> None:
    driver = FakeDriver()
    do_execute_sql(make_handle(driver), "analytics", "SELECT 1")

    settings = driver.query_calls[0]["settings"]
    assert settings["readonly"] == 1
    assert settings["allow_ddl"] == 0


def test_query_level_settings_are_rejected_in_read_only_mode() -> None:
    driver = FakeDriver()
    with pytest.raises(ClickhouseMcpError) as caught:
        do_execute_sql(
            make_handle(driver), "analytics", "SELECT 1 SETTINGS max_threads=4"
        )

    assert caught.value.code == "INVALID_INPUT"
    assert "SETTINGS" in str(caught.value)
    assert not driver.query_calls


def test_query_level_settings_are_allowed_when_writes_are_enabled() -> None:
    driver = FakeDriver()
    do_execute_sql(
        make_handle(driver, allow_write_access=True),
        "analytics",
        "SELECT 1 SETTINGS max_threads=4",
    )

    assert len(driver.query_calls) == 1
    assert "readonly" not in driver.query_calls[0]["settings"]


def test_writes_enabled_leaves_clickhouse_settings_alone() -> None:
    driver = FakeDriver(command_value="OK")
    do_execute_sql(
        make_handle(driver, allow_write_access=True),
        "analytics",
        "CREATE DATABASE scratch",
    )

    settings = driver.command_calls[0]["settings"]
    assert "readonly" not in settings
    assert "allow_ddl" not in settings


def test_writes_are_rejected_by_default() -> None:
    driver = FakeDriver()
    with pytest.raises(ClickhouseMcpError) as caught:
        do_execute_sql(
            make_handle(driver), "analytics", "CREATE TABLE t (x UInt8) ENGINE = Memory"
        )

    assert caught.value.code == "INVALID_INPUT"
    assert "CLICKHOUSE_ALLOW_WRITE_ACCESS" in str(caught.value)
    assert not driver.command_calls


def test_into_outfile_is_rejected_by_default() -> None:
    driver = FakeDriver()
    with pytest.raises(ClickhouseMcpError) as caught:
        do_execute_sql(
            make_handle(driver),
            "analytics",
            "SELECT * FROM events INTO OUTFILE '/tmp/events.csv'",
        )

    assert caught.value.code == "INVALID_INPUT"
    assert not driver.query_calls


def test_into_outfile_inside_a_dollar_string_is_not_a_write() -> None:
    driver = FakeDriver()
    do_execute_sql(
        make_handle(driver),
        "analytics",
        "SELECT $$INTO OUTFILE$$ AS note",
    )

    assert len(driver.query_calls) == 1


@pytest.mark.parametrize(
    "statement",
    [
        "SELECT '-- DROP TABLE users' AS note",
        "SELECT 'INTO OUTFILE' AS note /* INSERT INTO events VALUES (1) */",
        "DESCRIBE TABLE events",
        "EXPLAIN SELECT count() FROM events",
        "SHOW TABLES",
    ],
)
def test_read_statements_are_not_false_positives(statement: str) -> None:
    driver = FakeDriver()
    do_execute_sql(make_handle(driver), "analytics", statement)
    assert len(driver.query_calls) == 1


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
