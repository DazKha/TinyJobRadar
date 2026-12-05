"""Run the real explanation pipeline against a safe copy of the Bosch live DB.

No source discovery or Jev calls are made here. The current cumulative provider
ledger and dollar guard remain in force for DeepSeek explanations.
"""
from __future__ import annotations

import asyncio
import json
import shutil
import sqlite3
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from config import settings  # noqa: E402
from db import connect, init_db, json_load  # noqa: E402
from services.evidence import build_evidence_registry, claim_sources_are_sufficient  # noqa: E402
from services.matching import explanation_fingerprint  # noqa: E402
from services.sync import _evaluate_and_explain, _load_cv  # noqa: E402
from validation_budget import remaining, usage as budget_usage  # noqa: E402
from providers.deepseek import DeepSeekClient  # noqa: E402
import services.sync as sync_module  # noqa: E402


SOURCE_DB = ROOT / "runtime" / "acquisition_smartrecruiters.sqlite3"
REPORT = ROOT / "evaluation" / "live_matching_evidence.json"


def summary_template() -> dict:
    return {
        "jev_cache_hits": 0,
        "deepseek_cache_hits": 0,
        "deepseek_fallback_cache_hits": 0,
        "evaluation_failures": 0,
        "explanation_failures": 0,
        "explanation_fallbacks": 0,
        "explanation_deferred": 0,
        "deepseek_explanations": 0,
        "deepseek_input_tokens": 0,
        "deepseek_output_tokens": 0,
        "errors": [],
        "_jev_call_fingerprints": [],
        "_deepseek_call_fingerprints": [],
    }


def claims(value: dict):
    yield value["summary"]
    yield from value.get("strengths", [])
    yield from value.get("gaps", [])
    yield value["recommendation"]


