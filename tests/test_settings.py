from __future__ import annotations

import dataclasses

import pytest

from clickhouse_mcp.server import load_settings

BASE = {"CLICKHOUSE_HOST": "ch.internal", "CLICKHOUSE_USER": "mcp"}


def test_requires_host() -> None:
    with pytest.raises(RuntimeError, match="CLICKHOUSE_HOST is required"):
        load_settings({})


def test_requires_user() -> None:
    with pytest.raises(RuntimeError, match="CLICKHOUSE_USER is required"):
        load_settings({"CLICKHOUSE_HOST": "ch.internal", "CLICKHOUSE_USER": "  "})


def test_defaults() -> None:
    settings = load_settings(BASE)
    assert settings.host == "ch.internal"
    assert settings.user == "mcp"
    assert settings.password == ""
    assert settings.port is None
    assert settings.secure is False
    assert settings.verify is True
    assert settings.timeout == 30.0
    assert settings.max_rows == 1000


@pytest.mark.parametrize("raw", ["1", "true", "TRUE", "yes", "on"])
def test_boolean_true_values(raw: str) -> None:
    assert load_settings({**BASE, "CLICKHOUSE_SECURE": raw}).secure is True


@pytest.mark.parametrize("raw", ["0", "false", "FALSE", "no", "off"])
def test_boolean_false_values(raw: str) -> None:
    assert load_settings({**BASE, "CLICKHOUSE_VERIFY": raw}).verify is False


def test_invalid_boolean() -> None:
    with pytest.raises(RuntimeError, match="Invalid boolean for CLICKHOUSE_SECURE"):
        load_settings({**BASE, "CLICKHOUSE_SECURE": "maybe"})


def test_port_bounds() -> None:
    assert load_settings({**BASE, "CLICKHOUSE_PORT": "8443"}).port == 8443
    for raw in ("0", "65536", "abc"):
        with pytest.raises(RuntimeError, match="CLICKHOUSE_PORT"):
            load_settings({**BASE, "CLICKHOUSE_PORT": raw})


def test_timeout_validation() -> None:
    assert load_settings({**BASE, "CLICKHOUSE_TIMEOUT": "1.5"}).timeout == 1.5
    for raw in ("0", "-1", "abc"):
        with pytest.raises(RuntimeError, match="CLICKHOUSE_TIMEOUT"):
            load_settings({**BASE, "CLICKHOUSE_TIMEOUT": raw})


def test_max_rows_validation() -> None:
    assert load_settings({**BASE, "CLICKHOUSE_MAX_ROWS": "25"}).max_rows == 25
    for raw in ("0", "-5", "abc"):
        with pytest.raises(RuntimeError, match="CLICKHOUSE_MAX_ROWS"):
            load_settings({**BASE, "CLICKHOUSE_MAX_ROWS": raw})


def test_settings_are_frozen() -> None:
    settings = load_settings(BASE)
    with pytest.raises(dataclasses.FrozenInstanceError):
        settings.host = "other"  # type: ignore[misc]
