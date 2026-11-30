from __future__ import annotations

import pytest

from clickhouse_mcp.client import (
    create_client,
    execute,
    validate_identifier,
    validate_page,
    validate_sql,
)
from clickhouse_mcp.server import load_settings
from tests.fakes import FakeDriver, make_handle


@pytest.mark.parametrize(
    "name", ["analytics", "A", "_x9", "db_2026"]
)
def test_valid_identifiers(name: str) -> None:
    assert validate_identifier(name, "database") == name


@pytest.mark.parametrize(
    "name",
    ["", "a-b", "a.b", "a`b", "1db", "with space", "x" * 129, "用户", None],
)
def test_invalid_identifiers(name: object) -> None:
    with pytest.raises(ValueError, match="simple identifier"):
        validate_identifier(name, "database")  # type: ignore[arg-type]


def test_validate_page_clamps_limit_to_the_global_cap() -> None:
    assert validate_page(50, 0, 10) == (10, 0)
    assert validate_page(5, 20, 10) == (5, 20)


@pytest.mark.parametrize(
    ("limit", "offset"),
    [(0, 0), (-1, 0), (5, -1), (True, 0), (5, False)],
)
def test_validate_page_rejects_invalid_values(limit: object, offset: object) -> None:
    with pytest.raises(ValueError):
        validate_page(limit, offset, 100)  # type: ignore[arg-type]


def test_sql_allows_trailing_semicolon_and_string_semicolon() -> None:
    assert validate_sql("SELECT 'a;b';  ") == "SELECT 'a;b'"


def test_sql_allows_dollar_quoted_semicolon() -> None:
    assert validate_sql("SELECT $$a;b$$") == "SELECT $$a;b$$"


def test_dollar_quoted_comments_are_preserved() -> None:
    cleaned = validate_sql("SELECT $tag$--x$tag$")
    assert "--x" in cleaned


def test_sql_blanks_comments_but_not_quoted_text() -> None:
    cleaned = validate_sql("-- note\nSELECT '-- not a comment' /* x */")
    assert "note" not in cleaned
    assert "'-- not a comment'" in cleaned
    assert " x " not in cleaned


@pytest.mark.parametrize(
    "sql",
    ["", "   ", "SELECT 1; SELECT 2", "\x00SELECT 1", "-- only a comment"],
)
def test_invalid_sql(sql: str) -> None:
    with pytest.raises(ValueError):
        validate_sql(sql)


def test_select_uses_query_with_database_routing() -> None:
    driver = FakeDriver(
        rows=[["click", 42]], columns=("event", "count"), summary={"read_rows": 7}
    )
    handle = make_handle(driver, timeout=12.0, max_rows=100)

    result = execute(
        handle,
        "analytics",
        "SELECT event, count FROM events",
        query_id="abc123",
    )

    assert result == {
        "database": "analytics",
        "query_id": "abc123",
        "columns": ["event", "count"],
        "data": [["click", 42]],
        "row_count": 1,
        "truncated": False,
        "summary": "OK",
        "statistics": {"read_rows": 7},
    }
    call = driver.query_calls[0]
    assert call["transport_settings"] is None
    assert call["settings"]["database"] == "analytics"
    assert call["settings"]["query_id"] == "abc123"
    assert call["settings"]["max_execution_time"] == 12.0
    assert call["settings"]["max_result_rows"] == 101
    assert call["settings"]["max_block_size"] == 101
    assert call["settings"]["result_overflow_mode"] == "break"
    assert not driver.command_calls


def test_command_uses_driver_command() -> None:
    driver = FakeDriver(command_value="OK")
    handle = make_handle(driver, allow_write_access=True)
    result = execute(handle, "analytics", "CREATE TABLE t (id UInt8)")

    assert result["columns"] == []
    assert result["data"] == []
    assert result["row_count"] == 0
    assert result["summary"] == "OK"
    assert len(driver.command_calls) == 1
    assert driver.command_calls[0]["transport_settings"] is None
    assert driver.command_calls[0]["settings"]["database"] == "analytics"
    assert not driver.query_calls


def test_query_parameters_are_forwarded() -> None:
    driver = FakeDriver()
    execute(
        make_handle(driver),
        "analytics",
        "SELECT name FROM system.tables WHERE database = {database:String}",
        parameters={"database": "analytics"},
    )
    assert driver.query_calls[0]["parameters"] == {"database": "analytics"}


