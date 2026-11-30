"""Live ClickHouse checks. Skipped unless CLICKHOUSE_INTEGRATION=1.

Run with ``docker compose up -d`` and then::

    $env:CLICKHOUSE_INTEGRATION = "1"
    uv run pytest -q -m integration
"""

from __future__ import annotations

import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from clickhouse_mcp.client import ClientHandle, create_client, execute
from clickhouse_mcp.helpers.databases import do_list_databases
from clickhouse_mcp.helpers.queries import do_execute_sql
from clickhouse_mcp.helpers.tables import do_describe_table, do_list_tables
from clickhouse_mcp.runtime import ClickhouseMcpError
from clickhouse_mcp.server import load_settings

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not os.getenv("CLICKHOUSE_INTEGRATION"),
        reason="set CLICKHOUSE_INTEGRATION=1 and start compose.yaml",
    ),
]


def _env(**overrides: str) -> dict[str, str]:
    env = {
        "CLICKHOUSE_HOST": os.getenv("CLICKHOUSE_HOST", "localhost"),
        "CLICKHOUSE_PORT": os.getenv("CLICKHOUSE_PORT", "18123"),
        "CLICKHOUSE_USER": os.getenv("CLICKHOUSE_USER", "mcp_reader"),
        "CLICKHOUSE_PASSWORD": os.getenv("CLICKHOUSE_PASSWORD", "mcp_reader"),
        "CLICKHOUSE_SECURE": "false",
        "CLICKHOUSE_VERIFY": "true",
        "CLICKHOUSE_TIMEOUT": "10",
        "CLICKHOUSE_MAX_ROWS": "1000",
    }
    env.update(overrides)
    return env


@pytest.fixture(scope="module")
def client():
    handle = create_client(load_settings(_env()))
    try:
        yield handle
    finally:
        handle.driver.close()


def test_database_routing_and_query(client) -> None:
    result = do_execute_sql(client, "analytics", "SELECT count() FROM events")

    assert result["data"] == [[4]]
    assert result["query_id"]


def test_list_databases_includes_seed_databases(client) -> None:
    result = do_list_databases(client, limit=50)

    names = {item["name"] for item in result["items"]}
    assert {"analytics", "reporting"} <= names
    assert result["has_more"] is False


def test_list_tables_paginates(client) -> None:
    first = do_list_tables(client, "analytics", limit=2, offset=0)
    second = do_list_tables(
        client, "analytics", limit=2, offset=first["next_offset"]
    )

    assert first["returned_count"] == 2
    assert first["has_more"] is True
    assert first["next_offset"] == 2
    assert second["returned_count"] == 2
    assert second["has_more"] is False
    assert second["next_offset"] is None
    names = {item["name"] for item in first["items"]}
    names.update(item["name"] for item in second["items"])
    assert {"events", "users", "codec_table", "big"} <= names


def test_describe_table_includes_codec(client) -> None:
    result = do_describe_table(client, "analytics", "codec_table")

    ts = next(item for item in result["items"] if item["name"] == "ts")
    assert "ZSTD" in ts["codec_expression"]
    assert result["query_id"]
    assert result["truncated"] is False


def test_read_only_rejects_writes(client) -> None:
    with pytest.raises(ClickhouseMcpError) as caught:
        do_execute_sql(
            client, "scratch", "CREATE TABLE scratch.blocked (x UInt8) ENGINE = Memory"
        )

    assert caught.value.code == "INVALID_INPUT"


def test_read_only_rejects_settings(client) -> None:
    with pytest.raises(ClickhouseMcpError) as caught:
        do_execute_sql(client, "analytics", "SELECT 1 SETTINGS max_threads=4")

    assert caught.value.code == "INVALID_INPUT"
    assert "SETTINGS" in str(caught.value)


def test_read_only_rejects_into_outfile(client) -> None:
    with pytest.raises(ClickhouseMcpError) as caught:
        do_execute_sql(
            client,
            "analytics",
            "SELECT * FROM events INTO OUTFILE '/tmp/events.csv'",
        )

    assert caught.value.code == "INVALID_INPUT"


def test_row_cap_and_json_safety(client) -> None:
    result = execute(client, "analytics", "SELECT n FROM big", max_rows=6)

    assert result["row_count"] == 6
    assert result["truncated"] is True
    assert isinstance(result["statistics"]["read_rows"], int)
    json.dumps(result, allow_nan=False)


def test_row_cap_limits_the_fetched_rows(client) -> None:
    class RecordingDriver:
        def __init__(self, driver) -> None:
            self.driver = driver
            self.last_rows: int | None = None

        def query(self, *args, **kwargs):
            result = self.driver.query(*args, **kwargs)
            self.last_rows = len(result.result_rows)
            return result

        def command(self, *args, **kwargs):
            return self.driver.command(*args, **kwargs)

    recording = RecordingDriver(client.driver)
    handle = ClientHandle(driver=recording, settings=client.settings)
    execute(handle, "analytics", "SELECT n FROM big", max_rows=6)

    assert recording.last_rows == 7


def test_non_finite_values_are_null(client) -> None:
    result = do_execute_sql(
        client, "analytics", "SELECT nan AS n, inf AS i, -inf AS ni"
    )

    assert result["data"] == [[None, None, None]]


def test_shared_client_serves_concurrent_queries(client) -> None:
    """The MCP SDK runs sync tools on worker threads, so one client sees overlap."""
    workers = 8
    barrier = threading.Barrier(workers)

    def run(index: int):
        barrier.wait()
        return do_execute_sql(
            client, "analytics", f"SELECT {index} AS n, sleep(0.2) AS paused"
        )["data"]

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(run, index) for index in range(workers)]
        results = [future.result() for future in futures]

    assert sorted(result[0][0] for result in results) == list(range(workers))


def test_write_mode_creates_and_drops_in_scratch() -> None:
    handle = create_client(load_settings(_env(CLICKHOUSE_ALLOW_WRITE_ACCESS="true")))
    try:
        do_execute_sql(
            handle,
            "scratch",
            "CREATE TABLE scratch.integration_t (x UInt8) ENGINE = Memory",
        )
        do_execute_sql(handle, "scratch", "INSERT INTO integration_t VALUES (7)")
        result = do_execute_sql(handle, "scratch", "SELECT x FROM integration_t")
        assert result["data"] == [[7]]
    finally:
        do_execute_sql(handle, "scratch", "DROP TABLE IF EXISTS integration_t")
        handle.driver.close()
