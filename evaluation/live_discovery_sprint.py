"""Run repeatable, budget-guarded live discovery through the application sync path.

Example:
  python evaluation/live_discovery_sprint.py --seed --refreshes 1
  python evaluation/live_discovery_sprint.py --refreshes 1

The runner always uses an isolated SQLite file and the cumulative provider guard.
It records derived evidence and public URLs, never provider credentials or full JDs.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from config import settings  # noqa: E402
from db import connect, init_db  # noqa: E402
from services.sync import refresh  # noqa: E402
from validation_budget import usage  # noqa: E402


SOURCES = [
    ("live-bosch", "Bosch careers", "https://jobs.smartrecruiters.com/BoschGroup", "company"),
    ("live-tinyfish", "TinyFish careers", "https://app.dover.com/apply/tinyfish", "company"),
    ("live-vng", "VNG Careers", "https://career.vng.com.vn/en/job-search", "company"),
    ("live-itviec", "ITviec", "https://itviec.com/it-jobs", "job_board"),
    ("live-vietnamworks", "VietnamWorks", "https://www.vietnamworks.com/", "job_board"),
]
PREFERENCES = {
    "roles": ["AI Engineer", "Software Engineer", "Backend Engineer"],
    "desired_work": "Build AI agents, LLM applications, RAG systems and backend APIs",
    "location": ["Ho Chi Minh City", "HCMC"],
    "seniority": ["Intern", "Fresher", "Junior"],
    "employment_type": ["Internship", "Full-time"],
    "daily_refresh_enabled": False,
    "daily_refresh_time": "08:00",
    "timezone": "Asia/Ho_Chi_Minh",
}


def seed_database():
    init_db()
    timestamp = datetime.now(timezone.utc).isoformat()
    with connect() as conn:
        for source_id, name, url, source_type in SOURCES:
            conn.execute(
                "INSERT INTO sources(id,name,url,source_type,enabled,health,created_at,updated_at) "
                "VALUES(?,?,?,?,1,'unchecked',?,?) "
                "ON CONFLICT(id) DO UPDATE SET name=excluded.name,url=excluded.url,source_type=excluded.source_type,enabled=1,updated_at=excluded.updated_at",
                (source_id, name, url, source_type, timestamp, timestamp),
            )
        conn.execute(
            "INSERT INTO preferences(id,data_json,updated_at) VALUES(1,?,?) "
            "ON CONFLICT(id) DO UPDATE SET data_json=excluded.data_json,updated_at=excluded.updated_at",
            (json.dumps(PREFERENCES, ensure_ascii=False), timestamp),
        )


def snapshot_jobs() -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT j.*, GROUP_CONCAT(s.name, ' | ') AS source_names "
            "FROM jobs j LEFT JOIN job_sources js ON js.job_id=j.id "
            "LEFT JOIN sources s ON s.id=js.source_id GROUP BY j.id ORDER BY j.first_seen_at"
        ).fetchall()
        output = []
        for row in rows:
            job = dict(row)
            evaluation = conn.execute(
                "SELECT e.result_json FROM job_evaluations je JOIN evaluations e ON e.fingerprint=je.fingerprint WHERE je.job_id=?",
                (job["id"],),
            ).fetchone()
            explanation = conn.execute(
                "SELECT e.result_json FROM job_explanations je JOIN explanations e ON e.fingerprint=je.fingerprint WHERE je.job_id=?",
                (job["id"],),
            ).fetchone()
            output.append({
                "id": job["id"], "title": job["title"], "company": job["company"],
                "location": job["location"], "employment_type": job["employment_type"],
                "job_url": job["job_url"], "source_names": job["source_names"],
                "substantive_jd_characters": len(job["description"]),
                "content_fingerprint": job["content_fingerprint"],
                "posted_at": job["posted_at"], "posted_at_raw": job["posted_at_raw"],
                "posted_at_source": job["posted_at_source"],
                "posted_at_confidence": job["posted_at_confidence"],
                "posted_at_observed_at": job["posted_at_observed_at"],
                "date_evidence": json.loads(job["date_evidence_json"] or "[]"),
                "page_metadata_published_date": job["page_metadata_published_date"],
                "page_metadata_published_date_raw": job["page_metadata_published_date_raw"],
                "page_metadata_date_relation": job["page_metadata_date_relation"],
                "publication_conflict": bool(job["publication_conflict"]),
                "first_seen_at": job["first_seen_at"], "last_verified_at": job["last_verified_at"],
                "evaluation": json.loads(evaluation["result_json"]) if evaluation else None,
                "explanation": json.loads(explanation["result_json"]) if explanation else None,
            })
        return output


def candidate_failures() -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT canonical_url,title,status,attempts,last_error,source_ids_json,first_seen_at "
            "FROM candidates WHERE status IN ('failed','needs_review') ORDER BY first_seen_at"
        ).fetchall()
    return [{
        **dict(row), "source_ids": json.loads(row["source_ids_json"] or "[]"),
    } for row in rows]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--database", type=Path, default=ROOT / "runtime" / "live_validation_discovery_sprint.sqlite3")
    parser.add_argument("--output", type=Path, default=ROOT / "evaluation" / "live_discovery_sprint.json")
    parser.add_argument("--seed", action="store_true", help="Create or seed the isolated database with the five benchmark sources")
    parser.add_argument("--refreshes", type=int, default=1)
    parser.add_argument("--detail-budget", type=int, default=25)
    parser.add_argument("--jev-budget", type=int, default=30)
    parser.add_argument("--source-id", help="Limit one refresh to a seeded source id, using the same application pipeline")
    args = parser.parse_args()
    if args.refreshes < 1 or args.refreshes > 2:
        parser.error("--refreshes must be 1 or 2")

    settings.database_path = args.database.resolve()
    settings.live_validation_mode = True
    settings.detail_fetch_budget = min(80, max(0, args.detail_budget))
    settings.jev_evaluation_budget = min(30, max(0, args.jev_budget))
    settings.sync_concurrency = min(settings.sync_concurrency, 4)
    if args.seed:
        seed_database()
    else:
        init_db()
    if not settings.tinyfish_api_key:
        raise SystemExit("TINYFISH_API_KEY is not configured; no live provider calls were made")

    previous_refreshes = []
    if args.output.exists():
        prior_report = json.loads(args.output.read_text())
        if Path(prior_report.get("isolated_database", "")).name != settings.database_path.name:
            raise SystemExit("Output report belongs to a different database; choose a separate --output path")
        previous_refreshes = prior_report.get("refreshes", [])
    results = []
    for index in range(args.refreshes):
        started = datetime.now(timezone.utc)
        result = asyncio.run(refresh(trigger_type="live-validation", source_id=args.source_id))
        ended = datetime.now(timezone.utc)
        results.append({
            "refresh_index": len(previous_refreshes) + index + 1,
            "source_filter": args.source_id,
            "elapsed_seconds": round((ended - started).total_seconds(), 3),
            "summary": result,
            "job_snapshot": snapshot_jobs(),
            "failed_candidates": candidate_failures(),
            "cumulative_provider_ledger": usage(),
        })
    report = {
        "run_at": datetime.now(timezone.utc).isoformat(),
        "isolated_database": str(settings.database_path.relative_to(ROOT)),
        "live_validation_mode": True,
        "tinyagent_runs": 0,
        "preferences": PREFERENCES,
        "sources": [{"id": sid, "name": name, "url": url, "source_type": kind} for sid, name, url, kind in SOURCES],
        "refreshes": previous_refreshes + results,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({
        "report": str(args.output),
        "database": str(settings.database_path),
        "refreshes": [{
            "status": item["summary"]["status"], "sources_checked": item["summary"]["sources_checked"],
            "new_discoveries": item["summary"]["new_discoveries"],
            "verified_jobs": sum(row["verified_jobs"] for row in item["summary"]["source_results"]),
            "detail_fetch_urls": item["summary"]["detail_fetch_urls"],
            "jev_calls": item["summary"]["provider_usage"]["jev_evaluations"],
            "deepseek_explanations": item["summary"]["provider_usage"]["deepseek_explanations"],
            "elapsed_seconds": item["elapsed_seconds"],
        } for item in results],
        "provider_usage": results[-1]["cumulative_provider_ledger"],
    }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
