#!/usr/bin/env python3
"""Run the hand-labeled daily-use matching sample through the shared Jev pipeline.

This runner reads only verified job records from earlier isolated live databases,
creates fresh single-purpose profile databases, and never copies a user's CV.
DeepSeek explanations are intentionally disabled here so Jev agreement can be
measured independently; explanation live validation is a separate experiment.
"""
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
from services.identity import content_fingerprint  # noqa: E402
from services.matching import recommendation_group  # noqa: E402
from services.sync import _evaluate_and_explain, now_iso  # noqa: E402
from validation_budget import remaining, usage  # noqa: E402


LABELS = ROOT / "evaluation" / "daily_matching_benchmark_labels.json"
RESULTS = ROOT / "evaluation" / "daily_matching_benchmark_results.json"
RELEVANT_GROUPS = {"priority", "worth_exploring", "adjacent"}
EXPECTED_RAW = {"high": "strong", "medium": "possible", "low": "not_relevant"}


def _insert_job(job: dict, row: dict | None, fixture: dict, now: str) -> dict:
    if row:
        return row
    value = {
        "id": f"fixture-{fixture['key']}", "title": fixture["title"],
        "company": fixture["company"], "location": "Ho Chi Minh City",
        "employment_type": "Full-time", "description": fixture["description"],
        "posted_at": None, "posted_at_raw": None, "posted_at_source": None,
        "posted_at_confidence": None, "posted_at_observed_at": None,
        "date_evidence_json": "[]", "page_metadata_published_date": None,
        "page_metadata_published_date_raw": None, "page_metadata_date_relation": None,
        "normalization_version": "fact-text-v2", "identity_version": "vacancy-identity-v2",
        "job_url": f"https://example.invalid/benchmark/{fixture['key']}",
        "apply_url": None, "external_namespace": None, "external_id": None,
        "content_fingerprint": content_fingerprint(fixture["title"], fixture["company"], "Ho Chi Minh City", "Full-time", fixture["description"]),
        "first_seen_at": now, "last_seen_at": now, "last_verified_at": now,
        "content_changed_at": None, "saved": 0, "applied": 0,
        "publication_conflict": 0, "lifecycle_status": "active",
    }
    return value


def _source_job(item: dict) -> dict:
    path = ROOT / item["database"]
    if not path.exists():
        raise FileNotFoundError(f"Verified source database is missing: {item['database']}")
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute("SELECT * FROM jobs WHERE job_url=?", (item["url"],)).fetchone()
        if row is None:
            # Query-string tracking variants are not identity; match exact host/path
            # only when the candidate URL has no corresponding persisted alias.
            from urllib.parse import urlsplit
            wanted = urlsplit(item["url"])
            for candidate in conn.execute("SELECT * FROM jobs"):
                actual = urlsplit(candidate["job_url"])
                if (wanted.hostname or "").casefold() == (actual.hostname or "").casefold() and wanted.path.rstrip("/") == actual.path.rstrip("/"):
                    row = candidate
                    break
        if row is None:
            raise LookupError(f"Verified posting not found in its recorded source database: {item['key']}")
        return dict(row)
    finally:
        conn.close()


def _precision_recall(items: list[dict]) -> dict:
    selected = [item for item in items if item.get("provider_group")]
    predicted = [item for item in selected if item["provider_group"] in RELEVANT_GROUPS]
    expected = [item for item in selected if item["manual_group"] in RELEVANT_GROUPS]
    tp = sum(item["manual_group"] in RELEVANT_GROUPS for item in predicted)
    fp = len(predicted) - tp
    fn = sum(item["provider_group"] not in RELEVANT_GROUPS for item in expected)
    return {
        "recommendation_precision": round(tp / len(predicted), 3) if predicted else None,
        "recommendation_recall": round(tp / len(expected), 3) if expected else None,
        "true_positive": tp, "false_positive": fp, "false_negative": fn,
    }


