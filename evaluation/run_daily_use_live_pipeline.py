#!/usr/bin/env python3
"""Run one isolated production-path sync and append its measured source evidence."""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from config import settings  # noqa: E402
from db import connect, init_db  # noqa: E402
from services.sync import refresh  # noqa: E402
from validation_budget import usage  # noqa: E402

REPORT = ROOT / "evaluation/daily_use_live_pipeline.json"


def _job_snapshot() -> list[dict]:
    values = []
    with connect() as conn:
        rows = conn.execute(
            "SELECT j.id,j.title,j.company,j.location,j.employment_type,j.description,j.posted_at,j.posted_at_raw,j.posted_at_source,j.posted_at_confidence,j.job_url,j.last_verified_at,e.result_json "
            "FROM jobs j LEFT JOIN job_evaluations je ON je.job_id=j.id LEFT JOIN evaluations e ON e.fingerprint=je.fingerprint ORDER BY COALESCE(j.posted_at,'0000-00-00') DESC,j.first_seen_at DESC"
        ).fetchall()
    for row in rows:
        result = json.loads(row["result_json"]) if row["result_json"] else {}
        values.append({
            "title": row["title"], "company": row["company"], "location": row["location"],
            "employment_type": row["employment_type"], "job_url": row["job_url"],
            "jd_characters": len(row["description"] or ""), "posted_at": row["posted_at"],
            "posted_at_raw": row["posted_at_raw"], "posted_at_source": row["posted_at_source"],
            "posted_at_confidence": row["posted_at_confidence"], "last_verified_at": row["last_verified_at"],
            "raw_jev_decision": result.get("raw_jev_decision", result.get("decision")),
            "recommendation_group": result.get("recommendation_group"),
            "career_alignment": result.get("career_alignment"),
            "qualification_alignment": result.get("qualification_alignment"),
            "qualification_evidence_status": result.get("qualification_evidence_status"),
        })
    return values


def _source_health() -> list[dict]:
    with connect() as conn:
        rows = conn.execute("SELECT id,name,url,health,last_check,last_successful_check,failure_category,interaction_required,access_restricted,retry_eligible,coverage_complete,last_checked_scope,acquisition_method FROM sources ORDER BY name").fetchall()
    return [dict(row) | {"interaction_required": bool(row["interaction_required"]), "access_restricted": bool(row["access_restricted"]), "retry_eligible": bool(row["retry_eligible"]), "coverage_complete": bool(row["coverage_complete"])} for row in rows]


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--evaluation-only", action="store_true", help="reuse stored jobs and Jev results without rediscovery")
    args = parser.parse_args()
    if args.runs != 1:
        raise ValueError("Run one refresh at a time so the first result can be inspected before the repeat")
    if not settings.live_validation_mode:
        raise RuntimeError("LIVE_VALIDATION_MODE must be enabled for this live benchmark")
    if not settings.database_path.exists():
        raise FileNotFoundError("The isolated live database was not prepared")
    init_db()
    before = usage()
    started = time.perf_counter()
    trigger_type = "evaluation_only" if args.evaluation_only else "manual"
    summary = await refresh(trigger_type=trigger_type, evaluation_only=args.evaluation_only)
    latency_ms = round((time.perf_counter() - started) * 1000, 2)
    after = usage()
    run = {
        "run_at": datetime.now(timezone.utc).isoformat(),
        "trigger_type": trigger_type,
        "latency_ms": latency_ms,
        "summary": summary,
        "jobs_after_run": _job_snapshot(),
        "source_health_after_run": _source_health(),
        "provider_usage_before": before,
        "provider_usage_after": after,
        "provider_usage_delta": {key: max(0, int(after.get(key, 0)) - int(before.get(key, 0))) for key in ("tinysearch", "tinyfetch_urls", "jev_evaluations", "deepseek_explanations", "deepseek_planning", "tinyagent_runs")},
        "estimated_cost_delta_usd": round(max(0.0, float(after.get("estimated_cost_usd", 0)) - float(before.get("estimated_cost_usd", 0))), 8),
        "reserved_cost_usd_after": round(sum(float(value) for value in after.get("reserved_costs", {}).values()), 8),
    }
    report = json.loads(REPORT.read_text()) if REPORT.exists() else {
        "run_date": datetime.now(timezone.utc).date().isoformat(),
        "isolated_database": str(settings.database_path.relative_to(ROOT)) if settings.database_path.is_relative_to(ROOT) else "external path",
        "preferences_source": "synthetic benchmark preferences from daily_matching_benchmark_labels.json; no user CV",
        "tinyagent_enabled": True,
        "runs": [],
    }
    report["runs"].append(run)
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({
        "report": str(REPORT.relative_to(ROOT)),
        "run_index": len(report["runs"]),
        "status": summary.get("status"),
        "message": summary.get("message"),
        "sources": summary.get("source_results"),
        "new_discoveries": summary.get("new_discoveries"),
        "verified_recent": summary.get("recently_posted"),
        "jevcache_hits": summary.get("jev_cache_hits"),
        "jev_calls": summary.get("jev_evaluations"),
        "deepseek_cache_hits": summary.get("deepseek_cache_hits"),
        "deepseek_calls": summary.get("deepseek_explanations"),
        "tinyagent_runs": summary.get("tinyagent_runs", 0),
        "tinyagent_steps": summary.get("tinyagent_steps", 0),
        "provider_usage_delta": run["provider_usage_delta"],
        "estimated_cost_delta_usd": run["estimated_cost_delta_usd"],
        "latency_ms": latency_ms,
        "verified_job_count": len(run["jobs_after_run"]),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