def main() -> None:
    if not SOURCE_DB.exists():
        raise SystemExit(f"Missing live Bosch database: {SOURCE_DB}")
    if not settings.deepseek_api_key:
        raise SystemExit("DeepSeek live validation is blocked: DEEPSEEK_API_KEY is not configured")
    if remaining("deepseek_explanations") < 4:
        raise SystemExit("DeepSeek live validation is blocked: fewer than four explanation attempts remain in the approved cumulative ledger")
    if not REPORT.parent.exists():
        raise SystemExit("Missing evaluation output directory")

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    isolated_db = ROOT / "runtime" / f"matching_evidence_sprint_{stamp}_{uuid.uuid4().hex[:6]}.sqlite3"
    shutil.copy2(SOURCE_DB, isolated_db)
    settings.database_path = isolated_db
    init_db()
    settings.live_validation_mode = True
    settings.deepseek_model = "deepseek-flash"

    with connect() as conn:
        preference_row = conn.execute("SELECT data_json FROM preferences WHERE id=1").fetchone()
        preferences = json_load(preference_row["data_json"], {})
        candidates = conn.execute(
            "SELECT j.id,j.title,j.job_url,e.result_json FROM jobs j "
            "JOIN job_evaluations je ON je.job_id=j.id JOIN evaluations e ON e.fingerprint=je.fingerprint "
            "WHERE json_extract(e.result_json,'$.decision') IN ('strong','possible') "
            "ORDER BY CASE WHEN json_extract(e.result_json,'$.decision')='strong' THEN 0 ELSE 1 END,j.title"
        ).fetchall()
        if len(candidates) < 2:
            raise SystemExit(f"Expected multiple cached Jev recommendations, found {len(candidates)}")
        job_ids = {row["id"] for row in candidates[:4]}

    before = budget_usage()
    before_fp = {row["fingerprint"] for row in _explanation_rows()}
    cv_text = _load_cv()
    diagnostics: list[dict] = []
    if cv_text is None:
        class CapturingDeepSeek(DeepSeekClient):
            async def explain(self, job, preferences, evaluation, cv_text):
                try:
                    return await super().explain(job, preferences, evaluation, cv_text)
                except Exception:
                    raw = getattr(self, "last_explanation_diagnostic", {})
                    model_output = raw.get("model_output", {}) if isinstance(raw, dict) else {}
                    if isinstance(model_output, dict):
                        claim_items = [model_output.get("summary"), model_output.get("recommendation")]
                        claim_items.extend(model_output.get("strengths", []) if isinstance(model_output.get("strengths"), list) else [])
                        claim_items.extend(model_output.get("gaps", []) if isinstance(model_output.get("gaps"), list) else [])
                        claims_only = [{"text": item.get("text"), "evidence_ids": item.get("evidence_ids")} for item in claim_items if isinstance(item, dict)]
                    else:
                        claims_only = []
                    diagnostics.append({"job_title": job.get("title"), "error": str(raw.get("evidence_error") or raw.get("schema_error") or "schema rejection")[:280], "claims": claims_only})
                    raise
        sync_module.DeepSeekClient = CapturingDeepSeek
    run_summary = summary_template()
    started = time.perf_counter()
    asyncio.run(_evaluate_and_explain(job_ids, preferences, cv_text, run_summary))
    first_latency_ms = round((time.perf_counter() - started) * 1000, 2)
    after_first = budget_usage()
    first_results = collect_results(job_ids, preferences, cv_text)

    repeat_summary = summary_template()
    repeat_started = time.perf_counter()
    asyncio.run(_evaluate_and_explain(job_ids, preferences, cv_text, repeat_summary))
    repeat_latency_ms = round((time.perf_counter() - repeat_started) * 1000, 2)
    after_repeat = budget_usage()
    final_results = collect_results(job_ids, preferences, cv_text)
    after_fp = {row["fingerprint"] for row in _explanation_rows()}

    report = {
        "run_at": datetime.now(timezone.utc).isoformat(),
        "isolated_database": str(isolated_db.relative_to(ROOT)),
        "source_database": str(SOURCE_DB.relative_to(ROOT)),
        "model": settings.deepseek_model,
        "source_discovery_calls": 0,
        "jev_calls": len(run_summary["_jev_call_fingerprints"]) + len(repeat_summary["_jev_call_fingerprints"]),
        "sample_job_count": len(job_ids),
        "first_pass": {k: v for k, v in run_summary.items() if not k.startswith("_")},
        "repeat_pass": {k: v for k, v in repeat_summary.items() if not k.startswith("_")},
        "first_pass_latency_ms": first_latency_ms,
        "repeat_pass_latency_ms": repeat_latency_ms,
        "first_pass_results": first_results,
        "provider_response_diagnostics": diagnostics,
        "results_after_repeat": final_results,
        "new_explanation_cache_entries": len(after_fp - before_fp),
        "provider_usage_before": before,
        "provider_usage_after_first": after_first,
        "provider_usage_after_repeat": after_repeat,
        "usage_delta": {
            key: after_repeat.get(key, 0) - before.get(key, 0)
            for key in ("deepseek_explanations", "deepseek_input_tokens", "deepseek_output_tokens", "estimated_cost_usd")
        },
        "live_checks": {
            "cv_consent_enabled": cv_text is not None,
            "valid_job_fit_evaluations_reused": run_summary["jev_cache_hits"],
            "unchanged_repeat_jev_calls": len(repeat_summary["_jev_call_fingerprints"]),
            "unchanged_repeat_deepseek_calls": repeat_summary["deepseek_explanations"],
            "all_persisted_citations_exact": all(item["all_references_exact"] for item in final_results),
            "all_persisted_claims_linked": all(item["all_claims_supported"] for item in final_results),
            "new_explanation_schema": all(item["schema_version"] == "deepseek-explanation-evidence-id-v1" or item["fallback"] for item in final_results),
        },
    }
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({
        "report": str(REPORT.relative_to(ROOT)),
        "isolated_database": str(isolated_db.relative_to(ROOT)),
        "jobs": [{"title": item["title"], "decision": item["decision"], "provider": item["provider"], "fallback": item["fallback"], "citation_refs": item["citation_refs"], "unsupported_claims": item["unsupported_claims"]} for item in final_results],
        "first_pass": report["first_pass"],
        "repeat_pass": report["repeat_pass"],
        "usage_delta": report["usage_delta"],
        "latency_ms": {"first": first_latency_ms, "repeat": repeat_latency_ms},
        "live_checks": report["live_checks"],
    }, ensure_ascii=False, indent=2))


