from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass


EVIDENCE_SEGMENTATION_VERSION = "evidence-segments-v1"

_HEADING = re.compile(
    r"^(?:responsibilities|qualifications?|requirements?|about (?:the )?role|about us|what you(?:'|’)ll do|what we(?:'|’)re looking for|job description|benefits|your profile)\s*:?[.]?$",
    re.IGNORECASE,
)
_TOKEN = re.compile(r"c\+\+|c#|[a-z0-9]+(?:[+#][a-z0-9]+)*", re.IGNORECASE)
_SMALL_TOKENS = {"the", "and", "for", "with", "from", "this", "that", "are", "you", "your", "our", "will", "have", "has", "can", "may", "must", "not", "into", "about", "role", "work", "job", "based", "good", "strong", "some", "such", "using", "use", "build", "support", "develop", "experience", "skills", "ability", "knowledge", "team", "candidate", "candidate's"}


@dataclass(frozen=True)
class EvidenceSegment:
    id: str
    source: str
    text: str

    def public_dict(self) -> dict[str, str]:
        return {"id": self.id, "source": self.source, "text": self.text}

    def citation_dict(self) -> dict[str, str]:
        return {"id": self.id, "source": self.source, "quote": self.text}


def _meaningful_tokens(text: str) -> set[str]:
    return {
        token.casefold()
        for token in _TOKEN.findall(text)
        if len(token) >= 3 or token.casefold() in {"ai", "ml", "cv", "qa", "c++", "c#", "r", "go", "api", "rag", "llm"}
        if token.casefold() not in _SMALL_TOKENS
    }


def statement_is_supported(statement: str, evidence: str | list[str]) -> bool:
    """Require a substantive lexical link between a claim and each cited passage."""
    words = _meaningful_tokens(statement)
    evidence_text = " ".join(evidence) if isinstance(evidence, list) else evidence
    overlap = words & _meaningful_tokens(evidence_text)
    if not overlap:
        return False
    # Numeric claims are high-risk: the actual number must appear in the cited passage.
    claim_numbers = set(re.findall(r"\b\d+(?:[.,]\d+)?%?\b", statement))
    evidence_numbers = set(re.findall(r"\b\d+(?:[.,]\d+)?%?\b", evidence_text))
    if claim_numbers - evidence_numbers:
        return False
    return len(overlap) >= (2 if len(words) >= 8 else 1)


