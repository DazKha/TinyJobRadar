from jobradar.identity import (
    candidate_priority,
    content_fingerprint,
    exact_identity_fingerprint,
    near_duplicate_score,
    normalize_text,
    normalize_url,
)
import asyncio
from datetime import datetime, timezone
import pytest


def test_tracking_variants_canonicalize_but_requisition_parameters_survive():
    assert normalize_url("https://example.com/jobs/42?gh_jid=42&utm_source=x") == (
        "https://example.com/jobs/42?gh_jid=42"
    )
    assert normalize_url("https://example.com/jobs/42?refid=x&position=42") == (
        "https://example.com/jobs/42?position=42"
    )


def test_content_fingerprint_keeps_numbers_and_negations():
    base = "Requirements: 0–1 years Python experience. We do not require Kubernetes."
    material_change = "Requirements: 3–5 years Python experience. We do not require Kubernetes."
    negation_change = "Requirements: 0–1 years Python experience. We require Kubernetes."
    assert content_fingerprint(base) != content_fingerprint(material_change)
    assert content_fingerprint(base) != content_fingerprint(negation_change)
    assert "0–1" in normalize_text(base)
    assert "not require" in normalize_text(base)


def test_exact_identity_requires_employer_title_location_and_content():
    candidate = {
        "company": "Acme, Inc.",
        "title": "Backend Engineer",
        "location": "Ho Chi Minh City, Vietnam",
        "employment_type": "Full time",
        "description": "Build APIs, own reliability, and collaborate with product teams. " * 4,
    }
    same = {**candidate, "company": "ACME"}
    other_location = {**candidate, "location": "Hanoi, Vietnam"}
    assert exact_identity_fingerprint(candidate) == exact_identity_fingerprint(same)
    assert exact_identity_fingerprint(candidate) != exact_identity_fingerprint(other_location)
    assert exact_identity_fingerprint({**candidate, "location": None}) is None


def test_near_duplicate_is_only_a_hint_and_distinct_requisition_ids_exclude_it():
    left = {
        "company": "Acme",
        "title": "Backend Engineer",
        "location": "HCMC, Vietnam",
        "external_namespace": "greenhouse:acme",
        "external_id": "100",
        "description": "Build reliable Python services and APIs for internal teams. " * 8,
    }
    similar = {
        **left,
        "title": "Backend Engineer II",
        "external_id": "101",
        "description": "Build reliable Python services and APIs for internal teams. " * 8,
    }
    assert near_duplicate_score(left, similar) is None
    similar["external_id"] = None
    assert near_duplicate_score({**left, "external_id": None}, similar) is not None


def test_candidate_priority_favors_unseen_and_persisted_unresolved_candidates():
    old = {"job_url": "https://example.com/jobs/old"}
    new = {"job_url": "https://example.com/jobs/new"}
    known = {"https://example.com/jobs/known"}
    assert candidate_priority(new, known, set(), set())[0] == 0
    assert candidate_priority(old, set(), set(), {old["job_url"]})[0] == 1
    assert candidate_priority({"job_url": "https://example.com/jobs/known"}, known, set(), set())[0] == 5


