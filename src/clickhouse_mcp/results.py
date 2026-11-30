"""Typed result envelopes returned by the tool helpers.

Returning TypedDicts instead of ``dict[str, Any]`` lets the MCP SDK publish a
real ``outputSchema`` and validate ``structuredContent``.
"""

from __future__ import annotations

from typing import Any, TypedDict


class DatabaseItem(TypedDict):
    name: str


class ListDatabasesResult(TypedDict):
    items: list[DatabaseItem]
    returned_count: int
    has_more: bool
    next_offset: int | None
    query_id: str


class TableItem(TypedDict):
    name: str
    engine: str
    comment: str | None


class ListTablesResult(TypedDict):
    items: list[TableItem]
    returned_count: int
    has_more: bool
    next_offset: int | None
    query_id: str


class DescribeTableItem(TypedDict):
    name: str
    type: str
    default_type: str
    default_expression: str
    comment: str
    codec_expression: str
    ttl_expression: str


class DescribeTableResult(TypedDict):
    items: list[DescribeTableItem]
    returned_count: int
    truncated: bool
    query_id: str


class ExecuteSqlResult(TypedDict):
    database: str
    query_id: str
    columns: list[str]
    data: list[list[Any]]
    row_count: int
    truncated: bool
    summary: str
    statistics: dict[str, int | float | str]
