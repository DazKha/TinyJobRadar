from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from config import settings


SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS sources (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, url TEXT NOT NULL UNIQUE,
  source_type TEXT NOT NULL CHECK(source_type IN ('company','job_board')),
  enabled INTEGER NOT NULL DEFAULT 1, health TEXT NOT NULL DEFAULT 'unchecked',
  last_check TEXT, last_successful_check TEXT, last_error TEXT,
  acquisition_method TEXT, country_scope TEXT, last_checked_scope TEXT,
  failure_category TEXT, interaction_required INTEGER NOT NULL DEFAULT 0,
  access_restricted INTEGER NOT NULL DEFAULT 0, retry_eligible INTEGER NOT NULL DEFAULT 1,
  coverage_complete INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS preferences (
  id INTEGER PRIMARY KEY CHECK(id=1), data_json TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cv_profile (
  id INTEGER PRIMARY KEY CHECK(id=1), file_path TEXT, extracted_text TEXT NOT NULL DEFAULT '',
  reviewed_text TEXT NOT NULL DEFAULT '', sanitized_text TEXT NOT NULL DEFAULT '',
  consented INTEGER NOT NULL DEFAULT 0, fingerprint TEXT, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY, title TEXT NOT NULL, company TEXT NOT NULL, location TEXT,
  employment_type TEXT, description TEXT NOT NULL, posted_at TEXT, posted_at_raw TEXT,
  posted_at_source TEXT, posted_at_confidence TEXT, posted_at_observed_at TEXT,
  date_evidence_json TEXT NOT NULL DEFAULT '[]', page_metadata_published_date TEXT,
  page_metadata_published_date_raw TEXT, page_metadata_date_relation TEXT,
  normalization_version TEXT NOT NULL DEFAULT 'fact-text-v2', identity_version TEXT NOT NULL DEFAULT 'vacancy-identity-v2',
  job_url TEXT NOT NULL UNIQUE,
  apply_url TEXT, external_namespace TEXT, external_id TEXT, content_fingerprint TEXT NOT NULL,
  first_seen_at TEXT NOT NULL, last_seen_at TEXT NOT NULL, last_verified_at TEXT NOT NULL,
  content_changed_at TEXT, saved INTEGER NOT NULL DEFAULT 0, applied INTEGER NOT NULL DEFAULT 0,
  publication_conflict INTEGER NOT NULL DEFAULT 0
  ,lifecycle_status TEXT NOT NULL DEFAULT 'unknown'
);
CREATE INDEX IF NOT EXISTS idx_jobs_posted_at ON jobs(posted_at DESC);
CREATE INDEX IF NOT EXISTS idx_jobs_fingerprint ON jobs(content_fingerprint);
CREATE INDEX IF NOT EXISTS idx_jobs_external_id ON jobs(external_namespace,external_id);
CREATE TABLE IF NOT EXISTS job_aliases (
  url TEXT PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_alias_job ON job_aliases(job_id);
CREATE TABLE IF NOT EXISTS job_sources (
  job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  source_id TEXT NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
  first_found_at TEXT NOT NULL, last_found_at TEXT NOT NULL,
  PRIMARY KEY(job_id, source_id)
);
CREATE TABLE IF NOT EXISTS job_publication_history (
  id INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  posted_at TEXT, posted_at_raw TEXT, evidence_source TEXT, confidence TEXT NOT NULL,
  observed_at TEXT NOT NULL, event_type TEXT NOT NULL CHECK(event_type IN ('initial','repost','conflict'))
);
CREATE INDEX IF NOT EXISTS idx_publication_history_job ON job_publication_history(job_id,observed_at);
CREATE TABLE IF NOT EXISTS source_listing_cache (
  source_id TEXT PRIMARY KEY REFERENCES sources(id) ON DELETE CASCADE,
  fetched_at TEXT NOT NULL, links_json TEXT NOT NULL DEFAULT '[]', status TEXT NOT NULL,
  error TEXT, etag TEXT, last_modified TEXT
);
CREATE TABLE IF NOT EXISTS candidates (
  canonical_url TEXT PRIMARY KEY, original_url TEXT NOT NULL, title TEXT, snippet TEXT,
  source_ids_json TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'queued',
  attempts INTEGER NOT NULL DEFAULT 0, last_error TEXT, first_seen_at TEXT NOT NULL,
  last_seen_at TEXT NOT NULL, next_attempt_at TEXT, recent_hint INTEGER NOT NULL DEFAULT 0,
  priority_score REAL NOT NULL DEFAULT 0, discovery_metadata_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_candidates_status ON candidates(status,next_attempt_at,first_seen_at);
CREATE TABLE IF NOT EXISTS evaluations (
  fingerprint TEXT PRIMARY KEY, result_json TEXT NOT NULL, model TEXT NOT NULL,
  rubric_version TEXT NOT NULL, prompt_version TEXT NOT NULL,
  input_tokens INTEGER, output_tokens INTEGER, created_at TEXT NOT NULL,
  cv_fingerprint TEXT
);
CREATE TABLE IF NOT EXISTS job_evaluations (
  job_id TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
  fingerprint TEXT NOT NULL REFERENCES evaluations(fingerprint), updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS explanations (
  fingerprint TEXT PRIMARY KEY, evaluation_fingerprint TEXT NOT NULL REFERENCES evaluations(fingerprint),
  result_json TEXT NOT NULL, model TEXT NOT NULL, prompt_version TEXT NOT NULL,
  input_tokens INTEGER, output_tokens INTEGER, created_at TEXT NOT NULL,
  cv_fingerprint TEXT
);
CREATE TABLE IF NOT EXISTS job_explanations (
  job_id TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
  fingerprint TEXT NOT NULL REFERENCES explanations(fingerprint), updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS explanation_retry_state (
  fingerprint TEXT PRIMARY KEY, attempts INTEGER NOT NULL DEFAULT 0,
  next_attempt_at TEXT NOT NULL, last_error TEXT, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS search_plans (
  cache_key TEXT PRIMARY KEY, result_json TEXT NOT NULL, model TEXT NOT NULL,
  prompt_version TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sync_runs (
  id TEXT PRIMARY KEY, status TEXT NOT NULL, started_at TEXT NOT NULL, ended_at TEXT,
  summary_json TEXT NOT NULL DEFAULT '{}', trigger_type TEXT NOT NULL DEFAULT 'manual'
);
"""


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    path: Path = settings.database_path
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=20)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 20000")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)
        source_columns = {row[1] for row in conn.execute("PRAGMA table_info(sources)")}
        source_migrations = {
            "acquisition_method": "TEXT", "country_scope": "TEXT", "last_checked_scope": "TEXT", "failure_category": "TEXT",
            "interaction_required": "INTEGER NOT NULL DEFAULT 0", "access_restricted": "INTEGER NOT NULL DEFAULT 0",
            "retry_eligible": "INTEGER NOT NULL DEFAULT 1", "coverage_complete": "INTEGER NOT NULL DEFAULT 0",
        }
        for column, declaration in source_migrations.items():
            if column not in source_columns:
                conn.execute(f"ALTER TABLE sources ADD COLUMN {column} {declaration}")
        job_columns = {row[1] for row in conn.execute("PRAGMA table_info(jobs)")}
        migrations = {
            "posted_at_observed_at": "TEXT",
            "date_evidence_json": "TEXT NOT NULL DEFAULT '[]'",
            "page_metadata_published_date": "TEXT",
            "page_metadata_published_date_raw": "TEXT",
            "page_metadata_date_relation": "TEXT",
            "normalization_version": "TEXT NOT NULL DEFAULT 'fact-text-v1'",
            "identity_version": "TEXT NOT NULL DEFAULT 'vacancy-identity-v1'",
            "lifecycle_status": "TEXT NOT NULL DEFAULT 'unknown'",
            "dismissed": "INTEGER NOT NULL DEFAULT 0",
        }
        for column, declaration in migrations.items():
            if column not in job_columns:
                conn.execute(f"ALTER TABLE jobs ADD COLUMN {column} {declaration}")
        candidate_columns = {row[1] for row in conn.execute("PRAGMA table_info(candidates)")}
        if "recent_hint" not in candidate_columns:
            conn.execute("ALTER TABLE candidates ADD COLUMN recent_hint INTEGER NOT NULL DEFAULT 0")
        if "priority_score" not in candidate_columns:
            conn.execute("ALTER TABLE candidates ADD COLUMN priority_score REAL NOT NULL DEFAULT 0")
        if "discovery_metadata_json" not in candidate_columns:
            conn.execute("ALTER TABLE candidates ADD COLUMN discovery_metadata_json TEXT NOT NULL DEFAULT '{}'")
        legacy_cache = any(
            "cv_fingerprint" not in {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
            for table in ("evaluations", "explanations")
        )
        if legacy_cache:
            # Old cache entries cannot be tied to a CV, so discard them during this one-time migration.
            conn.execute("DELETE FROM job_explanations")
            conn.execute("DELETE FROM job_evaluations")
            conn.execute("DELETE FROM explanations")
            conn.execute("DELETE FROM evaluations")
            for table in ("evaluations", "explanations"):
                columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
                if "cv_fingerprint" not in columns:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN cv_fingerprint TEXT")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_evaluations_cv_fingerprint ON evaluations(cv_fingerprint)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_explanations_cv_fingerprint ON explanations(cv_fingerprint)")


def row_dict(row: sqlite3.Row | None):
    return dict(row) if row is not None else None


def json_load(value: str | None, fallback=None):
    if not value:
        return fallback
    return json.loads(value)
