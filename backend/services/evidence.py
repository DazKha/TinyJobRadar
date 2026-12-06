from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
import unicodedata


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
    if _contradicts_polarity_or_modality(statement, evidence_text, overlap):
        return False
    claim_experience = _experience_constraint(statement)
    evidence_experience = _experience_constraint(evidence_text)
    if claim_experience and evidence_experience and claim_experience != evidence_experience:
        return False
    return len(overlap) >= (2 if len(words) >= 8 else 1)


def _fold_phrase(value: str) -> str:
    value = unicodedata.normalize("NFKD", value.casefold()).replace("đ", "d")
    value = "".join(char for char in value if not unicodedata.combining(char))
    return " ".join(re.findall(r"[a-z0-9+#]+", value))


def _value_appears(statement: str, value: str) -> bool:
    folded_statement, folded_value = _fold_phrase(statement), _fold_phrase(value)
    if not folded_value:
        return False
    if folded_value in folded_statement:
        return True
    if folded_value == "ho chi minh city" and (
        "ho chi minh" in folded_statement or "hcmc" in folded_statement.split()
    ):
        return True
    value_words = [word for word in folded_value.split() if word not in {"the", "of", "and", "at"}]
    return bool(value_words) and all(word in folded_statement.split() for word in value_words)


def _mentions_location_fact(statement: str) -> bool:
    folded = _fold_phrase(statement)
    if any(term in folded for term in ("location", "located", "based in", "remote", "hybrid", "on site", "ho chi minh", "hcmc", "hanoi", "da nang", "singapore")):
        return True
    return bool(re.search(r"\b(?:in|from|based in)\s+vietnam\b", folded))


def _mentions_employer_fact(statement: str) -> bool:
    if re.search(r"\b(?:company|employer)\b", statement, re.I):
        return True
    return bool(re.search(r"\bat\s+(?!least\b)[A-Z][A-Za-z0-9&.'-]*(?:\s+[A-Z][A-Za-z0-9&.'-]*){0,5}", statement))


def _status_terms(status: str) -> set[str]:
    value = status.casefold().replace("_", " ")
    if value == "strong":
        return {"strong"}
    if value == "possible":
        return {"possible", "plausible"}
    if value == "not relevant":
        return {"not relevant", "low relevance", "irrelevant"}
    if value == "insufficient evidence":
        return {"insufficient evidence", "not enough evidence", "evidence is insufficient"}
    if value == "needs review":
        return {"needs review", "requires review", "review"}
    if value == "unknown":
        return {"unknown", "unverified", "not verified", "cannot be confirmed", "not confirmed", "unavailable"}
    if value == "confirmed":
        return {"confirmed", "documented", "supported by the cv", "supported by the resume"}
    if value == "explicit gaps":
        return {"explicit gap", "qualification gap", "missing qualification", "lacks a qualification", "not demonstrated"}
    if value == "mixed":
        return {"mixed", "some qualifications are supported", "both supported and missing"}
    return {value}


def _structured_evidence_supports(statement: str, segment: EvidenceSegment) -> bool:
    """Validate claims about compact, typed metadata without treating labels as prose."""
    folded = statement.casefold()
    if segment.id.startswith("job:"):
        key = segment.id.split(":", 1)[1]
        value = segment.text
        if key == "employment_type":
            if "intern" in value.casefold():
                return bool(re.search(r"\bintern(?:ship)?\b", folded))
            if "full-time" in value.casefold():
                return bool(re.search(r"\bfull[ -]time\b", folded))
            if "part-time" in value.casefold():
                return bool(re.search(r"\bpart[ -]time\b", folded))
        return _value_appears(statement, value)
    if segment.id.startswith("jev:"):
        key, _, value = segment.text.partition(":")
        value = value.strip()
        if key == "decision":
            return any(_fold_phrase(term) in _fold_phrase(statement) for term in _status_terms(value))
        if key == "qualification_evidence_status":
            return any(_fold_phrase(term) in _fold_phrase(statement) for term in _status_terms(value))
        if key in {"overall_fit", "career_alignment", "qualification_alignment", "confidence"}:
            label = key.replace("_", " ")
            has_label = label in _fold_phrase(statement)
            has_value = bool(re.search(rf"(?<!\d){re.escape(value)}(?:\.0+)?(?!\d)", statement))
            return has_label and has_value
    if segment.id == "profile:no-consented-cv":
        unavailable = bool(re.search(
            r"\b(?:no|without|missing|not provided|not supplied|unavailable|unknown|cannot be confirmed|can't be confirmed|not verified)\b.{0,55}\b(?:consented\s+)?(?:cv|resume|qualification evidence|candidate evidence)\b|\b(?:cv|resume|qualification evidence|candidate evidence)\b.{0,55}\b(?:unavailable|unknown|not provided|not supplied|cannot be confirmed|can't be confirmed|not verified)\b",
            folded,
        ))
        return unavailable and not bool(re.search(r"\byou\s+(?:have|know|use|built|developed|are proficient|are experienced)\b", folded))
    return False