def claim_sources_are_sufficient(
    statement: str,
    evidence: list[EvidenceSegment],
    registry: dict[str, EvidenceSegment] | None = None,
) -> bool:
    """Require both sides of a preference comparison and source data for job facts."""
    sources = {item.source for item in evidence}
    ids = {item.id for item in evidence}
    texts = [item.text for item in evidence]
    if not statement_is_supported(statement, texts):
        return False

    folded = statement.casefold()
    preference_context = (
        "preference", "preferred", "your interest", "your goal", "user's interest",
        "user's goal", "candidate's interest", "candidate's goal", "stated interest",
        "stated goal", "career direction", "role preference",
    )
    is_preference_comparison = any(term in folded for term in preference_context)
    if is_preference_comparison:
        if "preferences" not in sources or not ({"jd", "job", "cv", "jev"} & sources):
            return False

    # A preference passage can establish what the user wants, but cannot establish
    # where this vacancy is located or what employment type the source advertises.
    preference_locations = [
        item.text for item in evidence
        if item.id == "preferences:location" and item.text.strip()
    ]
    if registry and "preferences:location" in registry:
        known_preference_locations = [registry["preferences:location"].text]
    else:
        known_preference_locations = preference_locations
    job_locations = [item.text for item in evidence if item.id == "job:location" and item.text.strip()]
    if registry and "job:location" in registry:
        known_job_locations = [registry["job:location"].text]
    else:
        known_job_locations = job_locations
    jd_texts = [item.text for item in evidence if item.source == "jd"]
    location_terms = ("location", "located", "based in", "on-site", "onsite", "remote", "hybrid")
    mentions_preferred_location = any(
        len(_meaningful_tokens(location) & _meaningful_tokens(statement)) >= 1
        for location in known_preference_locations
    )
    mentions_job_location = any(
        len(_meaningful_tokens(location) & _meaningful_tokens(statement)) >= 1
        for location in known_job_locations
    )
    mentions_location = any(term in folded for term in location_terms) or mentions_preferred_location or mentions_job_location
    cited_job_location_matches = bool(job_locations)
    cited_jd_location_matches = any(
        len(_meaningful_tokens(location) & _meaningful_tokens(text)) >= 1
        for location in (*known_preference_locations, *known_job_locations) for text in jd_texts
    )
    if mentions_location and not (cited_job_location_matches or cited_jd_location_matches):
        return False

    if is_preference_comparison and mentions_location and "preferences:location" not in ids:
        return False
    positive_comparison = any(term in folded for term in ("match", "align", "consistent with", "suits", "overlap"))
    if is_preference_comparison and mentions_location and positive_comparison:
        preferred = registry.get("preferences:location") if registry else next((item for item in evidence if item.id == "preferences:location"), None)
        actual = registry.get("job:location") if registry else next((item for item in evidence if item.id == "job:location"), None)
        if not preferred or not actual or not (_meaningful_tokens(preferred.text) & _meaningful_tokens(actual.text)):
            return False

    employment_terms = ("intern", "internship", "full-time", "part-time", "contract", "employment type")
    if any(term in folded for term in employment_terms) and "job:employment_type" not in ids:
        jd_supports_type = "jd" in sources and any(
            any(term in text.casefold() for term in employment_terms if term != "employment type")
            for item in evidence if item.source == "jd" for text in [item.text]
        )
        if not jd_supports_type:
            return False
    employment_preference_claim = (
        ("employment type" in folded or "employment preference" in folded)
        or ("entry level" in folded or "entry-level" in folded or "intern-level" in folded)
        or ("internship" in folded and any(term in folded for term in ("preferred", "preference for", "matches your")))
    )
    if is_preference_comparison and employment_preference_claim and "preferences:employment_type" not in ids:
        return False
    if is_preference_comparison and positive_comparison and employment_preference_claim:
        preferred_type = registry.get("preferences:employment_type") if registry else next((item for item in evidence if item.id == "preferences:employment_type"), None)
        actual_type = registry.get("job:employment_type") if registry else next((item for item in evidence if item.id == "job:employment_type"), None)
        if not preferred_type or not actual_type or not (_meaningful_tokens(preferred_type.text) & _meaningful_tokens(actual_type.text)):
            return False
    seniority_preference_claim = any(term in folded for term in ("seniority", "entry level", "entry-level", "intern-level", "fresher", "junior", "senior"))
    if is_preference_comparison and seniority_preference_claim:
        if "preferences:seniority" not in ids:
            return False
        if not any(item.id in {"job:title", "job:employment_type"} or item.source == "jd" for item in evidence):
            return False
        if positive_comparison:
            preferred_seniority = registry.get("preferences:seniority") if registry else next((item for item in evidence if item.id == "preferences:seniority"), None)
            actual_seniority = [item for item in evidence if item.id in {"job:title", "job:employment_type"}]
            if registry:
                actual_seniority.extend(registry[key] for key in ("job:title", "job:employment_type") if key in registry and registry[key] not in actual_seniority)
            if not preferred_seniority or not any(_meaningful_tokens(preferred_seniority.text) & _meaningful_tokens(item.text) for item in actual_seniority):
                return False
    return True


def _stable_id(source: str, text: str) -> str:
    digest = hashlib.sha256((source + "\0" + " ".join(text.split())).encode("utf-8")).hexdigest()[:16]
    return f"{source}:{digest}"


def _split_long_piece(piece: str, limit: int = 520) -> list[str]:
    if len(piece) <= limit:
        return [piece]
    output: list[str] = []
    rest = piece
    while len(rest) > limit:
        cut = max(rest.rfind(". ", 0, limit), rest.rfind("; ", 0, limit), rest.rfind(" ", 0, limit))
        if cut < int(limit * 0.55):
            cut = limit
        else:
            cut += 1
        output.append(rest[:cut].strip())
        rest = rest[cut:].strip()
    if rest:
        output.append(rest)
    return output


