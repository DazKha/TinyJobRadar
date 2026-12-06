#!/usr/bin/env python3
"""Run a post-fix TinySearch/TinyFetch refresh with TinyAgent disabled."""
from __future__ import annotations

import asyncio
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT_PATH = ROOT / "evaluation" / "tinyfish_refresh_validation.json"
sys.path.insert(0, str(ROOT / "backend"))

from config import settings  # noqa: E402
from db import connect  # noqa: E402
from services.sync import refresh  # noqa: E402
from validation_budget import usage  # noqa: E402


EXPECTED_SOURCES = {"zalo", "fpt_software", "kms", "tma", "elca_vietnam", "vietnamworks"}


async def run() -> dict:
    if not settings.live_validation_mode or not settings.tinyfish_api_key:
        raise RuntimeError("Live TinySearch/TinyFetch mode is required")
    with connect() as conn:
        sources_before = [dict(row) for row in conn.execute("SELECT id,url,health FROM sources WHERE enabled=1 ORDER BY id")]
        preferences = json.loads(conn.execute("SELECT data_json FROM preferences WHERE id=1").fetchone()[0])
        agent_runs_before = int(conn.execute("SELECT COUNT(*) FROM sync_runs WHERE trigger_type='tinyfish_tinyagent_experiment'").fetchone()[0])
    if {source["id"] for source in sources_before} != EXPECTED_SOURCES or agent_runs_before != 1:
        raise RuntimeError("Post-fix refresh requires the same six-source database and exactly one previous agent attempt")
    if preferences.get("interactive_fallback_enabled"):
        raise RuntimeError("Interactive fallback must stay disabled for the post-fix refresh")
    settings.sync_concurrency = 1
    settings.detail_fetch_budget = 2
    before = usage()
    started = time.perf_counter()
    summary = await refresh(trigger_type="tinyfish_benchmark_postfix_refresh")
    elapsed_ms = round((time.perf_counter() - started) * 1000)
    after = usage()
    with connect() as conn:
        sources_after = [dict(row) for row in conn.execute("SELECT id,health,last_error,failure_category,access_restricted,retry_eligible,coverage_complete FROM sources WHERE enabled=1 ORDER BY id")]
        jobs = int(conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0])
        agent_runs_after = int(conn.execute("SELECT COUNT(*) FROM sync_runs WHERE trigger_type='tinyfish_tinyagent_experiment'").fetchone()[0])
    agent_delta = after.get("tinyagent_runs", 0) - before.get("tinyagent_runs", 0)
    direct_api_requests = sum(int((source.get("provider_usage") or {}).get("direct_public_api_requests", 0)) for source in summary.get("source_results", []))
    if agent_delta or agent_runs_after != 1 or summary.get("tinyagent_runs", 0) or direct_api_requests:
        raise RuntimeError("Post-fix validation used TinyAgent or a direct public listing API")
    result = {
        "trigger_type": "tinyfish_benchmark_postfix_refresh",
        "status": summary.get("status"),
        "elapsed_ms": elapsed_ms,
        "sources_checked": summary.get("sources_checked"),
        "source_results": summary.get("source_results", []),
        "source_health_after": sources_after,
        "jobs_after": jobs,
        "search_requests": summary.get("search_requests", 0),
        "listing_fetch_urls": summary.get("listing_fetch_urls", 0),
        "detail_fetch_urls": summary.get("detail_fetch_urls", 0),
        "candidates_deferred": summary.get("candidates_deferred", 0),
        "already_known_jobs": summary.get("already_known_jobs", 0),
        "detail_fetches_avoided": summary.get("detail_fetches_avoided", 0),
        "jev_cache_hits": summary.get("jev_cache_hits", 0),
        "deepseek_cache_hits": summary.get("deepseek_cache_hits", 0),
        "jev_live_calls": summary.get("jev_evaluations", 0),
        "deepseek_live_explanations": summary.get("deepseek_explanations", 0),
        "tinyagent_runs": agent_delta,
        "direct_public_api_requests": direct_api_requests,
        "errors": summary.get("errors", []),
        "provider_usage_delta": {key: max(0, int(after.get(key, 0)) - int(before.get(key, 0))) for key in ("tinysearch", "tinyfetch_urls", "jev_evaluations", "deepseek_planning", "deepseek_explanations", "tinyagent_runs")},
        "estimated_cost_delta_usd": round(max(0.0, float(after.get("estimated_cost_usd", 0)) - float(before.get("estimated_cost_usd", 0))), 8),
        "validated_at": datetime.now(timezone.utc).isoformat(),
    }
    report = json.loads(REPORT_PATH.read_text())
    report["post_fix_refresh"] = result
    temp = REPORT_PATH.with_suffix(".tmp")
    temp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    temp.replace(REPORT_PATH)
    return result


if __name__ == "__main__":
    print(json.dumps(asyncio.run(run()), ensure_ascii=False, indent=2))
