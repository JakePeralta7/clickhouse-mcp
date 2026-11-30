from __future__ import annotations

import pytest

from clickhouse_mcp.helpers.tables import do_describe_table, do_list_tables
from clickhouse_mcp.runtime import ClickhouseMcpError
from tests.fakes import FakeDriver, make_handle


def test_lists_tables_with_bound_database_parameter() -> None:
    driver = FakeDriver(
        rows=[["events", "MergeTree", "click stream"]],
        columns=("name", "engine", "comment"),
    )
    result = do_list_tables(make_handle(driver), database="analytics")

    assert result["items"] == [
        {"name": "events", "engine": "MergeTree", "comment": "click stream"}
    ]
    assert result["returned_count"] == 1
    assert result["has_more"] is False
    assert result["next_offset"] is None
    assert result["query_id"]
    call = driver.query_calls[0]
    assert "system.tables" in call["statement"]
    assert call["parameters"] == {"database": "analytics"}
    assert call["settings"]["database"] == "analytics"


def test_list_tables_reports_truncation() -> None:
    driver = FakeDriver(
        rows=[[f"table_{i}", "MergeTree", ""] for i in range(5)],
        columns=("name", "engine", "comment"),
    )

    result = do_list_tables(make_handle(driver, max_rows=3), database="analytics")

    assert len(result["items"]) == 3
    assert result["returned_count"] == 3
    assert result["has_more"] is True
    assert result["next_offset"] == 3
    assert result["query_id"]


def test_describes_table_with_validated_identifier() -> None:
    driver = FakeDriver(
        rows=[["id", "UInt64", "", "", "primary key"]],
        columns=("name", "type", "default_type", "default_expression", "comment"),
    )
    result = do_describe_table(make_handle(driver), "analytics", "events")

    assert result["items"][0]["name"] == "id"
    assert result["items"][0]["type"] == "UInt64"
    assert result["items"][0]["comment"] == "primary key"
    assert result["items"][0]["codec_expression"] == ""
    assert result["returned_count"] == 1
    assert result["truncated"] is False
    assert result["query_id"]
    assert driver.query_calls[0]["statement"] == "DESCRIBE TABLE `events`"
    assert driver.query_calls[0]["settings"]["database"] == "analytics"


def test_describe_table_includes_codec_and_ttl_by_column_name() -> None:
    driver = FakeDriver(
        rows=[["ts", "DateTime", "", "", "", "Delta(4), ZSTD(1)", "ts + 1"]],
        columns=(
            "name",
            "type",
            "default_type",
            "default_expression",
            "comment",
            "codec_expression",
            "ttl_expression",
        ),
    )
    result = do_describe_table(make_handle(driver), "analytics", "events")

    assert result["items"] == [
        {
            "name": "ts",
            "type": "DateTime",
            "default_type": "",
            "default_expression": "",
            "comment": "",
            "codec_expression": "Delta(4), ZSTD(1)",
            "ttl_expression": "ts + 1",
        }
    ]


@pytest.mark.parametrize("table", ["events; DROP TABLE x", "a.b", "a`b", "1x"])
def test_describe_table_rejects_unsafe_names(table: str) -> None:
    driver = FakeDriver()
    with pytest.raises(ClickhouseMcpError) as caught:
        do_describe_table(make_handle(driver), "analytics", table)
    assert caught.value.code == "INVALID_INPUT"
    assert not driver.query_calls
