"""Resumable ingestion of the bounded GDELT GKG v2 sample.

GDELT publishes ZIP archives named ``YYYYMMDDHHMMSS.gkg.csv.zip``. This module
uses the GKG 2.1 tab-delimited layout: GKG record ID (0), date (1), source name
(3), document URL (4), V2ENHANCEDTHEMES (8), V1LOCATIONS (9), V1.5TONE (15),
V2GCAM (17), V2.1ALLNAMES (23), and TranslationInfo (25). A document can match
multiple project topics, so its native GKG ID is suffixed with the topic key in
our one-topic-per-row schema. The public archives are treated as immutable once
marked complete.
"""

from __future__ import annotations

import argparse
import csv
import io
import logging
import re
import sys
import zipfile
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import BinaryIO, Iterable, Iterator

import requests
import yaml

from ingestion.schema import GkgRecord, already_ingested, connect, store_file_records

DEFAULT_SOURCE_BASE = "https://data.gdeltproject.org/gdeltv2"
LOGGER = logging.getLogger(__name__)

# GKG 2.1 column positions, zero based. GDELT fields are not quoted CSV; they
# are tab-separated and nested components use semicolons, hashes, and commas.
GKG_RECORD_ID = 0
PUBLICATION_DATE = 1
SOURCE_NAME = 3
DOCUMENT_URL = 4
ENHANCED_THEMES = 8
V1_LOCATIONS = 9
V2_TONE = 15
V2_GCAM = 17
ALL_NAMES = 23
TRANSLATION_INFO = 25
MIN_COLUMNS = TRANSLATION_INFO + 1
ENGLISH_SOURCE_RE = re.compile(r"(?:^|;)\s*srclc\s*:\s*(?:en|eng)(?:;|$)", re.I)
WORD_COUNT_RE = re.compile(r"(?:^|,)\s*wc\s*:\s*(\d+)(?:,|$)", re.I)


class SourceFileError(RuntimeError):
    """A scheduled GDELT archive could not be downloaded or parsed."""


@dataclass(frozen=True, slots=True)
class ScheduledFile:
    stamp: str
    source_url: str


@dataclass(frozen=True, slots=True)
class Scope:
    start: date
    end: date
    files_per_day: int
    topics: dict[str, dict[str, object]]
    countries: frozenset[str]
    min_word_count: int
    english_only: bool


def load_scope(path: Path | str) -> Scope:
    """Load and validate the committed bounded ingestion scope."""
    with Path(path).open(encoding="utf-8") as scope_file:
        raw = yaml.safe_load(scope_file)
    try:
        window = raw["window"]
        filters = raw["filters"]
        scope = Scope(
            start=date.fromisoformat(window["start"]),
            end=date.fromisoformat(window["end"]),
            files_per_day=int(window["files_per_day"]),
            topics=dict(raw["topics"]),
            countries=frozenset(str(country).upper() for country in raw["countries"]),
            min_word_count=int(filters["min_word_count"]),
            english_only=bool(filters["english_only"]),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"invalid scope file {path}: {exc}") from exc
    if scope.start > scope.end or scope.files_per_day < 1 or scope.files_per_day > 96:
        raise ValueError("scope window or files_per_day is invalid")
    if not scope.topics:
        raise ValueError("scope must configure at least one topic")
    return scope


def scheduled_files(scope: Scope, source_base: str = DEFAULT_SOURCE_BASE) -> Iterator[ScheduledFile]:
    """Yield evenly spaced UTC archive timestamps for every day, including endpoints."""
    seconds_per_file = 24 * 60 * 60 / scope.files_per_day
    if not seconds_per_file.is_integer():
        raise ValueError("files_per_day must divide evenly into a UTC day")
    current_day = scope.start
    base = source_base.rstrip("/")
    while current_day <= scope.end:
        midnight = datetime.combine(current_day, time.min)
        for sample in range(scope.files_per_day):
            stamp = (midnight + timedelta(seconds=sample * int(seconds_per_file))).strftime(
                "%Y%m%d%H%M%S"
            )
            yield ScheduledFile(stamp, f"{base}/{stamp}.gkg.csv.zip")
        current_day += timedelta(days=1)


