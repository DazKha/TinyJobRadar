from datetime import datetime, timezone
import json

import pytest

from services.location import location_from_verified_description
from services.matching import evaluation_fingerprint
from services.sync import _extract_job, _persist_job, now_iso


@pytest.mark.parametrize("title", ["Data Analyst Intern", "Software Engineer Intern (Infrastructure & Platform)"])
def test_geocomply_header_location_recovered_and_evaluation_cache_preserved(isolated_db, title):
    from db import connect
    from main import _job_payload

    description = (f"{title}\nHo Chi Minh, Vietnam\nTechnology – Engineering /\nIntern /\nHybrid\n"
                   "Apply for this job\nAbout GeoComply\n" + "Build engineering tools for analysis and reliability. " * 15)
    url = "https://jobs.lever.co/geocomply/" + title.replace(" ", "-")
    page = {"title": title, "text": description, "url": url}
    candidate = {"title": title, "original_url": url, "canonical_url": url, "source_ids": []}
    sources = [{"name": "GeoComply", "url": "https://geocomply.com", "source_type": "company"}]
    extracted = _extract_job(page, candidate, sources, datetime.now(timezone.utc))
    assert extracted["location"] == "Ho Chi Minh, Vietnam"
    # Simulate already saved records with missing structured metadata.
    extracted["location"] = None
    job_id, _, _ = _persist_job(extracted, candidate, datetime.now(timezone.utc))
    prefs = {"roles": [], "desired_work": "", "location": [], "seniority": [], "employment_type": []}
    stamp = now_iso()
    with connect() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        fingerprint = evaluation_fingerprint(dict(row), prefs, None)
        conn.execute("INSERT INTO evaluations(fingerprint,result_json,model,rubric_version,prompt_version,created_at,cv_fingerprint) VALUES(?,?,?,?,?,?,NULL)", (fingerprint, json.dumps({"decision": "possible"}), "test", "test", "test", stamp))
        conn.execute("INSERT INTO job_evaluations(job_id,fingerprint,updated_at) VALUES(?,?,?)", (job_id, fingerprint, stamp))
        conn.commit()
        result = _job_payload(row, None, profile=(prefs, None))
        assert conn.execute("SELECT location FROM jobs WHERE id=?", (job_id,)).fetchone()[0] is None
    assert result["location"] == "Ho Chi Minh, Vietnam"
    assert result["evaluation"] == {"decision": "possible"}
    assert result["evaluation_pending"] is False
    assert "remote" not in result["location"].lower()


def test_recovery_ignores_other_offices_in_body_and_hybrid_alone():
    assert location_from_verified_description("Engineer\nHybrid\n" + "Company information\n" * 9 + "Ho Chi Minh, Vietnam") is None
    assert location_from_verified_description("Engineer\nHybrid\n") is None