def claim_references_typed_field(statement: str, segment: EvidenceSegment) -> bool:
    """Tell direct contradictions from an unrelated, extra structured citation."""
    folded = statement.casefold()
    if segment.id == "profile:no-consented-cv":
        return bool(re.search(r"\b(?:cv|resume|qualification evidence|candidate evidence)\b", folded))
    if segment.id.startswith("jev:"):
        key = segment.id.split(":", 1)[1]
        if key in {"overall_fit", "career_alignment", "qualification_alignment", "confidence"}:
            return key.replace("_", " ") in _fold_phrase(statement) or bool(re.search(r"\b\d+(?:\.\d+)?\b", statement)) and any(term in folded for term in ("score", "alignment", "fit", "confidence"))
        if key == "qualification_evidence_status":
            return any(term in folded for term in ("qualification", "evidence status", "unknown", "confirmed", "gap", "unverified"))
        if key == "decision":
            return any(term in folded for term in ("jev", "decision", "strong", "possible", "not relevant", "insufficient evidence", "needs review"))
    if segment.id == "job:title":
        preference_only = any(term in folded for term in ("preference", "preferred role", "career direction")) and not any(term in folded for term in ("job title", "position is", "role is", "this role as", "the title"))
        return not preference_only and any(term in folded for term in ("role", "position", "job title", "title", "opportunity"))
    if segment.id == "job:company":
        return any(term in folded for term in ("company", "employer")) or bool(re.search(r"\bat\s+(?!least\b)[a-z0-9]", folded))
    if segment.id == "job:location":
        return _mentions_location_fact(statement)
    if segment.id == "job:employment_type":
        return bool(re.search(r"\b(?:internship|full[ -]time|part[ -]time|contract|employment type)\b", folded))
    return False


def claim_evidence_is_relevant(statement: str, segment: EvidenceSegment) -> bool:
    if segment.source == "preferences":
        return bool(_meaningful_tokens(statement) & _meaningful_tokens(segment.text))
    if segment.source in {"jd", "cv"}:
        return statement_is_supported(statement, segment.text)
    if _structured_evidence_supports(statement, segment):
        return True
    return claim_references_typed_field(statement, segment)


def _experience_constraint(text: str) -> tuple[str, ...] | None:
    number_words = {
        "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
        "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10",
        "eleven": "11", "twelve": "12", "thirteen": "13", "fourteen": "14", "fifteen": "15",
        "sixteen": "16", "seventeen": "17", "eighteen": "18", "nineteen": "19", "twenty": "20",
    }
    number = r"(?:\d+|zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty)"
    match = re.search(
        rf"\b(?:(at least|minimum(?: of)?|more than|over|up to|between)\s+)?({number})\s*(?:(?:-|to|and)\s*({number})\s*)?(?:\+\s*)?(years?|months?)\b",
        text.casefold(),
    )
    if not match:
        return None
    qualifier, low, high, unit = match.groups()
    low = number_words.get(low, low)
    high = number_words.get(high, high or "") if high else ""
    return (" ".join((qualifier or "").split()), low, high, unit.rstrip("s"))


def _claim_context(text: str, token: str, radius: int = 6) -> list[str]:
    tokens = [value.casefold() for value in _TOKEN.findall(text)]
    target = token.casefold()
    return [" ".join(tokens[max(0, index - radius):index + radius + 1]) for index, value in enumerate(tokens) if value == target]


def _contradicts_polarity_or_modality(claim: str, evidence: str, shared: set[str]) -> bool:
    negation = re.compile(r"\b(?:not|never|no|without|isn't|aren't|doesn't|don't|cannot|can't|optional|not required)\b")
    required = re.compile(r"\b(?:required|requires?|must|mandatory|need to|minimum)\b")
    preferred = re.compile(r"\b(?:preferred|nice to have|bonus|optional|desirable|plus)\b")
    for token in shared:
        claim_contexts = _claim_context(claim, token)
        evidence_contexts = _claim_context(evidence, token)
        if not claim_contexts or not evidence_contexts:
            continue
        claim_negated = any(negation.search(value) for value in claim_contexts)
        evidence_negated = any(negation.search(value) for value in evidence_contexts)
        if claim_negated != evidence_negated:
            return True
        claim_required = any(required.search(value) for value in claim_contexts)
        claim_preferred = any(preferred.search(value) for value in claim_contexts)
        evidence_required = any(required.search(value) for value in evidence_contexts)
        evidence_preferred = any(preferred.search(value) for value in evidence_contexts)
        if claim_required and evidence_preferred and not evidence_required:
            return True
        if claim_preferred and evidence_required and not claim_required:
            return True
    return False