def _archive_member(archive: zipfile.ZipFile) -> BinaryIO:
    members = [member for member in archive.infolist() if not member.is_dir()]
    matching = [member for member in members if member.filename.endswith(".gkg.csv")]
    if len(matching) != 1:
        raise SourceFileError("archive must contain exactly one .gkg.csv data member")
    return archive.open(matching[0])


def download_archive(url: str, session: requests.Session, timeout: float) -> bytes:
    """Download one archive with an explicit HTTP error that preserves the URL."""
    try:
        response = session.get(url, timeout=timeout)
        response.raise_for_status()
        return response.content
    except requests.RequestException as exc:
        raise SourceFileError(f"could not download {url}: {exc}") from exc


def _topic_matches(themes: list[str], all_names: str, scope: Scope) -> list[str]:
    theme_set = {theme.strip().upper() for theme in themes if theme.strip()}
    searchable = (";".join(themes) + " " + all_names).casefold()
    matching: list[str] = []
    for topic_key, topic in scope.topics.items():
        configured_themes = {str(value).upper() for value in topic.get("themes", [])}
        keywords = [str(value).casefold() for value in topic.get("keywords", [])]
        if theme_set.intersection(configured_themes) or any(keyword in searchable for keyword in keywords):
            matching.append(topic_key)
    return matching


def _matching_countries(locations: str, configured: frozenset[str]) -> list[str]:
    mentioned: set[str] = set()
    for location in locations.split(";"):
        fields = location.split("#")
        # GKG V1LOCATIONS: type#full name#country FIPS#ADM1#latitude#longitude#feature id.
        if len(fields) >= 3 and fields[2].strip():
            mentioned.add(fields[2].strip().upper())
    return sorted(mentioned.intersection(configured)) if configured else sorted(mentioned)


def _tone_values(value: str, gcam: str) -> tuple[float, float, float, float, int] | None:
    fields = value.split(",")
    word_count = WORD_COUNT_RE.search(gcam)
    if len(fields) < 4 or word_count is None:
        return None
    try:
        return (
            float(fields[0]),
            float(fields[1]),
            float(fields[2]),
            float(fields[3]),
            int(word_count.group(1)),
        )
    except ValueError:
        return None


