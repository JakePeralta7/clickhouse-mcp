from __future__ import annotations

from clickhouse_mcp.helpers.databases import do_list_databases
from tests.fakes import FakeDriver, make_handle


def test_lists_databases_from_system() -> None:
    driver = FakeDriver(rows=[["analytics"], ["default"]], columns=("name",))
    result = do_list_databases(make_handle(driver))

    assert result == {
        "items": [{"name": "analytics"}, {"name": "default"}],
        "total_count": 2,
    }
    call = driver.query_calls[0]
    assert "system.databases" in call["statement"]
    assert call["settings"]["database"] == "system"
    assert call["settings"]["query_id"]
