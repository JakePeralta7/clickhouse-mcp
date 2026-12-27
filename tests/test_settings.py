from __future__ import annotations

import re
from pathlib import Path

import pytest

from clickhouse_mcp.settings import load_settings

BASE = {"CLICKHOUSE_HOST": "ch.internal", "CLICKHOUSE_USER": "mcp"}
README = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")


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
    assert settings.allow_write_access is False


@pytest.mark.parametrize(
    ("env_var", "raw", "expected"),
    [
        ("CLICKHOUSE_SECURE", "1", True),
        ("CLICKHOUSE_SECURE", "true", True),
        ("CLICKHOUSE_SECURE", "TRUE", True),
        ("CLICKHOUSE_SECURE", "yes", True),
        ("CLICKHOUSE_SECURE", "on", True),
        ("CLICKHOUSE_VERIFY", "0", False),
        ("CLICKHOUSE_VERIFY", "false", False),
        ("CLICKHOUSE_VERIFY", "FALSE", False),
        ("CLICKHOUSE_VERIFY", "no", False),
        ("CLICKHOUSE_VERIFY", "off", False),
    ],
)
def test_boolean_values(env_var: str, raw: str, expected: bool) -> None:
    settings = load_settings({**BASE, env_var: raw})
    field = env_var.removeprefix("CLICKHOUSE_").lower()
    assert getattr(settings, field) is expected


def test_invalid_boolean() -> None:
    with pytest.raises(RuntimeError, match="Invalid boolean for CLICKHOUSE_SECURE"):
        load_settings({**BASE, "CLICKHOUSE_SECURE": "maybe"})


def test_write_access_is_opt_in() -> None:
    for raw in ("true", "1", "TRUE", "yes", "on"):
        settings = load_settings({**BASE, "CLICKHOUSE_ALLOW_WRITE_ACCESS": raw})
        assert settings.allow_write_access is True
    for raw in ("false", "0", "no", "off", ""):
        settings = load_settings({**BASE, "CLICKHOUSE_ALLOW_WRITE_ACCESS": raw})
        assert settings.allow_write_access is False
    with pytest.raises(RuntimeError, match="Invalid boolean for CLICKHOUSE_ALLOW_WRITE_ACCESS"):
        load_settings({**BASE, "CLICKHOUSE_ALLOW_WRITE_ACCESS": "maybe"})


def test_port_bounds() -> None:
    assert load_settings({**BASE, "CLICKHOUSE_PORT": "8443"}).port == 8443
    for raw in ("0", "65536", "abc"):
        with pytest.raises(RuntimeError, match="CLICKHOUSE_PORT"):
            load_settings({**BASE, "CLICKHOUSE_PORT": raw})


def test_timeout_validation() -> None:
    assert load_settings({**BASE, "CLICKHOUSE_TIMEOUT": "1.5"}).timeout == 1.5
    for raw in ("0", "-1", "abc", "inf", "-inf", "nan", "Infinity"):
        with pytest.raises(RuntimeError, match="CLICKHOUSE_TIMEOUT"):
            load_settings({**BASE, "CLICKHOUSE_TIMEOUT": raw})


def test_max_rows_validation() -> None:
    assert load_settings({**BASE, "CLICKHOUSE_MAX_ROWS": "25"}).max_rows == 25
    for raw in ("0", "-5", "abc"):
        with pytest.raises(RuntimeError, match="CLICKHOUSE_MAX_ROWS"):
            load_settings({**BASE, "CLICKHOUSE_MAX_ROWS": raw})


def test_documented_boolean_values_match_the_parser() -> None:
    documented_line = re.search(r"Booleans accept\s+`([^`]+)`", README)
    assert documented_line
    documented = set(documented_line.group(1).split("/"))

    accepted: set[str] = set()
    for raw in ("true", "false", "1", "0", "yes", "no", "on", "off", "maybe"):
        try:
            load_settings({**BASE, "CLICKHOUSE_SECURE": raw})
        except RuntimeError:
            continue
        accepted.add(raw)

    assert accepted == documented


def test_password_is_not_in_the_repr() -> None:
    settings = load_settings({**BASE, "CLICKHOUSE_PASSWORD": "supersecret"})
    assert "supersecret" not in repr(settings)
    assert "password" not in repr(settings)
