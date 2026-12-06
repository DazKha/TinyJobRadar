import asyncio
import json
from datetime import datetime, timezone

from config import settings
from db import connect
from models import GroundedClaim, JobExplanation, ResolvedEvidence
from services.evidence import build_evidence_registry
from services.matching import JEV_PROMPT_VERSION, RUBRIC_VERSION, evaluation_fingerprint
from services.sync import _evaluate_and_explain, _persist_job, explain_saved_job


def test_on_demand_explanation_reuses_cached_jev_and_then_explanation(isolated_db, monkeypatch):
    monkeypatch.setattr(settings, 'live_validation_mode', False)
    job = {'title': 'AI Engineer Intern', 'company': 'Example', 'location': 'HCMC', 'employment_type': 'Internship',
           'description': ('Build and evaluate Python AI applications using retrieval augmented generation.\n' * 12)}
    prefs = {'roles': ['AI Engineer'], 'desired_work': 'Build AI applications', 'location': ['HCMC'],
             'seniority': ['Intern'], 'employment_type': ['Internship']}
    url = 'https://jobs.example/jobs/on-demand'
    stamp = datetime.now(timezone.utc)
    job_id, _, _ = _persist_job({**job, 'job_url': url, 'posted_at': None},
                                 {'canonical_url': url, 'original_url': url, 'source_ids': []}, stamp)
    jev = {'decision': 'possible', 'qualification_evidence_status': 'unknown', 'overall_fit': 72,
           'career_alignment': 80, 'qualification_alignment': 50, 'confidence': 0.8, 'model': settings.jev_model}
    with connect() as conn:
        stored_job = dict(conn.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone())
        fp = evaluation_fingerprint(stored_job, prefs, None)
        conn.execute('INSERT INTO evaluations(fingerprint,result_json,model,rubric_version,prompt_version,created_at,cv_fingerprint) VALUES(?,?,?,?,?,?,NULL)',
                     (fp, json.dumps(jev), settings.jev_model, RUBRIC_VERSION, JEV_PROMPT_VERSION, stamp.isoformat()))
        conn.execute('INSERT INTO job_evaluations(job_id,fingerprint,updated_at) VALUES(?,?,?)', (job_id, fp, stamp.isoformat()))
    evidence = next(item for item in build_evidence_registry(job['description'], None) if item.source == 'jd')
    claim = GroundedClaim(text='The role builds Python AI applications.', evidence=[ResolvedEvidence(**evidence.citation_dict())])
    explanation = JobExplanation(summary=claim, strengths=[claim], gaps=[], recommendation=claim)
    # An old explanation may still be linked to the same job and valid Jev
    # evaluation. A new prompt must generate rather than promote that result.
    old_explanation_fp = 'old-prompt-fingerprint'
    with connect() as conn:
        conn.execute('INSERT INTO explanations(fingerprint,evaluation_fingerprint,result_json,model,prompt_version,created_at,cv_fingerprint) VALUES(?,?,?,?,?,?,NULL)',
                     (old_explanation_fp, fp, explanation.model_dump_json(), settings.deepseek_model,
                      'deepseek-explanation-v4-career-analysis', stamp.isoformat()))
        conn.execute('INSERT INTO job_explanations(job_id,fingerprint,updated_at) VALUES(?,?,?)',
                     (job_id, old_explanation_fp, stamp.isoformat()))
    counts = {'jev': 0, 'deepseek': 0}

    class NoJev:
        async def evaluate(self, *args, **kwargs):
            counts['jev'] += 1
            raise AssertionError('cached Jev evaluation must be reused')

    class FakeDeepSeek:
        async def explain(self, *args, **kwargs):
            counts['deepseek'] += 1
            return explanation, {'prompt_tokens': 100, 'completion_tokens': 50}

    monkeypatch.setattr('services.sync.JevClient', NoJev)
    monkeypatch.setattr('services.sync.DeepSeekClient', FakeDeepSeek)
    monkeypatch.setattr('services.sync.load_preferences', lambda: prefs)
    monkeypatch.setattr('services.sync._load_cv', lambda: None)
    summary = {'jev_cache_hits': 0, 'evaluation_failures': 0, 'evaluation_deferred': 0}
    asyncio.run(_evaluate_and_explain({job_id}, prefs, None, summary, include_explanations=False))
    assert counts == {'jev': 0, 'deepseek': 0}
    first = asyncio.run(explain_saved_job(job_id))
    second = asyncio.run(explain_saved_job(job_id))
    assert counts == {'jev': 0, 'deepseek': 1}
    assert first['jev_cache_hits'] == 1 and first['deepseek_explanations'] == 1
    assert second['jev_cache_hits'] == 1 and second['deepseek_cache_hits'] == 1
    with connect() as conn:
        linked = conn.execute('SELECT fingerprint FROM job_explanations WHERE job_id=?', (job_id,)).fetchone()
        evaluation = conn.execute('SELECT fingerprint FROM job_evaluations WHERE job_id=?', (job_id,)).fetchone()
        stored = conn.execute('SELECT prompt_version FROM explanations WHERE fingerprint=?', (linked['fingerprint'],)).fetchone()
    from services.matching import EXPLANATION_PROMPT_VERSION
    assert linked['fingerprint'] != old_explanation_fp
    assert stored['prompt_version'] == EXPLANATION_PROMPT_VERSION
    assert evaluation['fingerprint'] == fp
