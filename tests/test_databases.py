from __future__ import annotations

from clickhouse_mcp.helpers.databases import do_list_databases
from tests.fakes import FakeDriver, make_handle


def test_lists_databases_from_system() -> None:
    driver = FakeDriver(rows=[["analytics"], ["default"]], columns=("name",))
    result = do_list_databases(make_handle(driver))

    assert result["items"] == [{"name": "analytics"}, {"name": "default"}]
    assert result["returned_count"] == 2
    assert result["has_more"] is False
    assert result["next_offset"] is None
    assert result["query_id"]
    call = driver.query_calls[0]
    assert "system.databases" in call["statement"]
    assert call["settings"]["database"] == "system"
    assert call["settings"]["query_id"]


def test_list_databases_reports_truncation() -> None:
    driver = FakeDriver(rows=[[f"db_{i}"] for i in range(5)], columns=("name",))

    result = do_list_databases(make_handle(driver, max_rows=2))

    assert len(result["items"]) == 2
    assert result["returned_count"] == 2
    assert result["has_more"] is True
    assert result["next_offset"] == 2
    assert result["query_id"]
