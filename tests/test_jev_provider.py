import asyncio

from providers.jev import JevClient


def test_jev_choice_and_score_fields_map_to_separate_product_outputs(monkeypatch):
    import httpx
    from config import settings
    import providers.jev as jev

    captured = {}
    answers = {
        "application_recommendation": {"type": "choice", "choice": "consider"},
        "responsibility_alignment": {"type": "score", "score": 4},
        "qualification_alignment": {"type": "score", "score": 2},
        "seniority_alignment": {"type": "choice", "choice": "aligned"},
        "qualification_evidence_status": {"type": "choice", "choice": "unknown"},
    }

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {"model": "jev-1.14.0", "answers": answers, "usage": {"input_tokens": 1234, "output_tokens": 42}}

    class Client:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def post(self, url, *, json, headers):
            captured.update({"url": url, "body": json, "headers": headers})
            return Response()

    monkeypatch.setattr(settings, "live_validation_mode", False)
    monkeypatch.setattr(settings, "jev_api_key", "test-key")
    monkeypatch.setattr(jev.httpx, "AsyncClient", Client)
    job = {"title": "AI Engineer Intern", "company": "Acme", "location": "HCMC", "employment_type": "Internship", "description": "Build AI prototypes and APIs. " * 40}
    preferences = {"roles": ["AI Engineer"], "desired_work": "Build agents and APIs", "location": ["Ho Chi Minh City"], "seniority": ["Intern"], "employment_type": ["Internship"]}
    result = asyncio.run(JevClient().evaluate(job, preferences, None))
    assert captured["url"] == JevClient.URL
    assert captured["body"]["questions"]["qualification_evidence_status"]["type"] == "choice"
    assert set(captured["body"]["questions"]) == {"application_recommendation", "responsibility_alignment", "qualification_alignment", "seniority_alignment", "qualification_evidence_status"}
    assert result["application_recommendation"] == "consider"
    assert result["seniority_alignment"] == "aligned"
    assert result["qualification_evidence_status"] == "unknown"
    assert result["career_alignment"] == 100
    assert result["qualification_alignment"] == 50
    assert "overall_fit" not in result
    assert result["usage"]["input_tokens"] == 1234
