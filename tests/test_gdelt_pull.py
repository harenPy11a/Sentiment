from __future__ import annotations

import io
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path

import requests

from ingestion.gdelt_pull import (
    ScheduledFile,
    SourceFileError,
    ingest_file,
    load_scope,
    records_from_archive,
    scheduled_files,
)


REPO_ROOT = Path(__file__).resolve().parents[1]


def gkg_archive(rows: list[list[str]]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        contents = "\n".join("\t".join(row) for row in rows) + "\n"
        archive.writestr("fixture.gkg.csv", contents)
    return buffer.getvalue()


def valid_row() -> list[str]:
    row = [""] * 26
    row[0] = "20250201060000-1"
    row[1] = "20250201060000"
    row[3] = "Fixture News"
    row[4] = "https://example.test/story"
    row[8] = "SCIENCE,0;GENERAL_HEALTH,12"
    row[9] = "1#United States#US#US#38.0#-97.0#US"
    row[15] = "1.5,2.0,0.5,1.0,0.1,0.0"
    row[17] = "wc:150,c1.3:2"
    row[23] = "Artificial Intelligence regulation discussion,0"
    row[25] = "srclc:eng;eng:1"
    return row


class FakeResponse:
    def __init__(self, content: bytes | None = None, error: Exception | None = None) -> None:
        self.content = content or b""
        self.error = error

    def raise_for_status(self) -> None:
        if self.error:
            raise self.error


class FakeSession:
    def __init__(self, response: FakeResponse) -> None:
        self.response = response
        self.urls: list[str] = []

    def get(self, url: str, timeout: float) -> FakeResponse:
        self.urls.append(url)
        return self.response


class GdeltPullTests(unittest.TestCase):
    def setUp(self) -> None:
        self.scope = load_scope(REPO_ROOT / "config" / "scope.yaml")
        self.scheduled = ScheduledFile(
            "20250201060000", "https://fixtures.test/20250201060000.gkg.csv.zip"
        )
        self.tempdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tempdir.name) / "sentiment.db"

    def tearDown(self) -> None:
        self.tempdir.cleanup()

    def test_fixture_file_ingests_then_is_idempotent(self) -> None:
        session = FakeSession(FakeResponse(gkg_archive([valid_row()])))

        first = ingest_file(self.scheduled, self.scope, self.db_path, session)
        second = ingest_file(self.scheduled, self.scope, self.db_path, session)

        self.assertEqual(("ingested", 1, 1), first)
        self.assertEqual(("skipped", 0, 0), second)
        self.assertEqual(1, len(session.urls), "already-complete files are not downloaded again")
        with sqlite3.connect(self.db_path) as conn:
            event = conn.execute("SELECT topic, countries, word_count FROM gkg_events").fetchone()
            progress = conn.execute("SELECT rows_kept, rows_seen FROM ingested_files").fetchone()
        self.assertEqual(("ai_regulation", "US", 150), event)
        self.assertEqual((1, 1), progress)

    def test_configured_schedule_is_evenly_spaced(self) -> None:
        first_day = list(scheduled_files(self.scope))[:4]

        self.assertEqual(
            ["20250201000000", "20250201060000", "20250201120000", "20250201180000"],
            [scheduled.stamp for scheduled in first_day],
        )

    def test_malformed_archive_does_not_mark_progress(self) -> None:
        session = FakeSession(FakeResponse(b"not a zip file"))

        with self.assertRaisesRegex(SourceFileError, "invalid GDELT ZIP"):
            ingest_file(self.scheduled, self.scope, self.db_path, session)

        with sqlite3.connect(self.db_path) as conn:
            self.assertEqual(0, conn.execute("SELECT COUNT(*) FROM gkg_events").fetchone()[0])
            self.assertEqual(0, conn.execute("SELECT COUNT(*) FROM ingested_files").fetchone()[0])

    def test_unavailable_archive_does_not_mark_progress(self) -> None:
        session = FakeSession(FakeResponse(error=requests.HTTPError("404 Client Error")))

        with self.assertRaisesRegex(SourceFileError, "could not download"):
            ingest_file(self.scheduled, self.scope, self.db_path, session)

        with sqlite3.connect(self.db_path) as conn:
            self.assertEqual(0, conn.execute("SELECT COUNT(*) FROM ingested_files").fetchone()[0])

    def test_filters_language_word_count_topic_and_country(self) -> None:
        not_english = valid_row()
        not_english[0] = "20250201060000-T2"
        not_english[25] = "srclc:spa;eng:1"
        too_short = valid_row()
        too_short[17] = "wc:99,c1.3:2"
        no_country = valid_row()
        no_country[9] = "1#France#FR#FR#46#2#FR"
        records, seen = records_from_archive(
            gkg_archive([valid_row(), not_english, too_short, no_country]), self.scheduled, self.scope
        )

        self.assertEqual(4, seen)
        self.assertEqual(1, len(records))
        self.assertEqual("ai_regulation", records[0].topic)
