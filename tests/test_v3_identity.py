from jobradar.identity import (
    candidate_priority,
    content_fingerprint,
    exact_identity_fingerprint,
    near_duplicate_score,
    normalize_text,
    normalize_url,
)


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
