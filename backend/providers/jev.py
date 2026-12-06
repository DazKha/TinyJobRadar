from __future__ import annotations

import httpx
import json

from config import settings
from validation_budget import begin_jev_request, settle_request
from providers.tinyfish import ProviderError
from services.matching import JEV_PROMPT_VERSION, RUBRIC_VERSION, select_cv_evidence


class JevClient:
    URL = "https://api.typesafe.ai/v1/systemone"

    @staticmethod
    def _bounded_utf8(value: str | None, byte_limit: int) -> str | None:
        if value is None:
            return None
        encoded = value.encode("utf-8")
        if len(encoded) <= byte_limit:
            return value
        return encoded[:byte_limit].decode("utf-8", errors="ignore").rsplit(" ", 1)[0].rstrip() + "…"

    async def evaluate(self, job: dict, preferences: dict, cv_text: str | None) -> dict:
        if not settings.jev_api_key:
            raise ProviderError("JEV_API_KEY is not configured")
        state = {
            "job": {
                **{key: job.get(key) for key in ("title", "company", "location", "employment_type")},
                "description": self._bounded_utf8(job.get("description"), 24000),
            },
            "preferences": {key: preferences.get(key) for key in ("roles", "desired_work", "location", "seniority", "employment_type")},
            "consented_cv_evidence": self._bounded_utf8(select_cv_evidence(cv_text, job, preferences), 6000) if cv_text else None,
        }
        body = {
            "model": settings.jev_model,
            "state": state,
            "questions": {
                "application_recommendation": {
                    "type": "choice",
                    "instructions": "Evaluate the full JD against roles, desired work, seniority, location and employment preferences, consented CV, and mandatory eligibility. Technical overlap alone is not application suitability. Substantial explicit seniority mismatch normally means skip. Small preferred-experience gaps may mean consider. Unknown location/employment facts are not conflicts. Do not reject internships for technologies intended to be taught. With no CV, qualification evidence is unknown; use consider or needs_review if that prevents confidence.",
                    "criteria": {
                        "apply": "Realistic role with good direction and qualification fit, with no material conflict.",
                        "consider": "Adjacent direction, reasonable stretch, or material qualification uncertainty.",
                        "skip": "Poor direction fit, explicit hard conflict, or substantial seniority mismatch.",
                        "needs_review": "Vacancy facts are incomplete or contradictory enough to prevent a responsible decision.",
                    },
                },
                "responsibility_alignment": {"type": "score", "instructions": "How closely actual day-to-day responsibilities align with desired work and preferred roles, independent of application suitability.", "criteria": ["None", "Low", "Partial/adjacent", "Strong", "Direct"]},
                "qualification_alignment": {"type": "score", "instructions": "Documented candidate support for mandatory and preferred requirements. Distinguish professional experience from internships, coursework and projects; do not infer missing CV evidence as a confirmed gap.", "criteria": ["Very limited documented support", "Some important gaps", "Mixed or partly unknown", "Most supported", "Strong direct support"]},
                "seniority_alignment": {"type": "choice", "instructions": "Infer actual vacancy seniority from mandatory experience, responsibilities, independence, leadership and eligibility, not title alone.", "criteria": {"aligned": "Matches stated seniority", "reasonable_stretch": "Minor gap, often preferred experience", "mismatch": "Substantial explicit level mismatch", "unknown": "Insufficient evidence"}},
                "qualification_evidence_status": {
                    "type": "choice",
                    "instructions": "Classify candidate qualification evidence separately from career relevance. Use only the consented CV evidence or explicitly supplied candidate evidence; job requirements never prove candidate skills.",
                    "criteria": {
                        "confirmed": "Candidate evidence directly supports the core qualifications visible in the supplied evidence.",
                        "mixed": "Some candidate qualifications are supported and some important ones remain unverified or weak.",
                        "explicit_gaps": "The supplied candidate evidence explicitly conflicts with or lacks a stated must-have; do not infer this from an absent CV.",
                        "unknown": "No consented candidate profile evidence is available, or the available evidence cannot support a responsible qualification assessment.",
                    },
                },
            },
        }
        reservation = None
        if settings.live_validation_mode:
            request_bytes = len(json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
            reservation = begin_jev_request(request_bytes)
        async with httpx.AsyncClient(timeout=45) as client:
            response = await client.post(self.URL, json=body, headers={"Authorization": f"Bearer {settings.jev_api_key}", "Content-Type": "application/json"})
            response.raise_for_status()
            data = response.json()
        usage = data.get("usage", {})
        if reservation:
            settle_request(reservation, "jev", usage.get("input_tokens"), usage.get("output_tokens"))
        answers = data.get("answers") or {}
        required = {"application_recommendation", "responsibility_alignment", "qualification_alignment", "seniority_alignment", "qualification_evidence_status"}
        if not required.issubset(answers):
            raise ProviderError("Jev response did not include all named questions", usage)
        decision = answers["application_recommendation"]
        if decision.get("type") != "choice" or decision.get("choice") not in {"apply", "consider", "skip", "needs_review"}:
            raise ProviderError("Jev returned an invalid application recommendation", usage)
        seniority = answers["seniority_alignment"]
        if seniority.get("type") != "choice" or seniority.get("choice") not in {"aligned", "reasonable_stretch", "mismatch", "unknown"}:
            raise ProviderError("Jev returned an invalid seniority Choice answer", usage)
        evidence_status = answers["qualification_evidence_status"]
        if evidence_status.get("type") != "choice" or evidence_status.get("choice") not in {"confirmed", "unknown", "explicit_gaps", "mixed"}:
            raise ProviderError("Jev returned an invalid qualification-evidence Choice answer", usage)
        scores = {}
        for key in ("responsibility_alignment", "qualification_alignment"):
            answer = answers[key]
            if answer.get("type") != "score" or not isinstance(answer.get("score"), (int, float)) or not 0 <= answer["score"] <= 4:
                raise ProviderError(f"Jev returned an invalid Score answer for {key}", usage)
            scores[key] = round(float(answer["score"]) * 25)
        return {
            "decision": decision["choice"],
            "application_recommendation": decision["choice"],
            "seniority_alignment": seniority["choice"],
            "qualification_evidence_status": evidence_status["choice"],
            "responsibility_alignment": scores["responsibility_alignment"],
            "career_alignment": scores["responsibility_alignment"],
            "qualification_alignment": scores["qualification_alignment"],
            "confidence": decision.get("confidence"),
            "model": data.get("model", settings.jev_model),
            "rubric_version": RUBRIC_VERSION,
            "prompt_version": JEV_PROMPT_VERSION,
            "raw_answers": answers,
            "usage": usage,
        }
