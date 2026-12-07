from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from datetime import datetime, timedelta
from io import BytesIO
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import FastAPI, File, HTTPException, UploadFile, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import ValidationError
from pypdf import PdfReader

from config import ROOT, settings
from db import connect, init_db, json_load
from models import CVTextUpdate, JobExplanation, JobStatusUpdate, Preferences, SourceInput, SourceUpdate
from scheduler import daily_scheduler_loop
from services.identity import relative_freshness, validate_public_url
from services.discovery import _individual_job_url
from services.location import location_from_verified_description
from services.matching import evaluation_fingerprint, explanation_fingerprint, invalidate_cv_cache, sanitize_cv
from services.sync import CURRENT_PROGRESS, SYNC_LOCK, discover_now, explain_saved_job, load_preferences, now_iso, now_utc, refresh

app = FastAPI(title="TinyJobRadar", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Content-Type"],
)

_scheduler_task: asyncio.Task | None = None
_sync_task: asyncio.Task | None = None
_sync_result: dict | None = None
_task_id: str | None = None


@app.on_event("startup")
async def startup():
    global _scheduler_task
    init_db()
    _scheduler_task = asyncio.create_task(daily_scheduler_loop())


@app.on_event("shutdown")
async def shutdown():
    if _scheduler_task:
        _scheduler_task.cancel()
        try:
            await _scheduler_task
        except asyncio.CancelledError:
            pass


@app.get("/api/health")
def health():
    return {"ok": True, "provider_keys": {
        "tinyfish": bool(settings.tinyfish_api_key),
        "jev": bool(settings.jev_api_key),
        "deepseek": bool(settings.deepseek_api_key),
    }}


@app.get("/api/sources")
def list_sources():
    with connect() as conn:
        rows = conn.execute("SELECT * FROM sources ORDER BY name COLLATE NOCASE").fetchall()
    return [dict(row) | {"enabled": bool(row["enabled"])} for row in rows]


@app.post("/api/sources", status_code=201)
def add_source(body: SourceInput):
    try:
        canonical = validate_public_url(body.url)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    timestamp = now_iso()
    source_id = str(uuid.uuid4())
    try:
        with connect() as conn:
            conn.execute("INSERT INTO sources(id,name,url,source_type,enabled,country_scope,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)", (source_id, body.name.strip(), canonical, body.source_type, int(body.enabled), body.country_scope, timestamp, timestamp))
    except Exception as exc:
        raise HTTPException(409, "A source with this URL is already on your watchlist") from exc
    with connect() as conn:
        row = conn.execute("SELECT * FROM sources WHERE id=?", (source_id,)).fetchone()
    return dict(row) | {"enabled": bool(row["enabled"])}


