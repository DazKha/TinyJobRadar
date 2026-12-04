from __future__ import annotations

import httpx

from config import settings
from validation_budget import consume
from providers.tinyfish import ProviderError


class JevClient:
    URL = "https://api.typesafe.ai/v1/systemone"

    async def evaluate(self, job: dict, preferences: dict, cv_text: str | None) -> dict:
        if not settings.jev_api_key:
            raise ProviderError("JEV_API_KEY is not configured")
        state = {
            "job": {key: job.get(key) for key in ("title", "company", "location", "employment_type", "description")},
            "preferences": {key: preferences.get(key) for key in ("roles", "desired_work", "location", "seniority", "employment_type")},
            "consented_cv_evidence": cv_text if cv_text else None,
        }
        body = {
            "model": settings.jev_model,
            "state": state,
            "questions": {
                "decision": {
                    "type": "choice",
                    "instructions": "How relevant is this verified vacancy to the candidate's career direction and stated constraints? Use qualification alignment and career alignment, but do not infer facts missing from the evidence.",
                    "criteria": {
                        "strong": "Strong alignment with desired work and relevant qualifications; no clear hard-constraint conflict.",
                        "possible": "Meaningful adjacent alignment, but one or more material gaps or uncertainties remain.",
                        "not_relevant": "Little alignment with the stated direction or a clear hard-constraint conflict.",
                        "insufficient_evidence": "The verified job or candidate evidence is too incomplete to judge responsibly.",
                        "needs_review": "Evidence conflicts or a human should inspect the vacancy before recommending it.",
                    },
                },
                "overall_fit": {"type": "score", "instructions": "Overall evidence-based job fit, from poor to excellent.", "criteria": ["No meaningful fit or a hard conflict", "Weak fit with substantial gaps", "Some relevant overlap", "Good fit with manageable gaps", "Excellent fit supported by evidence"]},
                "career_alignment": {"type": "score", "instructions": "How well the actual responsibilities match the candidate's stated work interests and target direction.", "criteria": ["No alignment", "Limited alignment", "Partial or adjacent alignment", "Strong alignment", "Direct and extensive alignment"]},
                "qualification_alignment": {"type": "score", "instructions": "How well documented candidate evidence supports the stated requirements. Missing CV evidence is uncertainty, not proof of absence.", "criteria": ["Very little evidence", "Limited evidence", "Some evidence; important gaps", "Most requirements supported", "Strong evidence across requirements"]},
            },
        }
        if settings.live_validation_mode:
            consume("jev_evaluations")
        async with httpx.AsyncClient(timeout=45) as client:
            response = await client.post(self.URL, json=body, headers={"Authorization": f"Bearer {settings.jev_api_key}", "Content-Type": "application/json"})
            response.raise_for_status()
            data = response.json()
        answers = data.get("answers") or {}
        required = {"decision", "overall_fit", "career_alignment", "qualification_alignment"}
        if not required.issubset(answers):
            raise ProviderError("Jev response did not include all named questions", data.get("usage", {}))
        decision = answers["decision"]
        if decision.get("type") != "choice" or decision.get("choice") not in {"strong", "possible", "not_relevant", "insufficient_evidence", "needs_review"}:
            raise ProviderError("Jev returned an invalid Choice answer", data.get("usage", {}))
        scores = {}
        for key in required - {"decision"}:
            answer = answers[key]
            if answer.get("type") != "score" or not isinstance(answer.get("score"), (int, float)) or not 0 <= answer["score"] <= 4:
                raise ProviderError(f"Jev returned an invalid Score answer for {key}", data.get("usage", {}))
            scores[key] = round(float(answer["score"]) * 25)
        return {
            "decision": decision["choice"],
            "overall_fit": scores["overall_fit"],
            "career_alignment": scores["career_alignment"],
            "qualification_alignment": scores["qualification_alignment"],
            "confidence": decision.get("confidence"),
            "model": data.get("model", settings.jev_model),
            "usage": data.get("usage", {}),
        }