def test_select_is_wrapped_with_an_outer_limit() -> None:
    driver = FakeDriver()
    execute(make_handle(driver), "analytics", "SELECT 1", max_rows=5)

    assert driver.query_calls[0]["statement"] == "SELECT * FROM (SELECT 1) LIMIT 6"


def test_show_and_describe_are_not_wrapped() -> None:
    driver = FakeDriver()
    execute(make_handle(driver), "analytics", "SHOW TABLES", max_rows=5)
    execute(make_handle(driver), "analytics", "DESCRIBE TABLE t", max_rows=5)

    assert driver.query_calls[0]["statement"] == "SHOW TABLES"
    assert driver.query_calls[1]["statement"] == "DESCRIBE TABLE t"


def test_exists_uses_the_query_path() -> None:
    driver = FakeDriver(rows=[[1]], columns=("result",))
    result = execute(make_handle(driver), "analytics", "EXISTS TABLE t")

    assert result["data"] == [[1]]
    assert len(driver.query_calls) == 1
    assert not driver.command_calls


def test_format_and_settings_queries_are_not_wrapped() -> None:
    driver = FakeDriver()
    execute(
        make_handle(driver),
        "analytics",
        "SELECT 1 FORMAT JSON",
        max_rows=5,
    )
    execute(
        make_handle(driver, allow_write_access=True),
        "analytics",
        "SELECT 1 SETTINGS max_threads=4",
        max_rows=5,
    )

    assert driver.query_calls[0]["statement"] == "SELECT 1 FORMAT JSON"
    assert driver.query_calls[1]["statement"] == "SELECT 1 SETTINGS max_threads=4"


def test_rows_are_truncated_at_hard_cap() -> None:
    driver = FakeDriver(rows=[[i] for i in range(5)], columns=("n",))
    result = execute(make_handle(driver, max_rows=3), "analytics", "SELECT n FROM t")

    assert result["data"] == [[0], [1], [2]]
    assert result["row_count"] == 3
    assert result["truncated"] is True


def test_non_finite_floats_are_nulled() -> None:
    driver = FakeDriver(
        rows=[[float("nan"), float("inf"), float("-inf")]],
        columns=("nan", "inf", "neg_inf"),
    )
    result = execute(make_handle(driver), "analytics", "SELECT 1")

    assert result["data"] == [[None, None, None]]


def test_nested_non_finite_floats_are_nulled() -> None:
    driver = FakeDriver(
        rows=[[[1.0, float("nan")], {"x": float("inf")}]],
        columns=("arr", "map"),
    )
    result = execute(make_handle(driver), "analytics", "SELECT 1")

    assert result["data"] == [[[1.0, None], {"x": None}]]


def test_statistics_are_numeric() -> None:
    driver = FakeDriver(
        rows=[[1]],
        columns=("n",),
        summary={"read_rows": "7", "elapsed_ns": "1234"},
    )
    result = execute(make_handle(driver), "analytics", "SELECT 1")

    assert result["statistics"] == {"read_rows": 7, "elapsed_ns": 1234}


def test_max_rows_cannot_exceed_configured_cap() -> None:
    driver = FakeDriver()
    with pytest.raises(ValueError, match="CLICKHOUSE_MAX_ROWS"):
        execute(make_handle(driver, max_rows=10), "analytics", "SELECT 1", max_rows=11)
    assert not driver.query_calls


def test_driver_error_propagates_from_execute() -> None:
    driver = FakeDriver(error=RuntimeError("boom password=hunter2"))
    with pytest.raises(RuntimeError, match="password=hunter2"):
        execute(make_handle(driver), "analytics", "SELECT 1")


def test_create_client_disables_sessions_for_worker_threads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    fake_driver = object()

    def fake_get_client(**kwargs: object) -> object:
        captured.update(kwargs)
        return fake_driver

    monkeypatch.setattr(
        "clickhouse_mcp.client.clickhouse_connect.get_client", fake_get_client
    )
    settings = load_settings(
        {"CLICKHOUSE_HOST": "ch.internal", "CLICKHOUSE_USER": "mcp"}
    )

    handle = create_client(settings)

    assert handle.driver is fake_driver
    assert handle.settings is settings
    assert captured["autogenerate_session_id"] is False
