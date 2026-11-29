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

    assert result == {
        "items": [
            {"name": "events", "engine": "MergeTree", "comment": "click stream"}
        ],
        "total_count": 1,
    }
    call = driver.query_calls[0]
    assert "system.tables" in call["statement"]
    assert call["parameters"] == {"database": "analytics"}
    assert call["settings"]["database"] == "analytics"


def test_describes_table_with_validated_identifier() -> None:
    driver = FakeDriver(
        rows=[["id", "UInt64", "", "", "primary key"]],
        columns=("name", "type", "default_type", "default_expression", "comment"),
    )
    result = do_describe_table(make_handle(driver), "analytics", "events")

    assert result["items"][0]["name"] == "id"
    assert result["items"][0]["type"] == "UInt64"
    assert result["items"][0]["comment"] == "primary key"
    assert driver.query_calls[0]["statement"] == "DESCRIBE TABLE `events`"
    assert driver.query_calls[0]["settings"]["database"] == "analytics"


@pytest.mark.parametrize("table", ["events; DROP TABLE x", "a.b", "a`b", "1x"])
def test_describe_table_rejects_unsafe_names(table: str) -> None:
    driver = FakeDriver()
    with pytest.raises(ClickhouseMcpError) as caught:
        do_describe_table(make_handle(driver), "analytics", table)
    assert caught.value.code == "INVALID_INPUT"
    assert not driver.query_calls