def test_v3_migration_backfills_identity_once_and_preserves_user_state(tmp_path, monkeypatch):
    import app as module

    monkeypatch.setattr(module, "DB", tmp_path / "v2-to-v3.db")
    module.init()
    url = "https://jobs.example.com/jobs/42?gh_jid=42"
    with module.db() as connection:
        connection.execute(
            """INSERT INTO jobs(url,title,company,location,employment_type,posted_at,first_seen,last_seen,
                saved,applied,is_new,description) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            (url, "Backend Engineer", "Acme", "Ho Chi Minh City, Vietnam", "Full time",
             "2026-12-01", "2026-12-01T00:00:00+00:00", "2026-12-02T00:00:00+00:00",
             1, 1, 0, "Build reliable APIs and services. " * 8),
        )
        connection.execute("INSERT INTO provenance(url,source_id) VALUES(?,?)", (url, "source-1"))

    module.init()
    module.init()

    with module.db() as connection:
        job = connection.execute("SELECT * FROM jobs WHERE url=?", (url,)).fetchone()
        aliases = connection.execute("SELECT * FROM job_url_aliases WHERE url=?", (url,)).fetchall()
        identities = connection.execute("SELECT * FROM job_identities WHERE id=?", (job["job_id"],)).fetchall()
        observations = connection.execute(
            "SELECT * FROM job_observations WHERE job_id=? AND run_id='migration-v3'", (job["job_id"],)
        ).fetchall()
        content = connection.execute("SELECT * FROM job_content_cache WHERE url=?", (url,)).fetchone()
    assert job["saved"] == 1 and job["applied"] == 1 and job["is_new"] == 0
    assert job["first_seen"] == "2026-12-01T00:00:00+00:00"
    assert job["job_id"] and len(aliases) == len(identities) == len(observations) == 1
    assert content["normalization_version"] == "jd-normalize-v1"
    assert content["normalized_fingerprint"] == content_fingerprint("Build reliable APIs and services. " * 8)


def test_same_namespaced_requisition_under_new_url_is_one_canonical_job(tmp_path, monkeypatch):
    import app as module

    monkeypatch.setattr(module, "DB", tmp_path / "external-alias.db")
    module.init()
    common = {
        "title": "Backend Engineer",
        "company": "Acme",
        "location": "Ho Chi Minh City, Vietnam",
        "description": "Build production APIs, improve service reliability, and work with product teams. " * 3,
        "external_namespace": "greenhouse:acme",
        "external_id": "req-100",
    }
    first_url = "https://boards.greenhouse.io/acme/jobs/100?utm_source=search"
    second_url = "https://job-boards.greenhouse.io/acme/jobs/100"
    module.store([{**common, "job_url": first_url}], "source-a", "profile", run="run-a")
    module.job_state(module.JobState(url=first_url, saved=True, applied=True, is_new=False))
    valid, added = module.store([{**common, "job_url": second_url}], "source-b", "profile", run="run-b")

    jobs = module.rows("SELECT * FROM jobs")
    aliases = module.rows("SELECT * FROM job_url_aliases ORDER BY url")
    assert (valid, added, len(jobs), len(aliases)) == (1, 0, 1, 2)
    assert jobs[0]["saved"] == 1 and jobs[0]["applied"] == 1 and jobs[0]["is_new"] == 0
    assert {row["job_id"] for row in aliases} == {jobs[0]["job_id"]}


def test_recognized_ats_url_aliases_resolve_cross_source_requisition(tmp_path, monkeypatch):
    import app as module

    monkeypatch.setattr(module, "DB", tmp_path / "greenhouse-url-identity.db")
    module.init()
    detail = {
        "title": "Backend Engineer", "company": "Acme",
        "markdown": "Responsibilities: Build reliable Python APIs and maintain production services. Requirements: Python. " * 3,
    }
    first = module.normalize_fetch(
        detail, "https://boards.greenhouse.io/acme/jobs/100?gh_jid=100",
        {"id": "source-a", "name": "Acme Careers", "kind": "company", "url": "https://careers.acme.example/jobs"},
    )
    second = module.normalize_fetch(
        detail, "https://job-boards.greenhouse.io/acme/jobs/100",
        {"id": "source-b", "name": "Acme Board", "kind": "board", "url": "https://jobs.acme.example/openings"},
    )
    assert (first["external_namespace"], first["external_id"]) == ("greenhouse:acme", "100")
    assert (second["external_namespace"], second["external_id"]) == ("greenhouse:acme", "100")
    module.store([first], "source-a", run="ats-a")
    module.store([second], "source-b", run="ats-b")
    assert len(module.rows("SELECT * FROM jobs")) == 1
    assert len(module.rows("SELECT * FROM job_url_aliases")) == 2
    assert len(module.rows("SELECT * FROM provenance")) >= 2


def test_identical_content_without_requisition_ids_stays_separate_and_is_flagged(tmp_path, monkeypatch):
    import app as module

    monkeypatch.setattr(module, "DB", tmp_path / "exact-and-distinct.db")
    module.init()
    description = "Build Python APIs for internal products and maintain reliable service operations. " * 3
    base = {"title": "Backend Engineer", "company": "Acme", "location": "Hanoi, Vietnam", "description": description}
    module.store([{**base, "job_url": "https://careers.acme.example/jobs/first"}], "source-a", run="exact-a")
    module.store([{**base, "job_url": "https://jobs.acme.example/role/second"}], "source-b", run="exact-b")
    assert len(module.rows("SELECT * FROM jobs")) == 2
    assert len(module.rows("SELECT * FROM potential_duplicates")) == 1

    identified = {**base, "external_namespace": "greenhouse:acme", "external_id": "req-1"}
    module.store([{**identified, "job_url": "https://boards.greenhouse.io/acme/jobs/1"}], "source-c", run="distinct-a")
    module.store([{**identified, "external_id": "req-2", "job_url": "https://boards.greenhouse.io/acme/jobs/2"}], "source-c", run="distinct-b")
    jobs = module.rows("SELECT * FROM jobs")
    assert len(jobs) == 4
    requisition_ids = module.rows("SELECT external_id,job_id FROM job_url_aliases WHERE external_id IS NOT NULL")
    assert {row["external_id"] for row in requisition_ids} == {"req-1", "req-2"}
    assert len({row["job_id"] for row in requisition_ids}) == 2
    assert len(module.rows("SELECT * FROM potential_duplicates")) >= 1


def test_candidate_priority_prefers_verified_recency_then_oldest_deferred_candidate():
    from jobradar.identity import candidate_priority

    known, external, unresolved = set(), set(), set()
    recent = {
        "job_url": "https://jobs.example.com/jobs/recent",
        "posted_at": "2026-12-03", "posted_at_source": "ats_api", "posted_at_confidence": "high",
    }
    older = {
        "job_url": "https://jobs.example.com/jobs/older",
        "posted_at": "2026-11-15", "posted_at_source": "ats_api", "posted_at_confidence": "high",
    }
    unverified = {
        "job_url": "https://jobs.example.com/jobs/unverified",
        "posted_at": "2026-12-04", "posted_at_source": "search_snippet", "posted_at_confidence": "high",
    }
    recent_priority = candidate_priority(recent, known, external, unresolved)
    older_priority = candidate_priority(older, known, external, unresolved)
    unverified_priority = candidate_priority(unverified, known, external, unresolved)
    assert recent_priority < older_priority
    assert unverified_priority[2] == 0
    assert recent_priority[2] < unverified_priority[2]

    deferred = {
        "job_url": "https://jobs.example.com/jobs/z-deferred",
        "queue_discovered_at": "2026-11-01T00:00:00+00:00",
    }
    newly_seen = {"job_url": "https://jobs.example.com/jobs/a-new"}
    assert candidate_priority(deferred, known, external, unresolved) < candidate_priority(
        newly_seen, known, external, unresolved
    )
    recent_queue = {
        "job_url": "https://jobs.example.com/jobs/a-recent-queued",
        "queue_discovered_at": "2026-12-03T00:00:00+00:00",
        "posted_at": "2026-12-04", "posted_at_source": "ats_api", "posted_at_confidence": "high",
    }
    old_queue = {
        "job_url": "https://jobs.example.com/jobs/z-old-queued",
        "queue_discovered_at": "2026-11-01T00:00:00+00:00",
        "posted_at": "2026-11-15", "posted_at_source": "ats_api", "posted_at_confidence": "high",
    }
    assert candidate_priority(old_queue, known, external, unresolved) < candidate_priority(
        recent_queue, known, external, unresolved
    )
    # Once deferred work ages past the configurable promotion threshold, it
    # moves ahead of a perpetual stream of otherwise higher-priority new URLs.
    aged = {"job_url": "https://jobs.example.com/jobs/aged", "queue_discovered_at": "2000-01-01T00:00:00Z"}
    assert candidate_priority(aged, known, external, unresolved)[0] == -1


def test_delete_all_jobs_preserves_sources_preferences_and_cv(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import app as module

    monkeypatch.setattr(module, "DB", tmp_path / "reset-jobs.db")
    module.init()
    with module.db() as connection:
        connection.execute("INSERT INTO sources(id,name,url,kind,active) VALUES(?,?,?,?,1)",
                           ("bosch", "Bosch", "https://jobs.bosch.com/vi/", "company"))
        connection.execute("UPDATE settings SET keywords='AI Engineer' WHERE id=1")
        connection.execute("INSERT INTO career_profile(id,cv_hash,consented_hash) VALUES(1,?,?)", ("test-hash", "test-hash"))
    module.store([{"title": "AI Engineer", "company": "Bosch", "job_url": "https://jobs.smartrecruiters.com/BoschGroup/123-ai-engineer"}], "bosch")
    with module.db() as connection:
        connection.execute("INSERT INTO evaluation_cache(cache_key,result_json,completed_at) VALUES(?,?,?)", ("test", "{}", module.now()))
        connection.execute("INSERT INTO search_plans(cache_key,source_id,plan_json,model,prompt_version,created_at) VALUES(?,?,?,?,?,?)",
                           ("test", "bosch", "{}", "test", "test", module.now()))
        connection.execute("INSERT INTO runs(id,batch,source_id,status,progress,started,finished) VALUES(?,?,?,?,?,?,?)",
                           ("done", "batch", "bosch", "completed", "done", module.now(), module.now()))
        connection.execute("INSERT INTO sync_batches(batch,status,started,finished) VALUES(?,?,?,?)",
                           ("batch", "completed", module.now(), module.now()))
    with TestClient(module.app) as client:
        assert client.delete("/api/jobs").json() == {"deleted_jobs": 1}
        state = client.get("/api/state").json()
    assert not state["jobs"] and not state["runs"] and not state["sync_batches"]
    assert any(source["name"] == "Bosch" for source in state["sources"])
    assert state["preferences"]["keywords"] == "AI Engineer"
    assert module.rows("SELECT cv_hash,consented_hash FROM career_profile")[0]["cv_hash"] == "test-hash"
    for table in ("job_identities", "job_url_aliases", "job_content_cache", "evaluation_cache"):
        assert not module.rows(f"SELECT * FROM {table}")
    assert len(module.rows("SELECT * FROM search_plans")) == 1


def test_repost_and_material_content_change_have_separate_lifecycle_effects(tmp_path, monkeypatch):
    import app as module

    monkeypatch.setattr(module, "DB", tmp_path / "repost-change.db")
    module.init()
    url = "https://jobs.example.com/role/backend"
    item = {
        "title": "Backend Engineer", "company": "Acme", "location": "HCMC, Vietnam",
        "job_url": url, "external_namespace": "ashby:acme", "external_id": "req-1",
        "posted_at": "2026-12-01", "posted_at_source": "ats_api", "posted_at_confidence": "high",
        "description": "Build Python APIs and maintain production services. " * 3,
        "match_decision": "strong", "match_cache_key": "evaluation-v1", "match_profile": "profile-v1",
    }
    module.store([item], "source-a", "profile-v1", run="initial")
    module.store([{**item, "posted_at": "2026-12-04", "posted_at_raw": "2026-12-04"}], "source-a", "profile-v1", run="repost")
    row = module.rows("SELECT * FROM jobs WHERE url=?", (url,))[0]
    assert row["posted_at"] == "2026-12-04" and row["repost_count"] == 1
    assert row["is_reposted"] == 1 and row["match_decision"] == "strong"

    module.store([{**item, "description": "Requires 3+ years of Kubernetes expertise. " * 3}], "source-a", "profile-v1", run="material-change")
    changed = module.rows("SELECT * FROM jobs WHERE url=?", (url,))[0]
    assert changed["content_changed_at"] and changed["match_decision"] is None


def test_lower_ranked_aggregator_date_cannot_replace_official_publication_date(tmp_path, monkeypatch):
    import app as module

    monkeypatch.setattr(module, "DB", tmp_path / "date-evidence.db")
    module.init()
    url = "https://jobs.example.com/role/official-date"
    base = {"title": "Backend Engineer", "company": "Example", "job_url": url,
            "description": "Build and operate reliable backend services. " * 4,
            "posted_at": "2026-12-01", "posted_at_source": "ats_api", "posted_at_confidence": "high"}
    module.store([base], "official-source", run="official")
    module.store([{**base, "posted_at": "2026-12-04", "posted_at_source": "schema_date_posted"}], "aggregator", run="aggregate")
    row = module.rows("SELECT posted_at,posted_at_source,is_reposted FROM jobs WHERE url=?", (url,))[0]
    assert row["posted_at"] == "2026-12-01" and row["posted_at_source"] == "ats_api" and row["is_reposted"] == 0


def test_opt_in_schedule_is_validated_and_excluded_from_match_profile(tmp_path, monkeypatch):
    import app as module

    monkeypatch.setattr(module, "DB", tmp_path / "schedule.db")
    module.init()
    base = module.Preferences(keywords="AI Engineer", location="HCMC", seniority="Junior", search_mode="title", desired_jd="")
    module.preferences(base)
    before = module.search_profile(module.rows("SELECT * FROM settings WHERE id=1")[0])
    value = module.Preferences(
        keywords="AI Engineer", location="HCMC", seniority="Junior", search_mode="title", desired_jd="",
        schedule_enabled=True, schedule_hour=8, schedule_timezone="Asia/Ho_Chi_Minh",
    )
    module.preferences(value)
    after = module.search_profile(module.rows("SELECT * FROM settings WHERE id=1")[0])
    assert before == after
    assert module.rows("SELECT schedule_enabled,schedule_hour,schedule_timezone FROM settings WHERE id=1")[0] == {
        "schedule_enabled": 1, "schedule_hour": 8, "schedule_timezone": "Asia/Ho_Chi_Minh"
    }
    current = datetime(2026, 12, 4, 0, 0, tzinfo=timezone.utc)
    assert module.next_scheduled_sync({"schedule_enabled": 1, "schedule_hour": 8, "schedule_timezone": "Asia/Ho_Chi_Minh"}, current) == "2026-12-04T08:00:00+07:00"
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as error:
        module.preferences(module.Preferences(
            keywords="AI Engineer", location="HCMC", seniority="Junior", search_mode="title", desired_jd="",
            schedule_enabled=True, schedule_hour=9, schedule_timezone="Not/A_Timezone",
        ))
    assert error.value.status_code == 400


def test_employment_preference_is_an_or_filter_and_unknown_stays_unknown():
    import app as module

    job = {"title": "AI Engineer", "employment_type": "Full time", "location": None}
    assert module.hard_mismatch(job, {"employment_preferences": "Internship"}) == "employment type"
    assert module.hard_mismatch(job, {"employment_preferences": "Internship, Full-time"}) is None
    assert module.hard_mismatch({**job, "employment_type": None}, {"employment_preferences": "Internship"}) is None


def test_shared_evaluation_cache_reuses_effective_inputs_without_merging_vacancies(tmp_path, monkeypatch):
    import app as module

    monkeypatch.setattr(module, "DB", tmp_path / "evaluation-cache.db")
    monkeypatch.setattr(module, "JEV_KEY", "mock-jev")
    module.init()
    description = "Requirements: 0–1 years of experience. Build Python retrieval services and maintain reliable APIs. " * 3
    common = {
        "title": "AI Engineer", "company": "Acme", "location": "Ho Chi Minh City, Vietnam",
        "employment_type": "Full time", "description": description,
        "external_namespace": "greenhouse:acme",
    }
    candidates = [
        {**common, "job_url": "https://boards.greenhouse.io/acme/jobs/101", "external_id": "101"},
        {**common, "job_url": "https://boards.greenhouse.io/acme/jobs/102", "external_id": "102"},
    ]
    module.store([candidates[0]], "source-a", run="run-a")
    module.store([candidates[1]], "source-b", run="run-b")
    assert len(module.rows("SELECT * FROM jobs")) == 2

    calls = []

    async def jev(profile, batch):
        calls.append(batch)
        cid = batch[0]["candidate_id"]
        score = {"score": 4, "confidence": 0.9, "legend": {str(i): str(i) for i in range(5)}, "probabilities": {str(i): float(i == 4) for i in range(5)}}
        answers = {f"{cid}:choice": {"choice": "strong", "confidence": 0.9}}
        answers.update({f"{cid}:score:{dimension}": score for dimension in module.JEV_SCORE_CRITERIA})
        return {"model": "jev-test", "answers": answers}

    monkeypatch.setattr(module, "jev_batch", jev)
    prefs = {"search_mode": "jd", "desired_jd": "Build retrieval services", "keywords": "AI Engineer", "location": "HCMC", "seniority": "Junior"}
    metrics = {}
    first = asyncio.run(module.match_candidates(candidates, prefs, "first", metrics))
    assert len(first) == 2 and len(calls) == 1
    assert metrics["jev_cache_hits"] == 1
    assert len(module.rows("SELECT * FROM evaluation_cache")) == 1

    second_metrics = {}
    asyncio.run(module.match_candidates(candidates, prefs, "second", second_metrics))
    assert len(calls) == 1 and second_metrics["jev_cache_hits"] == 2

    changed = {**candidates[0], "description": description.replace("0–1 years", "3–5 years")}
    assert module.jev_decision_cache_key(description, module._profile_for_jev(prefs), candidate=candidates[0]) != module.jev_decision_cache_key(
        changed["description"], module._profile_for_jev(prefs), candidate=changed
    )


def test_revoking_cv_consent_purges_cv_dependent_caches_and_keeps_user_state(tmp_path, monkeypatch):
    import app as module

    monkeypatch.setattr(module, "DB", tmp_path / "cv-cache-purge.db")
    module.init()
    url = "https://jobs.example.com/role/1"
    module.store([{"title": "AI Engineer", "company": "Example", "job_url": url,
                   "description": "Build retrieval services.", "match_cv_hash": "cv-fingerprint",
                   "match_decision": "strong", "match_cache_key": "eval-key"}], "source")
    module.job_state(module.JobState(url=url, saved=True, applied=True, is_new=False))
    with module.db() as connection:
        connection.execute("INSERT INTO evaluation_cache(cache_key,result_json,model,completed_at) VALUES('e','{}','jev','now')")
        connection.execute("INSERT INTO explanation_cache(cache_key,result_json,model,completed_at) VALUES('x','{}','deepseek','now')")

    module._invalidate_cv_matches()

    job = module.rows("SELECT * FROM jobs WHERE url=?", (url,))[0]
    assert job["saved"] == 1 and job["applied"] == 1 and job["is_new"] == 0
    assert job["match_decision"] is None and job["match_profile"] is None
    assert module.rows("SELECT * FROM evaluation_cache") == []
    assert module.rows("SELECT * FROM explanation_cache") == []
