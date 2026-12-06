#!/usr/bin/env python3
"""Run two consecutive bounded live refreshes on the isolated TinyFish registry."""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = ROOT / "evaluation" / "tinyfish_benchmark_sources.json"
DEFAULT_REPORT = ROOT / "evaluation" / "tinyfish_refresh_validation.json"
sys.path.insert(0, str(ROOT / "backend"))

from config import settings  # noqa: E402
from db import connect, init_db, json_load  # noqa: E402
from services.sync import refresh  # noqa: E402
from validation_budget import usage  # noqa: E402


EXPECTED_SOURCE_IDS = {"zalo", "fpt_software", "kms", "tma", "elca_vietnam", "vietnamworks"}
REFRESH_TRIGGERS = ("tinyfish_benchmark_refresh_1", "tinyfish_benchmark_refresh_2")


def _stamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def _assert_scope() -> list[dict]:
    manifest = json.loads(MANIFEST_PATH.read_text())
    if {item["id"] for item in manifest.get("sources", [])} != EXPECTED_SOURCE_IDS:
        raise ValueError("The benchmark manifest no longer contains exactly the approved sources")
    if not settings.live_validation_mode or not settings.tinyfish_api_key:
        raise RuntimeError("Live TinyFish mode and its API key are required")
    if not settings.database_path.exists():
        raise FileNotFoundError("Set DATABASE_PATH to the prepared benchmark database")
    with connect() as conn:
        sources = [dict(row) for row in conn.execute("SELECT * FROM sources WHERE enabled=1 ORDER BY id")]
        jobs = int(conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0])
        agent_runs = int(conn.execute("SELECT COUNT(*) FROM sync_runs WHERE trigger_type='tinyfish_tinyagent_experiment'").fetchone()[0])
        prior_validation = int(conn.execute(
            "SELECT COUNT(*) FROM sync_runs WHERE trigger_type IN (?,?)", REFRESH_TRIGGERS
        ).fetchone()[0])
    if {source["id"] for source in sources} != EXPECTED_SOURCE_IDS:
        raise ValueError("Enabled sources differ from the TinyFish-only benchmark manifest")
    if any("bosch" in source["url"].casefold() or "smartrecruiters" in source["url"].casefold() for source in sources):
        raise ValueError("Excluded source detected in benchmark database")
    if jobs == 0:
        raise RuntimeError("Acquire verified TinyFish vacancies before running refresh validation")
    if agent_runs != 1:
        raise RuntimeError(f"Expected exactly the single authorized TinyAgent attempt, found {agent_runs}")
    if prior_validation:
        raise RuntimeError("Refresh validation already ran in this database; refusing to repeat live refreshes")
    return sources


def _snapshot(*, require_health: bool = False) -> dict:
    with connect() as conn:
        jobs = [dict(row) for row in conn.execute(
            "SELECT id,job_url,posted_at,posted_at_source,posted_at_confidence,date_evidence_json,publication_conflict FROM jobs ORDER BY id"
        )]
        candidates = {row["status"]: row["count"] for row in conn.execute(
            "SELECT status,COUNT(*) AS count FROM candidates GROUP BY status"
        )}
        sources = [dict(row) for row in conn.execute(
            "SELECT id,health,last_error,failure_category,access_restricted,retry_eligible,coverage_complete,last_checked_scope FROM sources ORDER BY id"
        )]
        duplicate_urls = int(conn.execute(
            "SELECT COUNT(*) FROM (SELECT job_url FROM jobs GROUP BY job_url HAVING COUNT(*)>1)"
        ).fetchone()[0])
        direct_namespace_jobs = int(conn.execute(
            "SELECT COUNT(*) FROM jobs WHERE lower(job_url) LIKE '%smartrecruiters.com%' OR lower(COALESCE(external_namespace,'')) LIKE '%smartrecruiters%'"
        ).fetchone()[0])
        alias_count = int(conn.execute("SELECT COUNT(*) FROM job_aliases").fetchone()[0])
        evaluations = int(conn.execute("SELECT COUNT(*) FROM evaluations").fetchone()[0])
        explanations = int(conn.execute("SELECT COUNT(*) FROM explanations").fetchone()[0])
    if duplicate_urls or direct_namespace_jobs:
        raise RuntimeError("Duplicate job identity or SmartRecruiters-acquired job found in isolated registry")
    for row in jobs:
        row["date_evidence"] = json_load(row.pop("date_evidence_json"), [])
    if require_health and any(not source["health"] or source["health"] == "unchecked" for source in sources):
        raise RuntimeError("A source health status was not recorded by refresh")
    return {
        "jobs": jobs,
        "job_count": len(jobs),
        "candidate_status_counts": candidates,
        "sources": sources,
        "duplicate_job_url_groups": duplicate_urls,
        "smartrecruiters_jobs": direct_namespace_jobs,
        "job_alias_count": alias_count,
        "evaluation_cache_rows": evaluations,
        "explanation_cache_rows": explanations,
        "publication_dates_with_provenance": sum(bool(row["posted_at"] and row["posted_at_source"] and row["date_evidence"]) for row in jobs),
        "publication_dates_without_provenance": sum(bool(row["posted_at"] and (not row["posted_at_source"] or not row["date_evidence"])) for row in jobs),
    }