@app.put("/api/sources/{source_id}")
def update_source(source_id: str, body: SourceUpdate):
    with connect() as conn:
        row = conn.execute("SELECT * FROM sources WHERE id=?", (source_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Source not found")
    values = body.model_dump(exclude_unset=True)
    if "url" in values and values["url"]:
        try:
            values["url"] = validate_public_url(values["url"])
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    fields = {key: value for key, value in values.items() if value is not None or key == "country_scope"}
    if not fields:
        return dict(row) | {"enabled": bool(row["enabled"])}
    fields["updated_at"] = now_iso()
    assignments = ",".join(f"{key}=?" for key in fields)
    params = [int(value) if key == "enabled" else value for key, value in fields.items()]
    try:
        with connect() as conn:
            conn.execute(f"UPDATE sources SET {assignments} WHERE id=?", [*params, source_id])
    except Exception as exc:
        raise HTTPException(409, "A source with this URL is already on your watchlist") from exc
    with connect() as conn:
        updated = conn.execute("SELECT * FROM sources WHERE id=?", (source_id,)).fetchone()
    return dict(updated) | {"enabled": bool(updated["enabled"])}


@app.delete("/api/sources/{source_id}", status_code=204)
def delete_source(source_id: str):
    with connect() as conn:
        cur = conn.execute("DELETE FROM sources WHERE id=?", (source_id,))
        if cur.rowcount == 0:
            raise HTTPException(404, "Source not found")
    return Response(status_code=204)


@app.post("/api/sources/{source_id}/refresh", status_code=202)
async def refresh_source(source_id: str):
    with connect() as conn:
        exists = conn.execute("SELECT 1 FROM sources WHERE id=? AND enabled=1", (source_id,)).fetchone()
    if not exists:
        raise HTTPException(404, "Enabled source not found")
    return await _start_sync(source_id, force_recheck=True)


@app.get("/api/preferences")
def get_preferences():
    return load_preferences()


@app.put("/api/preferences")
def update_preferences(body: Preferences):
    timestamp = now_iso()
    payload = body.model_dump()
    with connect() as conn:
        conn.execute("INSERT OR REPLACE INTO preferences(id,data_json,updated_at) VALUES(1,?,?)", (json.dumps(payload, ensure_ascii=False), timestamp))
    return payload


@app.post("/api/sync", status_code=202)
async def start_sync():
    return await _start_sync(None)


@app.post("/api/discover", status_code=202)
async def start_discover():
    return await _start_sync(None, discover_mode=True)


@app.post("/api/matching/refresh", status_code=202)
async def refresh_matching():
    """Reevaluate saved verified jobs after profile changes without rediscovery or detail fetches."""
    return await _start_sync(None, evaluation_only=True)


async def _start_sync(source_id: str | None, *, force_recheck: bool = False, evaluation_only: bool = False, discover_mode: bool = False) -> dict:
    global _sync_task, _sync_result, _task_id
    if SYNC_LOCK.locked() or (_sync_task and not _sync_task.done()):
        raise HTTPException(409, "A refresh is already running")
    _task_id = str(uuid.uuid4())
    _sync_result = None
    task_id = _task_id

    async def run():
        global _sync_result
        try:
            _sync_result = await discover_now() if discover_mode else await refresh(source_id=source_id, force_recheck=force_recheck, evaluation_only=evaluation_only)
        except Exception as exc:
            _sync_result = {"status": "failed", "errors": [exc.__class__.__name__]}

    _sync_task = asyncio.create_task(run())
    return {"task_id": task_id, "status": "running"}


def _latest_sync_start() -> str | None:
    with connect() as conn:
        row = conn.execute("SELECT started_at FROM sync_runs WHERE status IN ('success','partial') ORDER BY started_at DESC LIMIT 1").fetchone()
    return row["started_at"] if row else None


def _current_matching_profile() -> tuple[dict, str | None]:
    with connect() as conn:
        row = conn.execute("SELECT sanitized_text,consented FROM cv_profile WHERE id=1").fetchone()
    cv_text = row["sanitized_text"] if row and row["consented"] and row["sanitized_text"].strip() else None
    return load_preferences(), cv_text


def _job_payload(row, latest_start: str | None, include_description: bool = False, profile: tuple[dict, str | None] | None = None) -> dict:
    job = dict(row)
    preferences, cv_text = profile or _current_matching_profile()
    with connect() as conn:
        evaluation = conn.execute("SELECT e.fingerprint,e.result_json FROM job_evaluations je JOIN evaluations e ON e.fingerprint=je.fingerprint WHERE je.job_id=?", (job["id"],)).fetchone()
        explanation = conn.execute("SELECT e.fingerprint,e.evaluation_fingerprint,e.result_json FROM job_explanations je JOIN explanations e ON e.fingerprint=je.fingerprint WHERE je.job_id=?", (job["id"],)).fetchone()
        source_rows = conn.execute("SELECT s.id,s.name,s.url,s.source_type FROM job_sources js JOIN sources s ON s.id=js.source_id WHERE js.job_id=? ORDER BY s.name", (job["id"],)).fetchall()
    job["saved"] = bool(job["saved"])
    job["applied"] = bool(job["applied"])
    current_eval_fp = evaluation_fingerprint(job, preferences, cv_text) if job.get("description") else None
    evaluation_value = json_load(evaluation["result_json"], None) if evaluation and evaluation["fingerprint"] == current_eval_fp else None
    job["evaluation"] = evaluation_value
    explanation_value = json_load(explanation["result_json"], None) if explanation else None
    current_explanation_fp = explanation_fingerprint(job, evaluation_value, cv_text, preferences) if evaluation_value else None
    if not explanation or explanation["fingerprint"] != current_explanation_fp or explanation["evaluation_fingerprint"] != current_eval_fp:
        explanation_value = None
    # Only return current-profile, current-fingerprint, source-grounded output.
    if explanation_value:
        try:
            explanation_value = JobExplanation.model_validate(explanation_value).model_dump()
        except (ValidationError, TypeError):
            explanation_value = None
    job["explanation"] = explanation_value
    job["evaluation_pending"] = bool(job.get("description") and evaluation_value is None)
    job["sources"] = [dict(source) for source in source_rows]
    job["discovery_state"] = "new_since_last_refresh" if latest_start and job["first_seen_at"] >= latest_start else "existing"
    job["freshness"] = relative_freshness(job.get("posted_at"), now_utc(), settings.max_posting_age_days)
    # Display recovered header metadata without changing stored facts or cache fingerprints.
    if not job.get("location"):
        job["location"] = location_from_verified_description(job.get("description"))
    if not include_description:
        job.pop("description", None)
    return job


@app.get("/api/jobs")
def list_jobs(tab: str = "all", sort: str = "posted", q: str = ""):
    latest_start = _latest_sync_start()
    clauses = []
    params: list = []
    if tab == "saved":
        clauses.append("j.saved=1")
    elif tab == "applied":
        clauses.append("j.applied=1")
    elif tab == "new":
        clauses.append("j.first_seen_at>=?")
        params.append(latest_start or (now_utc() - timedelta(days=1)).isoformat())
    if tab not in {"saved", "applied"}:
        clauses.append("j.dismissed=0")
    current_evaluation_filter = tab in {"for_you", "worth_exploring"}
    if q.strip():
        clauses.append("(j.title LIKE ? OR j.company LIKE ? OR j.location LIKE ?)")
        term = f"%{q.strip()}%"
        params.extend([term, term, term])
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    order = "COALESCE(j.posted_at,'0000-00-00') DESC,j.first_seen_at DESC"
    with connect() as conn:
        rows = conn.execute(f"SELECT j.* FROM jobs j LEFT JOIN job_evaluations je ON je.job_id=j.id LEFT JOIN evaluations e ON e.fingerprint=je.fingerprint{where} ORDER BY {order} LIMIT 500", params).fetchall()
    profile = _current_matching_profile()
    payloads = [_job_payload(row, latest_start, profile=profile) for row in rows]
    if current_evaluation_filter:
        wanted = {"priority", "worth_exploring"} if tab == "for_you" else {"worth_exploring"}
        payloads = [
            job for job in payloads
            if (job.get("evaluation") or {}).get("recommendation_group") in wanted
            and (job.get("lifecycle_status") or "").casefold() not in {"closed", "expired"}
            and _individual_job_url(job.get("job_url") or "", job.get("title") or "")
        ]
    if sort == "fit":
        order = {"apply": 0, "consider": 1, "needs_review": 2, "skip": 3}
        payloads.sort(key=lambda job: job.get("posted_at") or job.get("first_seen_at") or "", reverse=True)
        payloads.sort(key=lambda job: int((job.get("evaluation") or {}).get("qualification_alignment") or 0), reverse=True)
        payloads.sort(key=lambda job: int((job.get("evaluation") or {}).get("responsibility_alignment", (job.get("evaluation") or {}).get("career_alignment")) or 0), reverse=True)
        payloads.sort(key=lambda job: order.get((job.get("evaluation") or {}).get("application_recommendation"), 4))
    return payloads


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    with connect() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Job not found")
        history = conn.execute("SELECT posted_at,posted_at_raw,evidence_source,confidence,observed_at,event_type FROM job_publication_history WHERE job_id=? ORDER BY observed_at", (job_id,)).fetchall()
    value = _job_payload(row, _latest_sync_start(), include_description=True, profile=_current_matching_profile())
    value["publication_history"] = [dict(item) for item in history]
    return value


@app.post("/api/jobs/{job_id}/explanation")
async def generate_job_explanation(job_id: str):
    try:
        summary = await explain_saved_job(job_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc
    with connect() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Job not found")
    payload = _job_payload(row, _latest_sync_start(), include_description=True, profile=_current_matching_profile())
    if (payload.get("explanation") or {}).get("fallback") and summary.get("errors"):
        payload["explanation_error"] = summary["errors"][-1]
    return payload


@app.put("/api/jobs/{job_id}/status")
def update_job_status(job_id: str, body: JobStatusUpdate):
    fields = body.model_dump(exclude_unset=True)
    if not fields:
        raise HTTPException(422, "Provide saved or applied")
    with connect() as conn:
        if not conn.execute("SELECT 1 FROM jobs WHERE id=?", (job_id,)).fetchone():
            raise HTTPException(404, "Job not found")
        values = {key: int(value) for key, value in fields.items() if value is not None}
        assignments = ",".join(f"{key}=?" for key in values)
        conn.execute(f"UPDATE jobs SET {assignments} WHERE id=?", [*values.values(), job_id])
        row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    return _job_payload(row, _latest_sync_start(), profile=_current_matching_profile())


@app.delete("/api/jobs/{job_id}", status_code=204)
def delete_job(job_id: str):
    with connect() as conn:
        job = conn.execute("SELECT job_url FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not job:
            raise HTTPException(404, "Job not found")
        from services.identity import canonicalize_url

        urls = {job["job_url"]}
        urls.update(row[0] for row in conn.execute("SELECT url FROM job_aliases WHERE job_id=?", (job_id,)))
        canonicals = {canonicalize_url(url) for url in urls}
        conn.executemany("DELETE FROM candidates WHERE canonical_url=?", ((url,) for url in canonicals))
        conn.execute("DELETE FROM jobs WHERE id=?", (job_id,))
        orphaned = [row[0] for row in conn.execute("SELECT fingerprint FROM evaluations WHERE fingerprint NOT IN (SELECT fingerprint FROM job_evaluations)")]
        for fingerprint in orphaned:
            explanation_fingerprints = [row[0] for row in conn.execute("SELECT fingerprint FROM explanations WHERE evaluation_fingerprint=?", (fingerprint,))]
            conn.executemany("DELETE FROM explanation_retry_state WHERE fingerprint=?", ((value,) for value in explanation_fingerprints))
            conn.execute("DELETE FROM explanations WHERE evaluation_fingerprint=?", (fingerprint,))
            conn.execute("DELETE FROM evaluations WHERE fingerprint=?", (fingerprint,))


@app.get("/api/cv")
def get_cv():
    with connect() as conn:
        row = conn.execute("SELECT extracted_text,reviewed_text,consented,updated_at FROM cv_profile WHERE id=1").fetchone()
    if not row:
        return {"exists": False, "text": "", "consented": False}
    return {"exists": True, "text": row["reviewed_text"] or row["extracted_text"], "consented": bool(row["consented"]), "updated_at": row["updated_at"]}


@app.post("/api/cv/upload")
async def upload_cv(file: UploadFile = File(...)):
    if file.content_type != "application/pdf" and not (file.filename or "").lower().endswith(".pdf"):
        raise HTTPException(415, "Upload a text-based PDF CV")
    data = await file.read(10 * 1024 * 1024 + 1)
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(413, "CV PDF must be 10 MB or smaller")
    try:
        reader = PdfReader(BytesIO(data), strict=True)
        if reader.is_encrypted:
            raise HTTPException(422, "Encrypted PDFs are not supported")
        if len(reader.pages) > 60:
            raise HTTPException(413, "CV PDF must contain 60 pages or fewer")
        extracted = "\n\n".join(page.extract_text() or "" for page in reader.pages).strip()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(422, "Could not read this PDF. Please use a text-based PDF CV.") from exc
    if not extracted:
        raise HTTPException(422, "No selectable text was found in this PDF")
    private_dir = ROOT / "runtime" / "private"
    private_dir.mkdir(parents=True, exist_ok=True)
    path = private_dir / "cv.pdf"
    path.write_bytes(data)
    timestamp = now_iso()
    with connect() as conn:
        previous = conn.execute("SELECT sanitized_text FROM cv_profile WHERE id=1").fetchone()
        invalidate_cv_cache(conn, previous["sanitized_text"] if previous else None)
        conn.execute("INSERT OR REPLACE INTO cv_profile(id,file_path,extracted_text,reviewed_text,sanitized_text,consented,fingerprint,updated_at) VALUES(1,?,?,?,?,0,NULL,?)", (str(path), extracted[:30000], "", "", timestamp))
    return {"exists": True, "text": extracted[:30000], "consented": False, "message": "Review and remove personal details before enabling external AI evaluation."}


@app.put("/api/cv")
def update_cv_text(body: CVTextUpdate):
    reviewed = body.text.strip()
    if not reviewed:
        raise HTTPException(422, "CV text cannot be empty")
    sanitized = sanitize_cv(reviewed)
    timestamp = now_iso()
    with connect() as conn:
        previous = conn.execute("SELECT sanitized_text FROM cv_profile WHERE id=1").fetchone()
        invalidate_cv_cache(conn, previous["sanitized_text"] if previous else None)
        conn.execute("INSERT INTO cv_profile(id,extracted_text,reviewed_text,sanitized_text,consented,fingerprint,updated_at) VALUES(1,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET reviewed_text=excluded.reviewed_text,sanitized_text=excluded.sanitized_text,consented=excluded.consented,fingerprint=excluded.fingerprint,updated_at=excluded.updated_at", (reviewed, reviewed, sanitized, int(body.consented), hashlib.sha256(sanitized.encode()).hexdigest(), timestamp))
    return {"exists": True, "text": reviewed, "consented": body.consented, "personal_data_removed": sanitized != reviewed}


@app.delete("/api/cv", status_code=204)
def delete_cv():
    private_file = ROOT / "runtime" / "private" / "cv.pdf"
    if private_file.exists():
        private_file.unlink()
    with connect() as conn:
        previous = conn.execute("SELECT sanitized_text FROM cv_profile WHERE id=1").fetchone()
        invalidate_cv_cache(conn, previous["sanitized_text"] if previous else None)
        conn.execute("DELETE FROM cv_profile WHERE id=1")
    return Response(status_code=204)


@app.get("/api/schedule")
def get_schedule():
    prefs = load_preferences()
    zone_name = prefs.get("timezone") or settings.timezone
    try:
        zone = ZoneInfo(zone_name)
    except ZoneInfoNotFoundError:
        zone = ZoneInfo("Asia/Ho_Chi_Minh")
        zone_name = "Asia/Ho_Chi_Minh"
    local_now = datetime.now(zone)
    hour, minute = map(int, prefs.get("daily_refresh_time", "08:00").split(":"))
    next_at = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    with connect() as conn:
        last_run = conn.execute("SELECT status,started_at FROM sync_runs WHERE trigger_type='scheduled' ORDER BY started_at DESC LIMIT 1").fetchone()
    completed_today = False
    if last_run and last_run["status"] in {"success", "partial"}:
        completed_today = datetime.fromisoformat(last_run["started_at"]).astimezone(zone).date() == local_now.date()
    if next_at <= local_now and completed_today:
        next_at += timedelta(days=1)
    elif next_at <= local_now:
        next_at = local_now
    return {"enabled": prefs.get("daily_refresh_enabled", False), "time": prefs.get("daily_refresh_time", "08:00"), "timezone": zone_name, "next_at": next_at.isoformat(), "host_must_be_running": True, "last_status": last_run["status"] if last_run else None, "last_refresh_at": last_run["started_at"] if last_run else None}


@app.get("/api/sync/status")
def sync_status():
    result = _sync_result
    if result is None:
        with connect() as conn:
            row = conn.execute("SELECT summary_json FROM sync_runs ORDER BY started_at DESC LIMIT 1").fetchone()
        if row and json_load(row["summary_json"], {}).get("status") != "running":
            result = json_load(row["summary_json"], {})
    return {"active": bool(_sync_task and not _sync_task.done()), "task_id": _task_id, "progress": CURRENT_PROGRESS, "result": result}


@app.get("/api/sync/history")
def sync_history(limit: int = 20):
    with connect() as conn:
        rows = conn.execute("SELECT id,status,started_at,ended_at,summary_json,trigger_type FROM sync_runs ORDER BY started_at DESC LIMIT ?", (max(1, min(limit, 100)),)).fetchall()
    return [{"id": row["id"], "status": row["status"], "started_at": row["started_at"], "ended_at": row["ended_at"], "trigger_type": row["trigger_type"], "summary": json_load(row["summary_json"], {})} for row in rows]
