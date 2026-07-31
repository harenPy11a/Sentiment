# Global News Sentiment Intelligence System

This repository begins with a bounded, resumable GDELT Global Knowledge Graph
(GKG) ingestion pipeline. It stores the Phase 1 event metadata needed for later
sentiment aggregation. It deliberately does **not** fetch articles, create
embeddings, implement RAG, expose a dashboard, or deploy anything yet.

## Phase 1 scope

The committed scope is [config/scope.yaml](config/scope.yaml):

- 2025-02-01 through 2025-07-31, inclusive;
- four evenly spaced GKG archives per UTC day (00:00, 06:00, 12:00, and 18:00);
- topics: AI regulation, climate policy, immigration, and inflation/cost of living;
- country FIPS 10-4 codes: `US`, `UK`, `GM`, `IN`, and `CH`;
- English sources with at least 100 article words.

The command tracks completed archive timestamps in SQLite. A successful rerun
does not download or duplicate an already-complete file.

## Setup

Requires Python 3.10+.

```bash
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -r requirements.txt
```

## Safe small-sample invocation

Start with one scheduled archive rather than the full bounded window:

```bash
python3 -m ingestion.gdelt_pull --db data/sentiment.db --limit 1
```

Inspect what would be scheduled without network access:

```bash
python3 -m ingestion.gdelt_pull --limit 1 --dry-run
```

Once satisfied, omit `--limit` to process the full configured window. Failed
downloads and malformed ZIP archives exit nonzero and are not marked complete,
so they can be safely retried. Use `--continue-on-error` only when it is useful
to ingest later files while retaining a nonzero exit status for failures.

## GDELT format assumptions

The ingester expects GDELT GKG 2.1 archives named
`YYYYMMDDHHMMSS.gkg.csv.zip`, each containing one tab-delimited `.gkg.csv`
member. It reads the documented zero-based fields for source name (3), document
URL (4), enhanced themes (8), V1 locations (9), tone (15), GCAM (17), all names
(23), and translation metadata (25). English is detected from `TranslationInfo`
using `srclc:eng` (or `srclc:en`); native, non-translation GKG records are also
kept. Article word count is `wc:<count>` in `V2GCAM`; country codes come from
component three of each hash-separated `V1Locations` entry. Since one document
may match several configured topics but the schema stores one topic per row, its
native GKG record ID is suffixed with the matching project topic key.

## Tests

Tests use in-memory ZIP fixtures and mocked HTTP sessions only:

```bash
python3 -m unittest discover -s tests -v
```