def segment_source(source: str, text: str | None, *, max_segments: int = 64, max_characters: int = 18000) -> list[EvidenceSegment]:
    """Group wrapped text into concise source spans while retaining exact original substrings."""
    if not text:
        return []
    bounded = text[:max_characters]
    segments: list[EvidenceSegment] = []
    current: list[str] = []
    current_size = 0

    def flush() -> None:
        nonlocal current, current_size
        raw = "".join(current)
        quote = raw.strip()
        if quote and len(quote) >= 16:
            for part in _split_long_piece(quote):
                if len(part) >= 16:
                    segments.append(EvidenceSegment(_stable_id(source, part), source, part))
                    if len(segments) >= max_segments:
                        current = []
                        current_size = 0
                        return
        current = []
        current_size = 0

    lines = bounded.splitlines(keepends=True)
    for line in lines:
        visible = line.strip()
        if not visible:
            flush()
            continue
        if _HEADING.fullmatch(visible):
            flush()
            continue
        # Keep complete sentences separate even if TinyFetch put several inside one text node.
        pieces = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9À-Ỹ“\"(\[])|(?<=[;])\s+(?=[A-ZÀ-Ỹ0-9])", line)
        for piece in pieces:
            if not piece.strip():
                continue
            bullet = bool(re.match(r"^\s*(?:[-*•▪]|\d+[.)])\s+", piece))
            if bullet and current:
                flush()
            if current_size + len(piece) > 520:
                flush()
            current.append(piece)
            current_size += len(piece)
            if re.search(r"[.!?;:]\s*$", piece):
                flush()
            if len(segments) >= max_segments:
                break
        if len(segments) >= max_segments:
            break
    flush()

    # IDs are content based and duplicate passages are intentionally represented once.
    unique: dict[str, EvidenceSegment] = {}
    for segment in segments:
        unique.setdefault(segment.id, segment)
    return list(unique.values())[:max_segments]


def build_evidence_registry(
    job_description: str,
    cv_text: str | None,
    *,
    title: str | None = None,
    metadata: dict | None = None,
    preferences: dict | None = None,
    evaluation: dict | None = None,
) -> list[EvidenceSegment]:
    registry = segment_source("jd", job_description)
    if title and title.strip():
        title_text = title.strip()
        registry.insert(0, EvidenceSegment(_stable_id("jd", title_text), "jd", title_text))
    for key in ("title", "company", "location", "employment_type"):
        value = (metadata or {}).get(key)
        if isinstance(value, str) and value.strip():
            registry.append(EvidenceSegment(f"job:{key}", "job", value.strip()))
    if cv_text:
        registry.extend(segment_source("cv", cv_text, max_segments=24, max_characters=3000))
    else:
        profile_text = "No consented CV evidence was supplied for this evaluation."
        registry.append(EvidenceSegment("profile:no-consented-cv", "profile", profile_text))
    for key in ("roles", "desired_work", "location", "seniority", "employment_type"):
        value = (preferences or {}).get(key)
        if isinstance(value, list):
            text = "; ".join(item.strip() for item in value if isinstance(item, str) and item.strip())
        elif isinstance(value, str):
            text = value.strip()
        else:
            text = ""
        if text:
            registry.append(EvidenceSegment(f"preferences:{key}", "preferences", text))
    for key in ("decision", "overall_fit", "career_alignment", "qualification_alignment", "confidence"):
        value = (evaluation or {}).get(key)
        if value is not None:
            registry.append(EvidenceSegment(f"jev:{key}", "jev", f"{key}: {value}"))
    return registry