async def run_profile(profile_id: str, profile: dict, manifest: dict, run_tag: str) -> dict:
    database = ROOT / "runtime" / f"daily_match_{run_tag}_{profile_id}.sqlite3"
    if database.exists():
        raise FileExistsError(f"Refusing to overwrite an isolated benchmark database: {database}")
    settings.database_path = database
    settings.live_validation_mode = True
    settings.jev_evaluation_budget = 30
    settings.sync_concurrency = 2
    settings.deepseek_api_key = ""  # Never send this experiment to DeepSeek.
    init_db()
    now = now_iso()
    preferences = dict(manifest["preferences"])
    preferences.update({"daily_refresh_enabled": False, "daily_refresh_time": "08:00", "timezone": "Asia/Ho_Chi_Minh"})
    with connect() as conn:
        conn.execute("INSERT INTO preferences(id,data_json,updated_at) VALUES(1,?,?)", (json.dumps(preferences, ensure_ascii=False), now))
        if profile.get("cv_text"):
            import hashlib
            cv = profile["cv_text"]
            conn.execute(
                "INSERT INTO cv_profile(id,extracted_text,reviewed_text,sanitized_text,consented,fingerprint,updated_at) VALUES(1,?,?,?,?,?,?)",
                (cv, cv, cv, 1, hashlib.sha256(cv.encode()).hexdigest(), now),
            )
        inserted_ids = []
        job_values = []
        for item in manifest["jobs"]:
            label = item.get("labels", {}).get(profile_id)
            if not label:
                continue
            value = _source_job(item) if item.get("kind") != "controlled_fixture" else None
            value = _insert_job(item, value, item, now)
            columns = [row[1] for row in conn.execute("PRAGMA table_info(jobs)") if row[1] in value]
            conn.execute(
                f"INSERT INTO jobs({','.join(columns)}) VALUES({','.join('?' for _ in columns)})",
                [value[column] for column in columns],
            )
            inserted_ids.append(value["id"])
            job_values.append((item, value, label))

    before = usage()
    summary = {
        "jev_cache_hits": 0, "evaluation_failures": 0, "evaluation_deferred": 0,
        "explanation_failures": 0, "deepseek_cache_hits": 0, "deepseek_fallback_cache_hits": 0,
        "deepseek_retry_deferred": 0, "explanation_deferred": 0,
        "jev_evaluations": 0, "deepseek_explanations": 0,
        "jev_input_tokens": 0, "jev_output_tokens": 0,
        "deepseek_input_tokens": 0, "deepseek_output_tokens": 0,
        "errors": [], "_jev_call_fingerprints": [], "_deepseek_call_fingerprints": [],
    }
    started = time.perf_counter()
    await _evaluate_and_explain(set(inserted_ids), preferences, profile.get("cv_text"), summary, include_explanations=False)
    latency_ms = round((time.perf_counter() - started) * 1000, 2)
    outputs = []
    with connect() as conn:
        for item, job, label in job_values:
            row = conn.execute(
                "SELECT e.result_json,e.input_tokens,e.output_tokens,e.model FROM job_evaluations je JOIN evaluations e ON e.fingerprint=je.fingerprint WHERE je.job_id=?",
                (job["id"],),
            ).fetchone()
            result = json.loads(row["result_json"]) if row else None
            if result:
                result = recommendation_group(result, job, preferences)
            career_level = label["career_relevance"]
            outputs.append({
                "key": item["key"], "title": item["title"], "url": item.get("url"),
                "kind": item.get("kind", "verified_live_job"),
                "manual_career_relevance": career_level,
                "manual_qualification_status": label["qualification_evidence_status"],
                "manual_qualification_alignment": label["qualification_alignment"],
                "manual_group": label["group"], "manual_uncertainty": label["uncertainty"],
                "expected_raw_decision_from_career_label": EXPECTED_RAW[career_level],
                "raw_jev_decision": result.get("raw_jev_decision") if result else None,
                "provider_group": result.get("recommendation_group") if result else None,
                "career_alignment": result.get("career_alignment") if result else None,
                "qualification_alignment": result.get("qualification_alignment") if result else None,
                "qualification_evidence_status": result.get("qualification_evidence_status") if result else None,
                "overall_fit": result.get("overall_fit") if result else None,
                "confidence": result.get("confidence") if result else None,
                "hard_constraint_status": result.get("hard_constraint_status") if result else None,
                "model": row["model"] if row else None,
                "input_tokens": row["input_tokens"] if row else None,
                "output_tokens": row["output_tokens"] if row else None,
            })
    ended_usage = usage()
    metrics = _precision_recall(outputs)
    group_matches = sum(item["manual_group"] == item["provider_group"] for item in outputs)
    raw_matches = sum(item["expected_raw_decision_from_career_label"] == item["raw_jev_decision"] for item in outputs)
    recommended = [item for item in outputs if item["provider_group"] in RELEVANT_GROUPS]
    if profile_id == "no_cv":
        overconfident = [item for item in outputs if item["qualification_evidence_status"] != "unknown"]
    else:
        overconfident = [item for item in outputs if item["manual_qualification_alignment"] == "gaps" and (item["qualification_alignment"] or 0) >= 75]
    return {
        "profile": profile_id,
        "synthetic_cv_consent": bool(profile.get("cv_text")),
        "job_pairs": len(outputs),
        "unique_jev_evaluations": summary["jev_evaluations"],
        "cached_jev_results": summary["jev_cache_hits"],
        "failed_jev_evaluations": summary["evaluation_failures"],
        "deepseek_provider_calls": 0,
        "wall_latency_ms": latency_ms,
        "total_input_tokens": sum(item["input_tokens"] or 0 for item in outputs),
        "total_output_tokens": sum(item["output_tokens"] or 0 for item in outputs),
        "raw_decision_exact_agreement": round(raw_matches / len(outputs), 3) if outputs else None,
        "product_group_exact_agreement": round(group_matches / len(outputs), 3) if outputs else None,
        **metrics,
        "qualification_overconfidence_count": len(overconfident),
        "high_career_cases_demoted_by_missing_cv": [
            item["key"] for item in outputs if profile_id == "no_cv"
            and item["manual_career_relevance"] == "high"
            and item["qualification_evidence_status"] == "unknown"
            and item["provider_group"] not in {"priority", "worth_exploring"}
        ],
        "recommendation_group_distribution": {
            key: sum(item["provider_group"] == key for item in outputs)
            for key in ("priority", "worth_exploring", "adjacent", "needs_review", "not_relevant")
        },
        "raw_decision_distribution": {
            key: sum(item["raw_jev_decision"] == key for item in outputs)
            for key in ("strong", "possible", "not_relevant", "insufficient_evidence", "needs_review")
        },
        "results": outputs,
        "database": str(database.relative_to(ROOT)),
        "provider_usage_delta": {
            key: max(0, int(ended_usage.get(key, 0)) - int(before.get(key, 0)))
            for key in ("jev_evaluations", "deepseek_explanations", "deepseek_planning")
        },
        "estimated_cost_delta_usd": round(max(0.0, ended_usage.get("estimated_cost_usd", 0) - before.get("estimated_cost_usd", 0)), 8),
        "errors": summary["errors"],
    }