def records_from_archive(archive_bytes: bytes, scheduled: ScheduledFile, scope: Scope) -> tuple[list[GkgRecord], int]:
    """Parse and filter an archive entirely before any database write occurs."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(archive_bytes))
    except zipfile.BadZipFile as exc:
        raise SourceFileError(f"invalid GDELT ZIP for {scheduled.stamp}: {exc}") from exc

    records: list[GkgRecord] = []
    rows_seen = 0
    try:
        with archive, _archive_member(archive) as raw_file, io.TextIOWrapper(
            raw_file, encoding="utf-8", errors="replace", newline=""
        ) as text_file:
            reader = csv.reader(text_file, delimiter="\t")
            for row_number, row in enumerate(reader, start=1):
                rows_seen += 1
                if len(row) < MIN_COLUMNS:
                    LOGGER.warning("skipping malformed GKG row %s in %s", row_number, scheduled.stamp)
                    continue
                source_url = row[DOCUMENT_URL].strip()
                if not source_url:
                    continue
                record_id = row[GKG_RECORD_ID].strip()
                if not record_id:
                    LOGGER.warning("skipping row %s in %s without a GKG record ID", row_number, scheduled.stamp)
                    continue
                is_translated = "-T" in record_id.upper()
                if scope.english_only and is_translated and not ENGLISH_SOURCE_RE.search(row[TRANSLATION_INFO]):
                    continue
                tone = _tone_values(row[V2_TONE], row[V2_GCAM])
                if tone is None or tone[4] < scope.min_word_count:
                    continue
                themes = [
                    theme.split(",", 1)[0].strip()
                    for theme in row[ENHANCED_THEMES].split(";")
                    if theme.strip()
                ]
                topics = _topic_matches(themes, row[ALL_NAMES], scope)
                countries = _matching_countries(row[V1_LOCATIONS], scope.countries)
                if not topics or (scope.countries and not countries):
                    continue
                try:
                    record_date = datetime.strptime(row[PUBLICATION_DATE][:8], "%Y%m%d").date().isoformat()
                except ValueError:
                    LOGGER.warning("skipping row %s in %s with invalid date", row_number, scheduled.stamp)
                    continue
                for topic in topics:
                    records.append(
                        GkgRecord(
                            gkg_record_id=f"{record_id}:{topic}",
                            date=record_date,
                            source_name=row[SOURCE_NAME].strip(),
                            source_url=source_url,
                            topic=topic,
                            countries=",".join(countries),
                            tone=tone[0],
                            positive_score=tone[1],
                            negative_score=tone[2],
                            polarity=tone[3],
                            word_count=tone[4],
                            themes=",".join(themes),
                        )
                    )
    except (OSError, UnicodeError, csv.Error, zipfile.BadZipFile) as exc:
        raise SourceFileError(f"could not parse {scheduled.stamp}: {exc}") from exc
    return records, rows_seen


def ingest_file(
    scheduled: ScheduledFile,
    scope: Scope,
    db_path: Path | str,
    session: requests.Session,
    timeout: float = 30.0,
) -> tuple[str, int, int]:
    """Ingest one source file, returning ``(state, written, rows_seen)``.

    No completion marker is written if downloading or parsing raises
    :class:`SourceFileError`.
    """
    conn = connect(db_path)
    try:
        if scheduled.stamp in already_ingested(conn):
            return "skipped", 0, 0
        archive_bytes = download_archive(scheduled.source_url, session, timeout)
        records, rows_seen = records_from_archive(archive_bytes, scheduled, scope)
        rows_written = store_file_records(conn, scheduled.stamp, records, rows_seen)
        return "ingested", rows_written, rows_seen
    finally:
        conn.close()


def _parse_args(argv: Iterable[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Ingest scheduled GDELT GKG v2 archives into SQLite.")
    parser.add_argument("--db", default="data/sentiment.db", help="SQLite database path")
    parser.add_argument("--scope", default="config/scope.yaml", help="bounded scope YAML path")
    parser.add_argument("--source-base", default=DEFAULT_SOURCE_BASE, help="archive directory URL")
    parser.add_argument("--limit", type=int, help="process at most this many scheduled files")
    parser.add_argument("--timeout", type=float, default=30.0, help="per-request timeout in seconds")
    parser.add_argument("--continue-on-error", action="store_true", help="continue after a failed archive")
    parser.add_argument("--dry-run", action="store_true", help="print scheduled files without downloading")
    parser.add_argument("--verbose", action="store_true")
    return parser.parse_args(argv)


def main(argv: Iterable[str] | None = None) -> int:
    args = _parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(levelname)s: %(message)s")
    try:
        scope = load_scope(args.scope)
        schedule = scheduled_files(scope, args.source_base)
        if args.limit is not None:
            if args.limit < 1:
                raise ValueError("--limit must be positive")
            schedule = iter(list(schedule)[: args.limit])
        failures = 0
        with requests.Session() as session:
            for scheduled in schedule:
                if args.dry_run:
                    print(f"scheduled {scheduled.stamp} {scheduled.source_url}")
                    continue
                try:
                    state, written, rows_seen = ingest_file(scheduled, scope, args.db, session, args.timeout)
                    print(f"{state} {scheduled.stamp}: wrote={written} seen={rows_seen}")
                except SourceFileError as exc:
                    failures += 1
                    LOGGER.error("%s", exc)
                    if not args.continue_on_error:
                        break
        return 1 if failures else 0
    except (OSError, ValueError, yaml.YAMLError) as exc:
        LOGGER.error("%s", exc)
        return 2


if __name__ == "__main__":
    sys.exit(main())