def resolve_claim_evidence(statement: str, evidence_ids: list[str], registry: dict[str, EvidenceSegment]) -> list[EvidenceSegment]:
    if not evidence_ids or len(evidence_ids) > 8:
        raise ValueError("Each explanation claim must cite one to eight evidence IDs")
    resolved: list[EvidenceSegment] = []
    seen: set[str] = set()
    for evidence_id in evidence_ids:
        segment = registry.get(evidence_id)
        if segment is None:
            raise ValueError(f"DeepSeek cited nonexistent evidence ID: {evidence_id[:80]}")
        if segment.id not in seen:
            seen.add(segment.id)
            resolved.append(segment)
    if not claim_sources_are_sufficient(statement, resolved, registry):
        raise ValueError(f"DeepSeek claim is not supported by cited evidence IDs: {', '.join(seen)[:140]}")
    # Keep the displayed references concise. IDs are all validated before trimming.
    statement_tokens = _meaningful_tokens(statement)
    required: set[str] = set()
    # Preserve the paired evidence that the source checks above required.
    folded = statement.casefold()
    if any(term in folded for term in ("location", "located", "based in", "ho chi minh", "hcmc", "hanoi", "da nang", "vietnam", "remote", "hybrid", "on-site", "onsite")):
        for evidence_id in ("job:location", "preferences:location"):
            if evidence_id in seen:
                required.add(evidence_id)
    if any(term in folded for term in ("intern", "full-time", "part-time", "contract", "employment type")):
        for evidence_id in ("job:employment_type", "preferences:employment_type"):
            if evidence_id in seen:
                required.add(evidence_id)
    if "preferences:seniority" in seen and any(term in folded for term in ("seniority", "intern", "fresher", "junior", "senior")):
        required.add("preferences:seniority")
    resolved.sort(key=lambda segment: (segment.id not in required, -len(statement_tokens & _meaningful_tokens(segment.text))) )
    return resolved[:8]


def legacy_quote_segments(source: str, quote: str, registry: list[EvidenceSegment]) -> list[EvidenceSegment]:
    """Resolve a previously validated exact quote into the new stable passage IDs."""
    quote_folded = " ".join(quote.split()).casefold()
    if not quote_folded:
        return []
    return [
        segment for segment in registry
        if segment.source == source and quote_folded in " ".join(segment.text.split()).casefold()
    ]


def upgrade_legacy_explanation(value: dict, registry: list[EvidenceSegment]):
    """Re-key an old successful explanation only when every claim maps to relevant verified evidence."""
    from models import GroundedClaim, JobExplanation, ResolvedEvidence

    legacy_evidence: list[tuple[str, str]] = []
    registry_by_id = {item.id: item for item in registry}
    for item in value.get("evidence", []) if isinstance(value, dict) else []:
        if not isinstance(item, dict):
            continue
        source, quote = item.get("source"), item.get("quote")
        if source in {"jd", "cv"} and isinstance(quote, str):
            legacy_evidence.append((source, quote))

    def upgrade_claim(text: str) -> GroundedClaim | None:
        candidates: dict[str, EvidenceSegment] = {}
        for source, quote in legacy_evidence:
            for segment in legacy_quote_segments(source, quote, registry):
                if statement_is_supported(text, segment.text):
                    candidates[segment.id] = segment
        # Trusted local metadata can complete an old evidence map when it directly
        # supports the claim; the old model's free-text quote is never treated as a new source.
        for segment in registry:
            if segment.source not in {"jd", "cv"} and statement_is_supported(text, segment.text):
                candidates[segment.id] = segment
        if not candidates:
            return None
        try:
            resolved = resolve_claim_evidence(text, list(candidates), registry_by_id)
        except ValueError:
            return None
        refs = [ResolvedEvidence(**item.citation_dict()) for item in resolved]
        return GroundedClaim(text=text[:260], evidence=refs)

    if not isinstance(value, dict) or not isinstance(value.get("summary"), str) or not isinstance(value.get("recommendation"), str):
        return None
    summary = upgrade_claim(value["summary"])
    recommendation = upgrade_claim(value["recommendation"])
    if not summary or not recommendation:
        return None
    strengths = []
    for text in value.get("strengths", []):
        claim = upgrade_claim(text) if isinstance(text, str) else None
        if not claim:
            return None
        strengths.append(claim)
    gaps = []
    for text in value.get("gaps", []):
        claim = upgrade_claim(text) if isinstance(text, str) else None
        if not claim:
            return None
        gaps.append(claim)
    try:
        return JobExplanation(
            summary=summary,
            strengths=strengths,
            gaps=gaps,
            recommendation=recommendation,
            fallback=False,
            provider="deepseek",
        )
    except Exception:
        return None
