from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass


EVIDENCE_SEGMENTATION_VERSION = "evidence-segments-v4-career-duty-grounding"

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
        registry.extend(segment_source("cv", cv_text, max_segments=48, max_characters=6000))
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
    for key in ("decision", "application_recommendation", "responsibility_alignment", "career_alignment", "seniority_alignment", "qualification_alignment", "qualification_evidence_status", "confidence"):
        value = (evaluation or {}).get(key)
        if value is not None:
            registry.append(EvidenceSegment(f"jev:{key}", "jev", f"{key}: {value}"))
    return registry


def resolve_claim_evidence(statement: str, evidence_ids: list[str], registry: dict[str, EvidenceSegment]) -> list[EvidenceSegment]:
    """Resolve cited IDs to original passages; existence is not factual verification."""
    if not evidence_ids or len(evidence_ids) > 12:
        raise ValueError("Each explanation claim must cite one to twelve evidence IDs")
    resolved: list[EvidenceSegment] = []
    seen: set[str] = set()
    for evidence_id in evidence_ids:
        segment = registry.get(evidence_id)
        if segment is None:
            raise ValueError(f"DeepSeek cited nonexistent evidence ID: {evidence_id[:80]}")
        if segment.id != evidence_id or not evidence_id.startswith(segment.source + ":") or segment.source not in {"jd", "cv", "profile", "jev", "preferences", "job"}:
            raise ValueError(f"DeepSeek cited an invalid evidence source: {evidence_id[:80]}")
        if evidence_id not in seen:
            seen.add(evidence_id)
            resolved.append(segment)
    return resolved
