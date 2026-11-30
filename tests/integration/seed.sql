CREATE DATABASE IF NOT EXISTS analytics;
CREATE DATABASE IF NOT EXISTS reporting;
CREATE DATABASE IF NOT EXISTS scratch;

CREATE USER IF NOT EXISTS mcp_reader
IDENTIFIED WITH sha256_password BY 'mcp_reader';

CREATE TABLE IF NOT EXISTS analytics.events
(
    ts DateTime,
    event String,
    value Float64
)
ENGINE = MergeTree
ORDER BY ts;

INSERT INTO analytics.events VALUES
    ('2026-01-01 00:00:00', 'click', 1.5),
    ('2026-01-01 00:01:00', 'view', 2.5),
    ('2026-01-02 00:00:00', 'click', nan),
    ('2026-01-02 00:01:00', 'purchase', inf);

CREATE TABLE IF NOT EXISTS analytics.users
(
    id UInt64,
    name String
)
ENGINE = MergeTree
ORDER BY id;

INSERT INTO analytics.users VALUES (1, 'Ada'), (2, 'Grace');

CREATE TABLE IF NOT EXISTS analytics.codec_table
(
    ts DateTime CODEC(Delta, ZSTD),
    x UInt8
)
ENGINE = MergeTree
ORDER BY ts;

CREATE TABLE IF NOT EXISTS analytics.big
(
    n UInt64
)
ENGINE = MergeTree
ORDER BY n;

INSERT INTO analytics.big SELECT number FROM numbers(100000);

CREATE TABLE IF NOT EXISTS reporting.daily
(
    day Date,
    total UInt64
)
ENGINE = MergeTree
ORDER BY day;

INSERT INTO reporting.daily VALUES ('2026-01-01', 10), ('2026-01-02', 20);

GRANT SELECT, SHOW ON analytics.* TO mcp_reader;
GRANT SELECT, SHOW ON reporting.* TO mcp_reader;
GRANT SELECT, SHOW ON scratch.* TO mcp_reader;
GRANT CREATE TABLE, INSERT, ALTER, DROP TABLE ON scratch.* TO mcp_reader;
GRANT SELECT ON system.databases TO mcp_reader;
GRANT SELECT ON system.tables TO mcp_reader;
