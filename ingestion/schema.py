"""Storage schema for the sentiment pipeline.

SQLite for now: zero setup, and the whole Phase 1/2 dataset is a few GB at most.
The DDL is deliberately plain SQL so moving to Postgres later (handover §5) is a
connection-string change plus swapping AUTOINCREMENT/`?` placeholders, not a rewrite.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, asdict
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = REPO_ROOT / "data" / "sentiment.db"


@dataclass(slots=True)
class GkgRecord:
    """One GDELT GKG row, narrowed to the fields this project actually uses."""

    gkg_record_id: str
    date: str  # ISO date, YYYY-MM-DD (GKG timestamps are truncated to the day)
    source_name: str
    source_url: str
    topic: str  # our topic key from config/scope.yaml, not a GDELT field
    countries: str  # comma-separated FIPS codes
    tone: float  # V1.5TONE field 1: positive minus negative, roughly -100..100
    positive_score: float
    negative_score: float
    polarity: float
    word_count: int
    themes: str  # comma-separated GDELT theme codes, kept for later filtering


SCHEMA = """
CREATE TABLE IF NOT EXISTS gkg_events (
    gkg_record_id   TEXT PRIMARY KEY,
    date            TEXT NOT NULL,
    source_name     TEXT,
    source_url      TEXT NOT NULL,
    topic           TEXT NOT NULL,
    countries       TEXT,
    tone            REAL,
    positive_score  REAL,
    negative_score  REAL,
    polarity        REAL,
    word_count      INTEGER,
    themes          TEXT
);

CREATE INDEX IF NOT EXISTS idx_gkg_date  ON gkg_events (date);
CREATE INDEX IF NOT EXISTS idx_gkg_topic ON gkg_events (topic, date);
CREATE INDEX IF NOT EXISTS idx_gkg_url   ON gkg_events (source_url);

-- Full article text, fetched separately from the source URLs GDELT points at.
-- Split from gkg_events because many GKG rows share one URL, and because text
-- fetching is best-effort: plenty of URLs 404, paywall, or fail extraction.
CREATE TABLE IF NOT EXISTS articles (
    source_url   TEXT PRIMARY KEY,
    title        TEXT,
    text         TEXT,
    fetched_at   TEXT NOT NULL,
    status       TEXT NOT NULL,   -- ok | http_error | extract_failed | too_short
    error        TEXT
);

CREATE INDEX IF NOT EXISTS idx_articles_status ON articles (status);

-- Which 15-minute GDELT files we have already processed, so re-runs resume
-- instead of re-downloading. Keyed by the file's timestamp segment.
CREATE TABLE IF NOT EXISTS ingested_files (
    file_stamp   TEXT PRIMARY KEY,
    ingested_at  TEXT NOT NULL,
    rows_kept    INTEGER NOT NULL,
    rows_seen    INTEGER NOT NULL
);
"""


def connect(db_path: Path | str = DEFAULT_DB) -> sqlite3.Connection:
    """Open the database, creating the file and schema if needed."""
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    # WAL keeps the article fetcher readable while the GDELT puller is writing.
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    return conn


def _insert_records(conn: sqlite3.Connection, records: list[GkgRecord]) -> int:
    """Insert records without committing. Returns rows actually written."""
    if not records:
        return 0
    cols = list(asdict(records[0]).keys())
    sql = (
        f"INSERT OR IGNORE INTO gkg_events ({', '.join(cols)}) "
        f"VALUES ({', '.join('?' for _ in cols)})"
    )
    rows = [tuple(asdict(r)[c] for c in cols) for r in records]
    cur = conn.executemany(sql, rows)
    return cur.rowcount


def insert_records(conn: sqlite3.Connection, records: list[GkgRecord]) -> int:
    """Insert records, skipping ones already stored. Returns rows actually written."""
    rows_written = _insert_records(conn, records)
    conn.commit()
    return rows_written


def mark_file_ingested(
    conn: sqlite3.Connection, file_stamp: str, rows_kept: int, rows_seen: int
) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO ingested_files (file_stamp, ingested_at, rows_kept, rows_seen) "
        "VALUES (?, datetime('now'), ?, ?)",
        (file_stamp, rows_kept, rows_seen),
    )
    conn.commit()


def store_file_records(
    conn: sqlite3.Connection,
    file_stamp: str,
    records: list[GkgRecord],
    rows_seen: int,
) -> int:
    """Atomically store one parsed source file and its completion marker.

    A source file is marked complete only after every retained record is durable.
    This lets a failed download or parse be retried safely, while a retry after an
    interrupted database write remains protected by ``gkg_record_id`` uniqueness.
    """
    with conn:
        rows_written = _insert_records(conn, records)
        conn.execute(
            "INSERT OR REPLACE INTO ingested_files "
            "(file_stamp, ingested_at, rows_kept, rows_seen) "
            "VALUES (?, datetime('now'), ?, ?)",
            (file_stamp, len(records), rows_seen),
        )
    return rows_written


def already_ingested(conn: sqlite3.Connection) -> set[str]:
    return {row[0] for row in conn.execute("SELECT file_stamp FROM ingested_files")}
