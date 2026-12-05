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
                "decision": {
                    "type": "choice",
                    "instructions": "Judge whether the actual work and responsibilities fit the candidate's career direction, separately from qualification evidence. Do not require a CV to judge career relevance. Do not use title similarity alone. Use needs_review only when the verified vacancy evidence itself is incomplete or conflicting. Missing candidate evidence is uncertainty, not a reason to reject an otherwise relevant career opportunity.",
                    "criteria": {
                        "strong": "The actual responsibilities strongly match the stated career direction. Qualification uncertainty may be described separately and does not by itself weaken this career decision.",
                        "possible": "Some meaningful responsibility-level alignment exists, but the role is adjacent or only partly aligned.",
                        "not_relevant": "The actual responsibilities have little relation to the user's stated work interests, even if the title sounds attractive.",
                        "insufficient_evidence": "The verified vacancy content is too incomplete to judge career relevance; do not select this solely because no CV was supplied.",
                        "needs_review": "The vacancy evidence conflicts or key job facts needed to judge career relevance are ambiguous.",
                    },
                },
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
                "overall_fit": {"type": "score", "instructions": "Overall evidence-based job fit, from poor to excellent.", "criteria": ["No meaningful fit or a hard conflict", "Weak fit with substantial gaps", "Some relevant overlap", "Good fit with manageable gaps", "Excellent fit supported by evidence"]},
                "career_alignment": {"type": "score", "instructions": "How well the actual responsibilities match the candidate's stated work interests and target direction.", "criteria": ["No alignment", "Limited alignment", "Partial or adjacent alignment", "Strong alignment", "Direct and extensive alignment"]},
                "qualification_alignment": {"type": "score", "instructions": "Score only documented support for requirements. If candidate evidence is unavailable, choose the midpoint (2) to represent unknown, and report qualification_evidence_status=unknown rather than treating unknown as zero.", "criteria": ["Explicit evidence conflicts with core requirements", "Few requirements supported and important documented gaps", "Unknown or mixed evidence; substantial requirements cannot be verified", "Most requirements supported by candidate evidence", "Strong direct evidence across the core requirements"]},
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
        required = {"decision", "qualification_evidence_status", "overall_fit", "career_alignment", "qualification_alignment"}
        if not required.issubset(answers):
            raise ProviderError("Jev response did not include all named questions", usage)
        decision = answers["decision"]
        if decision.get("type") != "choice" or decision.get("choice") not in {"strong", "possible", "not_relevant", "insufficient_evidence", "needs_review"}:
            raise ProviderError("Jev returned an invalid Choice answer", usage)
        evidence_status = answers["qualification_evidence_status"]
        if evidence_status.get("type") != "choice" or evidence_status.get("choice") not in {"confirmed", "unknown", "explicit_gaps", "mixed"}:
            raise ProviderError("Jev returned an invalid qualification-evidence Choice answer", usage)
        scores = {}
        for key in required - {"decision", "qualification_evidence_status"}:
            answer = answers[key]
            if answer.get("type") != "score" or not isinstance(answer.get("score"), (int, float)) or not 0 <= answer["score"] <= 4:
                raise ProviderError(f"Jev returned an invalid Score answer for {key}", usage)
            scores[key] = round(float(answer["score"]) * 25)
        return {
            "decision": decision["choice"],
            "raw_jev_decision": decision["choice"],
            "qualification_evidence_status": evidence_status["choice"],
            "overall_fit": scores["overall_fit"],
            "career_alignment": scores["career_alignment"],
            "qualification_alignment": scores["qualification_alignment"],
            "confidence": decision.get("confidence"),
            "model": data.get("model", settings.jev_model),
            "rubric_version": RUBRIC_VERSION,
            "prompt_version": JEV_PROMPT_VERSION,
            "raw_answers": answers,
            "usage": usage,
        }