async def main() -> None:
    if not settings.jev_api_key:
        raise RuntimeError("Jev credentials are unavailable; live benchmark was not run")
    manifest = json.loads(LABELS.read_text())
    expected_pairs = sum(len(item.get("labels", {})) for item in manifest["jobs"])
    if expected_pairs != 29:
        raise ValueError(f"Expected exactly 29 manually labeled profile/job pairs, got {expected_pairs}")
    if remaining("jev_evaluations") < expected_pairs:
        raise RuntimeError("Remaining authorized Jev unique-evaluation budget is insufficient")
    run_tag = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    before = usage()
    profile_results = []
    for profile_id, profile in manifest["profiles"].items():
        profile_results.append(await run_profile(profile_id, profile, manifest, run_tag))
    after = usage()
    result = {
        "run_at": datetime.now(timezone.utc).isoformat(),
        "label_file": str(LABELS.relative_to(ROOT)),
        "labeling_independence": "Reviewer labels were committed before this live Jev run; these labels are not a hiring ground truth.",
        "run_scope": "29 job/profile pairs across 14 previously verified public postings and one controlled synthetic technical-consulting fixture.",
        "deepseek_disabled_for_this_experiment": True,
        "profiles": profile_results,
        "provider_usage_before": before,
        "provider_usage_after": after,
        "cumulative_usage_delta": {
            key: max(0, int(after.get(key, 0)) - int(before.get(key, 0)))
            for key in ("jev_evaluations", "deepseek_explanations", "deepseek_planning")
        },
        "estimated_cost_delta_usd": round(max(0.0, after.get("estimated_cost_usd", 0) - before.get("estimated_cost_usd", 0)), 8),
        "cost_basis": "Jev official input-token rate at $0.042/M; output is free. The report records token-derived estimates, not billing receipts.",
    }
    RESULTS.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({
        "results_file": str(RESULTS.relative_to(ROOT)),
        "profile_summaries": [{key: value for key, value in profile.items() if key not in {"results"}} for profile in profile_results],
        "cumulative_usage_delta": result["cumulative_usage_delta"],
        "estimated_cost_delta_usd": result["estimated_cost_delta_usd"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
