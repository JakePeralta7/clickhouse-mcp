"""Shared argument schemas for tool registrations.

The aliases keep descriptions and constraints in one place so the MCP input
schema and the helper signatures cannot drift apart.
"""

from __future__ import annotations

from typing import Annotated

from pydantic import Field

DatabaseName = Annotated[
    str,
    Field(
        description=(
            "Database name: letters, digits and underscores, starting with a "
            "letter or underscore (max 128 characters)."
        ),
        min_length=1,
        max_length=128,
    ),
]

TableName = Annotated[
    str,
    Field(
        description=(
            "Table name: letters, digits and underscores, starting with a "
            "letter or underscore (max 128 characters)."
        ),
        min_length=1,
        max_length=128,
    ),
]

SqlText = Annotated[
    str,
    Field(
        description=(
            "Exactly one SQL statement. Read-only mode allows SELECT, SHOW, "
            "DESCRIBE, DESC, EXPLAIN, WITH and EXISTS. Do not add a FORMAT "
            "clause or a second statement."
        ),
        min_length=1,
    ),
]

MaxRows = Annotated[
    int | None,
    Field(
        description=(
            "Maximum rows to return for this call. Defaults to "
            "CLICKHOUSE_MAX_ROWS and cannot exceed it."
        ),
        ge=1,
    ),
]

Limit = Annotated[
    int,
    Field(
        description=(
            "Maximum items to return (default 50). Values above "
            "CLICKHOUSE_MAX_ROWS are clamped to that cap."
        ),
        ge=1,
    ),
]

Offset = Annotated[
    int,
    Field(
        description="Number of items to skip for pagination.",
        ge=0,
    ),
]
