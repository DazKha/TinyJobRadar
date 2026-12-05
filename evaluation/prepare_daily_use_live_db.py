#!/usr/bin/env python3
"""Prepare an isolated mixed-source live DB with verified jobs and Jev cache only."""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from config import settings  # noqa: E402
from db import connect, init_db  # noqa: E402
from services.sync import now_iso  # noqa: E402


def main() -> None:
    output = settings.database_path
    if output.exists():
        raise FileExistsError(f"Refusing to overwrite existing isolated database: {output}")
    benchmark = json.loads((ROOT / "evaluation/daily_matching_benchmark_results.json").read_text())
    no_cv = next(item for item in benchmark["profiles"] if item["profile"] == "no_cv")
    source_path = ROOT / no_cv["database"]
    manifest = json.loads((ROOT / "evaluation/daily_matching_benchmark_labels.json").read_text())
    manifest_by_key = {item["key"]: item for item in manifest["jobs"]}
    seed_keys = [item["key"] for item in no_cv["results"] if manifest_by_key[item["key"]].get("kind") != "controlled_fixture"]
    source = sqlite3.connect(f"file:{source_path}?mode=ro", uri=True)
    source.row_factory = sqlite3.Row
    try:
        jobs = []
        eval_rows = {}
        associations = []
        for key in seed_keys:
            item = manifest_by_key[key]
            job_row = source.execute("SELECT * FROM jobs WHERE job_url=?", (item["url"],)).fetchone()
            if job_row is None:
                wanted = item["url"].split("?", 1)[0].rstrip("/")
                job_row = next((row for row in source.execute("SELECT * FROM jobs") if row["job_url"].split("?", 1)[0].rstrip("/") == wanted), None)
            if job_row is None:
                raise LookupError(f"Benchmark job not found: {key}")
            job = dict(job_row)
            jobs.append(job)
            link = source.execute("SELECT fingerprint FROM job_evaluations WHERE job_id=?", (job["id"],)).fetchone()
            if link:
                evaluation = source.execute("SELECT * FROM evaluations WHERE fingerprint=?", (link["fingerprint"],)).fetchone()
                if evaluation:
                    eval_rows[evaluation["fingerprint"]] = dict(evaluation)
                    associations.append((job["id"], evaluation["fingerprint"], job["last_verified_at"]))
    finally:
        source.close()

    init_db()
    stamp = now_iso()
    sources = [
        ("bosch", "Bosch careers", "https://jobs.smartrecruiters.com/BoschGroup", "company", "smartrecruiters_public_api", "VN", "unchecked", None, None, 0, 0, 1, 0),
        ("dover", "TinyFish careers", "https://app.dover.com/apply/tinyfish", "company", None, None, "unchecked", None, None, 0, 0, 1, 0),
        ("vng", "VNG Careers", "https://career.vng.com.vn/en/job-search", "company", None, None, "unchecked", None, None, 0, 0, 1, 0),
        ("vietnamworks", "VietnamWorks", "https://www.vietnamworks.com/", "job_board", None, None, "unchecked", None, None, 0, 0, 1, 0),
        ("itviec", "ITviec", "https://itviec.com/it-jobs", "job_board", None, None, "blocked", "bot_blocked", "access_restriction", 0, 1, 0, 0),
    ]
    prefs = dict(manifest["preferences"])
    prefs.update({
        "interactive_fallback_enabled": True,
        "daily_refresh_enabled": False,
        "daily_refresh_time": "08:00",
        "timezone": "Asia/Ho_Chi_Minh",
    })
    with connect() as conn:
        for row in sources:
            sid, name, url, kind, method, country, health, last_error, failure, interaction, restricted, retry, complete = row
            conn.execute(
                "INSERT INTO sources(id,name,url,source_type,enabled,health,acquisition_method,country_scope,last_error,failure_category,interaction_required,access_restricted,retry_eligible,coverage_complete,created_at,updated_at) VALUES(?,?,?,?,1,?,?,?,?,?,?,?,?,?,?,?)",
                (sid, name, url, kind, health, method, country, last_error, failure, interaction, restricted, retry, complete, stamp, stamp),
            )
        conn.execute("INSERT INTO preferences(id,data_json,updated_at) VALUES(1,?,?)", (json.dumps(prefs, ensure_ascii=False), stamp))
        for job in jobs:
            columns = [row[1] for row in conn.execute("PRAGMA table_info(jobs)") if row[1] in job]
            conn.execute(f"INSERT INTO jobs({','.join(columns)}) VALUES({','.join('?' for _ in columns)})", [job[column] for column in columns])
        for fingerprint, evaluation in eval_rows.items():
            columns = [row[1] for row in conn.execute("PRAGMA table_info(evaluations)") if row[1] in evaluation]
            conn.execute(f"INSERT INTO evaluations({','.join(columns)}) VALUES({','.join('?' for _ in columns)})", [evaluation[column] for column in columns])
        for job_id, fingerprint, updated in associations:
            conn.execute("INSERT INTO job_evaluations(job_id,fingerprint,updated_at) VALUES(?,?,?)", (job_id, fingerprint, updated))
        for job in jobs:
            company = (job["company"] or "").casefold()
            sid = "bosch" if "bosch" in company else "vng" if "vng" in company else "vietnamworks"
            if sid == "vietnamworks" and "vietnam" not in (job["job_url"] or "").casefold():
                continue
            conn.execute("INSERT OR IGNORE INTO job_sources(job_id,source_id,first_found_at,last_found_at) VALUES(?,?,?,?)", (job["id"], sid, job["first_seen_at"], job["last_seen_at"]))
    print(json.dumps({"database": str(output), "seeded_verified_jobs": len(jobs), "compatible_jev_evaluations": len(eval_rows), "sources": [row[0] for row in sources], "interactive_fallback_enabled": True, "blocked_source_rechecks_automatically": False}, indent=2))


if __name__ == "__main__":
    main()
