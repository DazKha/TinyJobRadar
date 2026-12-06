#!/usr/bin/env python3
"""Re-parse stored TinyFetch evidence in the isolated registry without network calls."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT_PATH = ROOT / "evaluation" / "tinyfish_acquisition_benchmark.json"
SOURCE_IDS = {"zalo", "fpt_software", "kms", "tma", "elca_vietnam", "vietnamworks"}
FOREIGN_LOCATION_TERMS = (
    "mexico", "jalisco", "guadalajara", "united states", "usa", "canada", "united kingdom", "uk",
    "germany", "spain", "france", "india", "indonesia", "philippines", "singapore", "thailand",
    "malaysia", "poland", "colombia", "brazil", "australia", "ireland", "japan", "china", "taiwan",
)
sys.path.insert(0, str(ROOT / "backend"))

from db import connect  # noqa: E402
from services.sync import _extract_job, _is_generic_posting_title, _persist_job  # noqa: E402
from validation_budget import usage  # noqa: E402


def _outside_vietnam(location: str | None) -> bool:
    folded = (location or "").casefold()
    return any(term in folded for term in FOREIGN_LOCATION_TERMS)


def reconcile(report_path: Path = REPORT_PATH) -> dict:
    before_usage = usage()
    report = json.loads(report_path.read_text())
    prior_changes = {
        row["job_id"]: row
        for row in report.get("local_evidence_reconciliation", {}).get("changes", [])
    }
    with connect() as conn:
        enabled = {row["id"] for row in conn.execute("SELECT id FROM sources WHERE enabled=1")}
        jobs = [dict(row) for row in conn.execute(
            "SELECT j.* FROM jobs j ORDER BY j.id"
        )]
    if enabled != SOURCE_IDS:
        raise RuntimeError("Reconciliation is restricted to the isolated six-source TinyFish registry")

    changes = []
    for row in jobs:
        with connect() as conn:
            source_rows = [dict(value) for value in conn.execute(
                "SELECT s.id,s.name,s.source_type,s.url FROM job_sources js JOIN sources s ON s.id=js.source_id WHERE js.job_id=? ORDER BY s.id",
                (row["id"],),
            )]
            candidate_row = conn.execute("SELECT * FROM candidates WHERE canonical_url=?", (row["job_url"],)).fetchone()
        if not source_rows or not candidate_row:
            continue
        candidate = dict(candidate_row)
        candidate["source_ids"] = [source["id"] for source in source_rows]
        candidate["canonical_url"] = row["job_url"]
        candidate["original_url"] = candidate.get("original_url") or row["job_url"]
        prior = prior_changes.get(row["id"], {})
        title_before = prior.get("title_before", row["title"])
        posted_at_before = prior.get("posted_at_before", row["posted_at"])
        observed = datetime.now(timezone.utc)
        try:
            details = _extract_job({
                "url": row["job_url"],
                "final_url": row["job_url"],
                "title": title_before if _is_generic_posting_title(title_before, source_rows) else row["title"],
                "text": row["description"],
                "published_date": row.get("page_metadata_published_date"),
            }, candidate, source_rows, observed)
            if title_before and not _is_generic_posting_title(title_before, source_rows):
                details["title"] = title_before
            job_id, classification, _is_new = _persist_job(details, candidate, observed)
            if job_id != row["id"]:
                raise RuntimeError("Local evidence reconciliation changed a verified vacancy identity")
            changes.append({
                "job_id": row["id"],
                "source_ids": candidate["source_ids"],
                "title_before": title_before,
                "title_after": details["title"],
                "title_changed": title_before != details["title"],
                "posted_at_before": posted_at_before,
                "posted_at_after": details.get("posted_at").isoformat() if details.get("posted_at") else None,
                "posted_at_source": details.get("posted_at_source"),
                "classification": classification,
            })
        except Exception as exc:
            changes.append({
                "job_id": row["id"], "source_ids": candidate["source_ids"],
                "title_before": title_before, "error": f"{type(exc).__name__}: {str(exc)[:240]}",
            })

    with connect() as conn:
        current_rows = [dict(row) for row in conn.execute("SELECT * FROM jobs ORDER BY id")]
        agent_row = conn.execute(
            "SELECT summary_json FROM sync_runs WHERE trigger_type='tinyfish_tinyagent_experiment' ORDER BY started_at DESC LIMIT 1"
        ).fetchone()
    by_id = {row["id"]: row for row in current_rows}
    acquisition = report["acquisition_totals"]
    normalized_records = []
    for record in acquisition["unique_verified_jobs"]:
        row = by_id.get(record["job_id"])
        if not row:
            raise RuntimeError(f"Acquired job disappeared during local normalization: {record['job_id']}")
        try:
            evidence = json.loads(row["date_evidence_json"] or "[]")
        except (TypeError, json.JSONDecodeError):
            evidence = []
        record.update({
            "url": row["job_url"], "title": row["title"], "company": row["company"],
            "location": row["location"], "jd_characters": len(row["description"] or ""),
            "posted_at": row["posted_at"], "posted_at_raw": row["posted_at_raw"],
            "posted_at_source": row["posted_at_source"], "posted_at_confidence": row["posted_at_confidence"],
            "posted_at_observed_at": row["posted_at_observed_at"], "date_evidence": evidence,
            "tinyfetch_page_published_date": row["page_metadata_published_date"],
            "location_scope": "outside_vietnam" if _outside_vietnam(row["location"]) else "vietnam_or_unspecified",
        })
        normalized_records.append(record)
    acquisition["unique_verified_jobs"] = normalized_records
    acquisition["verified_publication_dates"] = sum(bool(row.get("posted_at") and row.get("posted_at_source")) for row in normalized_records)
    acquisition["publication_date_coverage"] = round(acquisition["verified_publication_dates"] / len(normalized_records), 3) if normalized_records else None
    acquisition["out_of_vietnam_scope_verified_vacancies"] = [
        {"job_id": row["job_id"], "url": row["url"], "title": row["title"], "company": row["company"], "location": row["location"]}
        for row in normalized_records if row["location_scope"] == "outside_vietnam"
    ]
    acquisition["vietnam_or_unspecified_verified_vacancies"] = sum(row["location_scope"] == "vietnam_or_unspecified" for row in normalized_records)
    acquisition["potentially_relevant_verified_vacancies_pending_jev"] = [
        {key: row[key] for key in ("job_id", "url", "title", "company", "location", "source_id", "potential_relevance_terms")}
        for row in normalized_records
        if row.get("potential_relevance_terms") and row["location_scope"] != "outside_vietnam"
    ]
    if agent_row:
        agent_summary = json.loads(agent_row["summary_json"])
        report["tinyagent_scope"].update({
            "status": agent_summary.get("tinyagent_status"),
            "actual_steps": agent_summary.get("tinyagent_steps"),
            "reported_step_cost_usd": round(agent_summary["tinyagent_steps"] * report["provider_usage"]["tinyagent_usd_per_step"], 6)
            if isinstance(agent_summary.get("tinyagent_steps"), int) else None,
            "run_id": agent_summary.get("tinyagent_run_id"),
        })
        fpt_state = next(row for row in report["sources"] if row["id"] == "fpt_software")["methods"]["tinyagent_then_tinyfetch"]
        fpt_state["status"] = agent_summary.get("tinyagent_status", fpt_state["status"])
        fpt_state["tinyagent_steps"] = agent_summary.get("tinyagent_steps")
        fpt_state["tinyagent_run_id"] = agent_summary.get("tinyagent_run_id")

    after_usage = usage()
    if before_usage != after_usage:
        raise RuntimeError("Local TinyFetch evidence normalization unexpectedly changed provider usage")
    report["local_evidence_reconciliation"] = {
        "network_calls": 0,
        "jobs_reparsed_from_stored_tinyfetch_text": len(changes),
        "title_changes": sum(bool(row.get("title_changed")) for row in changes),
        "date_values_recovered": sum(bool(row.get("posted_at_after")) and not row.get("posted_at_before") for row in changes),
        "changes": changes,
        "note": "Titles and publication dates were normalized from previously stored TinyFetch page text and candidate snippets; no page was fetched again.",
    }
    temp = report_path.with_suffix(".tmp")
    temp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    temp.replace(report_path)
    return report["local_evidence_reconciliation"]


if __name__ == "__main__":
    print(json.dumps(reconcile(), ensure_ascii=False, indent=2))