def _explanation_rows() -> list[dict]:
    with connect() as conn:
        return [dict(row) for row in conn.execute("SELECT fingerprint FROM explanations")]


def collect_results(job_ids: set[str], preferences: dict, cv_text: str | None) -> list[dict]:
    output = []
    with connect() as conn:
        for job_id in sorted(job_ids):
            row = conn.execute(
                "SELECT j.*,e.result_json AS evaluation_json,x.fingerprint AS explanation_fp,x.result_json AS explanation_json "
                "FROM jobs j JOIN job_evaluations je ON je.job_id=j.id JOIN evaluations e ON e.fingerprint=je.fingerprint "
                "LEFT JOIN job_explanations jx ON jx.job_id=j.id LEFT JOIN explanations x ON x.fingerprint=jx.fingerprint "
                "WHERE j.id=?",
                (job_id,),
            ).fetchone()
            if not row:
                continue
            job = dict(row)
            evaluation = json_load(job.pop("evaluation_json"), {})
            explanation = json_load(job.pop("explanation_json"), None)
            job.pop("explanation_fp", None)
            registry = {item.id: item for item in build_evidence_registry(
                job["description"], cv_text, title=job["title"], metadata=job, preferences=preferences, evaluation=evaluation,
            )}
            citation_refs = 0
            invalid_refs = 0
            unsupported = 0
            all_exact = bool(explanation)
            all_supported = bool(explanation)
            if explanation and isinstance(explanation.get("summary"), dict):
                for claim in claims(explanation):
                    supported_any = False
                    source_quotes = []
                    for citation in claim.get("evidence", []):
                        citation_refs += 1
                        segment = registry.get(citation.get("id"))
                        valid = bool(segment and segment.source == citation.get("source") and segment.text == citation.get("quote"))
                        if citation.get("source") in {"profile", "jev", "preferences", "job"}:
                            valid = bool(segment and segment.source == citation.get("source") and segment.text == citation.get("quote"))
                        if not valid:
                            invalid_refs += 1
                            all_exact = False
                            continue
                        source_quotes.append(citation["quote"])
                    resolved_segments = [registry[citation["id"]] for citation in claim.get("evidence", []) if citation.get("id") in registry]
                    if source_quotes and claim_sources_are_sufficient(claim["text"], resolved_segments, registry):
                        supported_any = True
                    if not supported_any:
                        unsupported += 1
                    if not supported_any:
                        all_supported = False
            else:
                all_exact = False
                all_supported = False
            exp_fp = job.get("explanation_fp")
            output.append({
                "id": job_id,
                "title": job["title"],
                "company": job["company"],
                "job_url": job["job_url"],
                "posted_at": job["posted_at"],
                "decision": evaluation.get("decision"),
                "overall_fit": evaluation.get("overall_fit"),
                "provider": explanation.get("provider") if explanation else None,
                "fallback": bool(explanation and explanation.get("fallback")),
                "schema_version": "deepseek-explanation-evidence-id-v1" if explanation and isinstance(explanation.get("summary"), dict) else "legacy-or-missing",
                "explanation_fingerprint": exp_fp,
                "summary": explanation.get("summary", {}).get("text") if explanation else None,
                "strengths": [item.get("text") for item in explanation.get("strengths", [])] if explanation else [],
                "gaps": [item.get("text") for item in explanation.get("gaps", [])] if explanation else [],
                "recommendation": explanation.get("recommendation", {}).get("text") if explanation else None,
                "evidence": [{"claim": claim.get("text"), "references": claim.get("evidence", [])} for claim in claims(explanation)] if explanation and isinstance(explanation.get("summary"), dict) else [],
                "citation_refs": citation_refs,
                "invalid_refs": invalid_refs,
                "unsupported_claims": unsupported,
                "all_references_exact": all_exact and invalid_refs == 0,
                "all_claims_supported": all_supported and unsupported == 0,
            })
    return output


if __name__ == "__main__":
    main()