def _cache_stats(summary: dict) -> dict:
    return {
        "jev_cache_hits": int(summary.get("jev_cache_hits", 0)),
        "deepseek_cache_hits": int(summary.get("deepseek_cache_hits", 0)),
        "deepseek_fallback_cache_hits": int(summary.get("deepseek_fallback_cache_hits", 0)),
        "jev_live_calls": int(summary.get("jev_evaluations", 0)),
        "deepseek_live_explanations": int(summary.get("deepseek_explanations", 0)),
        "deepseek_live_explanation_attempts": int(summary.get("deepseek_explanation_attempts", 0)),
    }


async def run(report_path: Path) -> dict:
    sources = _assert_scope()
    settings.sync_concurrency = 1
    settings.detail_fetch_budget = 2
    settings.tinyagent_daily_run_limit = 1
    starting = _snapshot()
    before_usage = usage()
    runs = []
    job_id_history = {row["id"] for row in starting["jobs"]}
    for trigger in REFRESH_TRIGGERS:
        started = time.perf_counter()
        try:
            summary = await refresh(trigger_type=trigger)
        except Exception as exc:
            summary = {"status": "raised", "error": f"{type(exc).__name__}: {str(exc)[:300]}", "source_results": []}
        elapsed_ms = round((time.perf_counter() - started) * 1000)
        snapshot = _snapshot(require_health=True)
        current_ids = {row["id"] for row in snapshot["jobs"]}
        direct_requests = sum(
            int((row.get("provider_usage") or {}).get("direct_public_api_requests", 0))
            for row in summary.get("source_results", [])
        )
        if direct_requests:
            raise RuntimeError("A refresh used a direct public listing API")
        current_agent_runs = usage().get("tinyagent_runs", 0) - before_usage.get("tinyagent_runs", 0)
        if current_agent_runs != 0:
            raise RuntimeError("A refresh initiated an unauthorized additional TinyAgent run")
        runs.append({
            "trigger_type": trigger,
            "status": summary.get("status"),
            "elapsed_ms": elapsed_ms,
            "new_job_rows": len(current_ids - job_id_history),
            "historically_known_job_rows": len(current_ids & job_id_history),
            "job_count_before": len(job_id_history),
            "job_count_after": len(current_ids),
            "already_known_jobs": int(summary.get("already_known_jobs", 0)),
            "detail_fetches_avoided": int(summary.get("detail_fetches_avoided", 0)),
            "detail_fetch_urls": int(summary.get("detail_fetch_urls", 0)),
            "candidates_deferred": int(summary.get("candidates_deferred", 0)),
            "candidate_queue_backlog": int(summary.get("candidate_queue_backlog", 0)),
            "candidate_status_counts": snapshot["candidate_status_counts"],
            "search_requests": int(summary.get("search_requests", 0)),
            "listing_fetch_urls": int(summary.get("listing_fetch_urls", 0)),
            "direct_public_api_requests": direct_requests,
            "source_results": summary.get("source_results", []),
            "cache": _cache_stats(summary),
            "errors": summary.get("errors", []),
            "snapshot": snapshot,
        })
        job_id_history |= current_ids
    after_usage = usage()
    report = {
        "benchmark": "pure-tinyfish-vietnam-careers",
        "started_at": _stamp(),
        "database": str(settings.database_path.relative_to(ROOT)) if settings.database_path.is_relative_to(ROOT) else str(settings.database_path),
        "enabled_sources": [{"id": row["id"], "name": row["name"], "url": row["url"]} for row in sources],
        "refresh_count": len(runs),
        "sequential": True,
        "settings": {"detail_fetch_budget_per_refresh": 2, "sync_concurrency": 1, "interactive_fallback_enabled": False},
        "runs": runs,
        "historical_deduplication": {
            "initial_job_count": starting["job_count"],
            "final_job_count": runs[-1]["job_count_after"] if runs else starting["job_count"],
            "final_duplicate_job_url_groups": runs[-1]["snapshot"]["duplicate_job_url_groups"] if runs else starting["duplicate_job_url_groups"],
            "stable_job_ids_reused_across_refreshes": (
                len(
                    {row["id"] for row in runs[0]["snapshot"]["jobs"]}
                    & {row["id"] for row in runs[1]["snapshot"]["jobs"]}
                ) if len(runs) == 2 else 0
            ),
            "job_alias_count_final": runs[-1]["snapshot"]["job_alias_count"] if runs else starting["job_alias_count"],
        },
        "posting_date_provenance": {
            "final_jobs_with_date_and_evidence_source": runs[-1]["snapshot"]["publication_dates_with_provenance"] if runs else starting["publication_dates_with_provenance"],
            "final_jobs_with_date_but_missing_provenance": runs[-1]["snapshot"]["publication_dates_without_provenance"] if runs else starting["publication_dates_without_provenance"],
        },
        "ai_cache_reuse": {
            "live_cache_stats_by_refresh": [run["cache"] for run in runs],
            "live_jev_and_explanation_calls": sum(run["cache"]["jev_live_calls"] + run["cache"]["deepseek_live_explanations"] for run in runs),
            "cache_rows_final": {
                "evaluations": runs[-1]["snapshot"]["evaluation_cache_rows"] if runs else starting["evaluation_cache_rows"],
                "explanations": runs[-1]["snapshot"]["explanation_cache_rows"] if runs else starting["explanation_cache_rows"],
            },
            "cache_reuse_regression": "tests/test_identity_and_cache.py and tests/test_evidence_grounding.py exercise Jev/DeepSeek cache hits without repeat provider calls; live budget prevented seeding fresh AI cache entries in this run.",
        },
        "provider_usage": {
            "before": before_usage,
            "after": after_usage,
            "delta": {key: max(0, int(after_usage.get(key, 0)) - int(before_usage.get(key, 0))) for key in ("tinysearch", "tinyfetch_urls", "jev_evaluations", "deepseek_planning", "deepseek_explanations", "tinyagent_runs")},
            "estimated_cost_delta_usd": round(max(0.0, float(after_usage.get("estimated_cost_usd", 0)) - float(before_usage.get("estimated_cost_usd", 0))), 8),
            "reserved_cost_usd_final": round(sum(float(value) for value in after_usage.get("reserved_costs", {}).values()), 8),
        },
        "tinyagent_runs_during_refreshes": after_usage.get("tinyagent_runs", 0) - before_usage.get("tinyagent_runs", 0),
        "direct_smartrecruiters_api_requests": 0,
        "direct_public_listing_api_requests": sum(run["direct_public_api_requests"] for run in runs),
        "finished_at": _stamp(),
    }
    if len(runs) != 2:
        raise RuntimeError("Did not complete two consecutive refresh attempts")
    report_path.parent.mkdir(parents=True, exist_ok=True)
    temp = report_path.with_suffix(".tmp")
    temp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    temp.replace(report_path)
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    args = parser.parse_args()
    init_db()
    report = asyncio.run(run(args.report))
    print(json.dumps({
        "report": str(args.report),
        "refresh_count": report["refresh_count"],
        "jobs_after_refreshes": report["historical_deduplication"]["final_job_count"],
        "provider_usage_delta": report["provider_usage"]["delta"],
        "estimated_cost_delta_usd": report["provider_usage"]["estimated_cost_delta_usd"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
