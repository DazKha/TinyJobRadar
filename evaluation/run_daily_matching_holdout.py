#!/usr/bin/env python3
"""One post-calibration held-out Jev case; labels are fixed before the call."""
from __future__ import annotations

import asyncio
import json
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from config import settings  # noqa: E402
from db import connect, init_db  # noqa: E402
from services.matching import recommendation_group  # noqa: E402
from services.sync import _evaluate_and_explain, now_iso  # noqa: E402
from validation_budget import remaining, usage  # noqa: E402


async def main() -> None:
    label = json.loads((ROOT / "evaluation/daily_matching_holdout_label.json").read_text())
    if not label.get("labeled_before_provider_call"):
        raise RuntimeError("Holdout labels must be written before a live evaluation")
    if not settings.jev_api_key:
        raise RuntimeError("Jev credentials are unavailable")
    if remaining("jev_evaluations") < 1:
        raise RuntimeError("No authorized Jev evaluation remains")
    source_path = ROOT / label["job"]["database"]
    source = sqlite3.connect(f"file:{source_path}?mode=ro", uri=True)
    source.row_factory = sqlite3.Row
    try:
        row = source.execute("SELECT * FROM jobs WHERE job_url=?", (label["job"]["url"],)).fetchone()
    finally:
        source.close()
    if row is None:
        raise LookupError("Labeled held-out vacancy not found in its verified source database")
    job = dict(row)
    run_tag = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    database = ROOT / "runtime" / f"daily_match_holdout_{run_tag}.sqlite3"
    if database.exists():
        raise FileExistsError(database)
    settings.database_path = database
    settings.live_validation_mode = True
    settings.jev_evaluation_budget = 1
    settings.sync_concurrency = 1
    settings.deepseek_api_key = ""
    init_db()
    now = now_iso()
    with connect() as conn:
        conn.execute("INSERT INTO preferences(id,data_json,updated_at) VALUES(1,?,?)", (json.dumps(label["preferences"], ensure_ascii=False), now))
        columns = [row[1] for row in conn.execute("PRAGMA table_info(jobs)") if row[1] in job]
        conn.execute(f"INSERT INTO jobs({','.join(columns)}) VALUES({','.join('?' for _ in columns)})", [job[column] for column in columns])
    before = usage()
    summary = {
        "jev_cache_hits": 0, "evaluation_failures": 0, "evaluation_deferred": 0,
        "deepseek_cache_hits": 0, "deepseek_fallback_cache_hits": 0,
        "deepseek_retry_deferred": 0, "explanation_deferred": 0,
        "jev_evaluations": 0, "deepseek_explanations": 0,
        "jev_input_tokens": 0, "jev_output_tokens": 0,
        "deepseek_input_tokens": 0, "deepseek_output_tokens": 0,
        "errors": [], "_jev_call_fingerprints": [], "_deepseek_call_fingerprints": [],
    }
    started = time.perf_counter()
    await _evaluate_and_explain({job["id"]}, label["preferences"], None, summary, include_explanations=False)
    latency = round((time.perf_counter() - started) * 1000, 2)
    with connect() as conn:
        result_row = conn.execute("SELECT e.result_json,e.input_tokens,e.output_tokens,e.model FROM job_evaluations je JOIN evaluations e ON e.fingerprint=je.fingerprint WHERE je.job_id=?", (job["id"],)).fetchone()
    if result_row is None:
        raise RuntimeError(f"Held-out Jev evaluation failed: {summary['errors']}")
    result = recommendation_group(json.loads(result_row["result_json"]), job, label["preferences"])
    after = usage()
    report = {
        "run_at": datetime.now(timezone.utc).isoformat(),
        "label": label,
        "verified_job_evidence": {"title": job["title"], "company": job["company"], "url": job["job_url"], "jd_characters": len(job["description"]), "posted_at": job["posted_at"], "date_source": job["posted_at_source"]},
        "provider_result": {key: result.get(key) for key in ("raw_jev_decision", "recommendation_group", "career_alignment", "qualification_alignment", "qualification_evidence_status", "overall_fit", "hard_constraint_status", "model", "prompt_version", "rubric_version")},
        "tokens": {"input": result_row["input_tokens"], "output": result_row["output_tokens"]},
        "latency_ms": latency,
        "provider_usage_delta": {key: after.get(key, 0) - before.get(key, 0) for key in ("jev_evaluations", "deepseek_explanations", "deepseek_planning")},
        "estimated_cost_delta_usd": round(after.get("estimated_cost_usd", 0) - before.get("estimated_cost_usd", 0), 8),
        "independent_validation_limit": "One held-out posting only; useful as an error check, not a generalization estimate.",
        "database": str(database.relative_to(ROOT)),
    }
    (ROOT / "evaluation/daily_matching_holdout_result.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
