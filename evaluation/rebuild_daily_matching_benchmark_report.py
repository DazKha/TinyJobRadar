#!/usr/bin/env python3
"""Reclassify stored live Jev outputs after a product-policy-only edit.

This script makes zero provider calls. It keeps the original reviewer labels
and raw Jev responses/scores, then reapplies the current display grouping.
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from config import settings  # noqa: E402
from services.matching import RECOMMENDATION_POLICY_VERSION, recommendation_group  # noqa: E402
from validation_budget import usage  # noqa: E402

LABELS = json.loads((ROOT / "evaluation/daily_matching_benchmark_labels.json").read_text())
RESULTS_PATH = ROOT / "evaluation/daily_matching_benchmark_results.json"
RELEVANT_GROUPS = {"priority", "worth_exploring", "adjacent"}
BASELINE = {"tinysearch": 49, "tinyfetch_urls": 151, "jev_evaluations": 42, "deepseek_planning": 7, "deepseek_explanations": 81, "tinyagent_runs": 0}


def _load_job(profile_db: Path, item: dict, manifest_item: dict) -> dict:
    if manifest_item.get("kind") == "controlled_fixture":
        return {"title": manifest_item["title"], "company": manifest_item["company"], "location": "Ho Chi Minh City", "employment_type": "Full-time", "description": manifest_item["description"]}
    conn = sqlite3.connect(f"file:{profile_db}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute("SELECT * FROM jobs WHERE job_url=?", (item["url"],)).fetchone()
        if row is None:
            wanted = urlsplit(item["url"])
            for candidate in conn.execute("SELECT * FROM jobs"):
                actual = urlsplit(candidate["job_url"])
                if (wanted.hostname or "").casefold() == (actual.hostname or "").casefold() and wanted.path.rstrip("/") == actual.path.rstrip("/"):
                    row = candidate
                    break
        if row is None:
            raise LookupError(f"Live-evaluated job missing from isolated profile database: {item['key']}")
        return dict(row)
    finally:
        conn.close()


def _metrics(items: list[dict]) -> dict:
    predicted = [item for item in items if item["provider_group"] in RELEVANT_GROUPS]
    expected = [item for item in items if item["manual_group"] in RELEVANT_GROUPS]
    tp = sum(item["manual_group"] in RELEVANT_GROUPS for item in predicted)
    return {
        "recommendation_precision": round(tp / len(predicted), 3) if predicted else None,
        "recommendation_recall": round(tp / len(expected), 3) if expected else None,
        "true_positive": tp, "false_positive": len(predicted) - tp,
        "false_negative": len(expected) - tp,
    }


def main() -> None:
    report = json.loads(RESULTS_PATH.read_text())
    for profile in report["profiles"]:
        profile_id = profile["profile"]
        profile_db = ROOT / profile["database"]
        for item in profile["results"]:
            manifest_item = next(job for job in LABELS["jobs"] if job["key"] == item["key"])
            job = _load_job(profile_db, item, manifest_item)
            mapped = recommendation_group({
                "decision": item["raw_jev_decision"],
                "career_alignment": item["career_alignment"],
                "qualification_alignment": item["qualification_alignment"],
                "qualification_evidence_status": item["qualification_evidence_status"],
            }, job, LABELS["preferences"])
            item["provider_group"] = mapped["recommendation_group"]
            item["hard_constraint_status"] = mapped["hard_constraint_status"]
            item["recommendation_policy_version"] = mapped["recommendation_policy_version"]
        items = profile["results"]
        profile["product_group_exact_agreement"] = round(sum(item["manual_group"] == item["provider_group"] for item in items) / len(items), 3)
        expected = [item for item in items if item["manual_career_relevance"] in {"high", "medium"}]
        profile["raw_decision_exact_agreement"] = round(sum(item["expected_raw_decision_from_career_label"] == item["raw_jev_decision"] for item in items) / len(items), 3)
        profile.update(_metrics(items))
        if profile_id == "no_cv":
            profile["qualification_overconfidence_count"] = sum(item["qualification_evidence_status"] != "unknown" for item in items)
            profile["high_career_cases_demoted_by_missing_cv"] = [
                item["key"] for item in items if item["manual_career_relevance"] == "high"
                and item["qualification_evidence_status"] == "unknown"
                and item["provider_group"] not in {"priority", "worth_exploring"}
                and item["hard_constraint_status"] != "conflict"
            ]
        else:
            profile["qualification_overconfidence_count"] = sum(
                item["manual_qualification_alignment"] == "gaps" and (item["qualification_alignment"] or 0) >= 75
                for item in items
            )
        profile["recommendation_group_distribution"] = {
            group: sum(item["provider_group"] == group for item in items)
            for group in ("priority", "worth_exploring", "adjacent", "needs_review", "not_relevant")
        }
        profile["raw_decision_distribution"] = {
            decision: sum(item["raw_jev_decision"] == decision for item in items)
            for decision in ("strong", "possible", "not_relevant", "insufficient_evidence", "needs_review")
        }
        profile["errors"] = []
        profile["deepseek_provider_calls"] = 0
        profile["explanations_disabled_for_jev_only_experiment"] = True

    after = usage()
    report["policy_reprocessing"] = "No provider calls; stored Jev responses and scores were re-grouped using " + RECOMMENDATION_POLICY_VERSION
    report["cumulative_usage_before_sprint"] = BASELINE
    report["provider_usage_after_sprint"] = after
    report["sprint_attempt_delta"] = {key: int(after.get(key, 0)) - value for key, value in BASELINE.items()}
    report["cumulative_attempts"] = {
        "jev_request_attempts": report["sprint_attempt_delta"]["jev_evaluations"],
        "unique_successfully_persisted_job_profile_evaluations": sum(profile["unique_jev_evaluations"] for profile in report["profiles"]),
        "rejected_responses_retried_once_after_decoder_fix": 29,
    }
    report["total_cost_delta_usd"] = round(float(after.get("estimated_cost_usd", 0)) - 0.05851721, 8)
    report["cost_basis"] = "Jev official $0.042/M input tokens; output is free. Peak token-based estimate, not an invoice."
    report["recommendation_policy_version"] = RECOMMENDATION_POLICY_VERSION
    RESULTS_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({
        "policy": RECOMMENDATION_POLICY_VERSION,
        "profiles": [{key: value for key, value in profile.items() if key not in {"results", "database", "errors"}} for profile in report["profiles"]],
        "attempts": report["cumulative_attempts"],
        "cost_delta_usd": report["total_cost_delta_usd"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