def claim_sources_are_sufficient(
    statement: str,
    evidence: list[EvidenceSegment],
    registry: dict[str, EvidenceSegment] | None = None,
) -> bool:
    """Require both sides of a preference comparison and source data for job facts."""
    sources = {item.source for item in evidence}
    ids = {item.id for item in evidence}
    texts = [item.text for item in evidence]
    supported_by_one_passage = any(
        statement_is_supported(statement, item.text)
        or _structured_evidence_supports(statement, item)
        for item in evidence
    )
    # Long model-written claims often contain a valid typed Jev status plus a
    # short explanation. Typed evidence is checked against its exact value above;
    # free-text source passages still need an explicit lexical connection.
    if not supported_by_one_passage and not statement_is_supported(statement, texts):
        return False

    # When a claim explicitly invokes a typed value, a citation to that value must
    # agree with the prose. This rejects metadata and Jev citations used as labels
    # without requiring the model to repeat the database field name verbatim.
    for item in evidence:
        if item.id.startswith(("job:", "jev:")) or item.id == "profile:no-consented-cv":
            if not _structured_evidence_supports(statement, item):
                return False

    folded = statement.casefold()
    preference_context = (
        "preference", "preferred", "your interest", "your goal", "user's interest",
        "user's goal", "candidate's interest", "candidate's goal", "stated interest",
        "stated goal", "career direction", "role preference",
    )
    has_preference_context = any(term in folded for term in preference_context)
    is_preference_comparison = has_preference_context and bool(re.search(
        r"\b(?:match(?:es)?|align(?:s|ed)?|overlap(?:s)?|consistent with|suits|supports?|while|whereas|compared with|compared to|versus)\b",
        folded,
    ))
    candidate_claim = bool(re.search(
        r"\b(?:you (?:have|possess|know|use|built|developed|used|worked|are proficient|are experienced|are qualified)|your (?:[\w+#-]+\s+){0,5}(?:skills?|experience|background|projects?|internships?|research|applications?|workflows?|instrumentation)\b|you(?:'ve| have) worked|candidate has|candidate is experienced)",
        folded,
    ))
    # A statement that explicitly says evidence is unavailable does not assert
    # the candidate possesses the named experience.
    candidate_unknown = "profile:no-consented-cv" in ids and bool(re.search(
        r"\b(?:unknown|unverified|not (?:established|documented|confirmed|provided|verified)|cannot be (?:established|confirmed|verified))\b",
        folded,
    )) and not bool(re.search(r"\b(?:you (?:have|built|developed|used|know)|your (?:[\w+#-]+\s+){0,5}(?:projects?|experience|skills?)\s+(?:demonstrates?|shows?|includes?|provides?|aligns?))\b", folded))
    if candidate_claim and not candidate_unknown and "cv" not in sources:
        return False
    # Explicit references to the CV describe personal evidence, even when the
    # model writes "your CV lists ..." instead of "you have ...". Jev status
    # is never evidence that the CV contains (or lacks) a particular skill.
    cv_fact = bool(re.search(r"\b(?:your|the|candidate(?:'s)?)\s+(?:cv|resume)\b", folded))
    cv_unavailable = "profile:no-consented-cv" in ids and bool(re.search(
        r"\b(?:no|without|unavailable|not (?:supplied|provided))\b", folded,
    ))
    if cv_fact and not cv_unavailable and "cv" not in sources:
        return False
    if cv_fact and re.search(r"\b(?:role|job|employer|position)\b", folded) and not ({"jd", "job"} & sources):
        return False
    # An explicit comparison to the job description requires an actual JD
    # citation even when CV text or a Jev assessment overlaps lexically.
    if re.search(r"\b(?:jd(?:'s)?|job description(?:'s)?)\b", folded) and "jd" not in sources:
        return False
    if re.search(r"\b(?:cover letter|application)\b", folded) and re.search(
        r"\b(?:highlight|emphasi[sz]e|showcase|center|feature)\b", folded,
    ) and not ({"cv", "profile"} & sources):
        return False
    candidate_comparison = candidate_claim and bool(re.search(
        r"\b(?:align(?:s|ed)?|match(?:es|ed)?|relevant|transferable|foundation|prepares?|applies|applicable)\b",
        folded,
    ))
    if candidate_comparison and not ({"jd", "job"} & sources):
        return False
    # Specific technologies and activities attributed to the candidate must be
    # present in cited CV evidence, not merely in the job posting. Limit this to
    # candidate-side clauses so a transferable comparison can name different JD
    # concepts without asserting the candidate possesses them.
    candidate_part = re.split(r"\byour\b", folded, maxsplit=1)
    if len(candidate_part) == 2 and "cv" in sources:
        candidate_text = candidate_part[1]
        cv_text = " ".join(item.text.casefold() for item in evidence if item.source == "cv")
        for term in ("fastapi", "docker", "python", "sql", "github", "git", "automation", "testing", "observability"):
            pattern = rf"(?<![\w]){re.escape(term)}(?![\w])"
            if re.search(pattern, candidate_text) and not re.search(pattern, cv_text):
                return False
        if re.search(r"\b(?:align(?:s|ed)?|match(?:es|ed)?|relevant|maps?)\b", folded) and re.search(r"\btesting\b", candidate_part[0]) and not re.search(r"\b(?:test(?:s|ed|ing)?|pytest)\b", cv_text):
            return False
        # A skills inventory documents familiarity, not having deployed a system.
        if re.search(r"\bdeployment experience\b", candidate_text) and not re.search(
            r"\b(?:deploy(?:ed|ing)|deployment experience)\b", cv_text,
        ):
            return False
    if is_preference_comparison:
        if "preferences" not in sources or not ({"jd", "job", "cv", "jev"} & sources):
            return False

    role_interest_claim = is_preference_comparison and any(
        term in folded for term in ("role preference", "career direction", "desired work", "work interest", "role title", "career goal")
    )
    if role_interest_claim:
        title = registry.get("job:title") if registry else None
        substantive_jd = [
            item for item in evidence
            if item.source == "jd" and (title is None or item.text != title.text)
        ]
        # A title can establish what the vacancy is called, but a title match
        # cannot establish career fit. Require a relevant substantive JD passage.
        if not any(statement_is_supported(statement, item.text) for item in substantive_jd):
            return False

    if _mentions_employer_fact(statement):
        employer = registry.get("job:company") if registry else next((item for item in evidence if item.id == "job:company"), None)
        job_employer_supported = bool(employer and employer.id in ids and _structured_evidence_supports(statement, employer))
        mentioned = re.search(r"\bat\s+(?!least\b)([A-Z][A-Za-z0-9&.'-]*(?:\s+[A-Z][A-Za-z0-9&.'-]*){0,5})", statement)
        cv_employer_supported = bool(mentioned and any(
            item.source == "cv" and _value_appears(item.text, mentioned.group(1)) for item in evidence
        ))
        if not job_employer_supported and not cv_employer_supported:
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
    mentions_location = _mentions_location_fact(statement) or any(term in folded for term in location_terms) or mentions_preferred_location or mentions_job_location
    cited_job_location_matches = bool(job_locations)
    cited_jd_location_matches = any(
        len(_meaningful_tokens(location) & _meaningful_tokens(text)) >= 1
        for location in (*known_preference_locations, *known_job_locations) for text in jd_texts
    ) or any(
        _mentions_location_fact(text)
        and bool(_meaningful_tokens(statement) & _meaningful_tokens(text))
        for text in jd_texts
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

    # "Intern" can be a seniority preference. Only explicit "internship" says
    # the vacancy's employment form.
    employment_terms = ("internship", "full-time", "part-time", "contract", "employment type")
    if any(term in folded for term in employment_terms) and "job:employment_type" not in ids:
        jd_supports_type = "jd" in sources and any(
            any(term in text.casefold() for term in employment_terms if term != "employment type")
            for item in evidence if item.source == "jd" for text in [item.text]
        )
        if not jd_supports_type:
            return False
    employment_preference_claim = (
        ("employment type" in folded or "employment preference" in folded)
        or bool(re.search(r"\b(?:preferred|preference for|prefers?)\s+(?:an?\s+)?internship\b|\binternship\s+(?:employment\s+)?preference\b", folded))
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
    for key in ("decision", "overall_fit", "career_alignment", "qualification_alignment", "qualification_evidence_status", "confidence"):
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
    if _mentions_location_fact(statement):
        for evidence_id in ("job:location", "preferences:location"):
            if evidence_id in seen:
                required.add(evidence_id)
    if any(term in folded for term in ("internship", "full-time", "part-time", "contract", "employment type")):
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
