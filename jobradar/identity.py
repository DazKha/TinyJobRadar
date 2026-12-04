"""Deterministic normalization, identity hints, and discovery ordering."""

from __future__ import annotations

import hashlib
import html
import os
import re
import unicodedata
from datetime import date, datetime, timezone
from difflib import SequenceMatcher
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

NORMALIZATION_VERSION = "jd-normalize-v1"

_TRACKING_KEYS = {"fbclid", "gclid", "trk", "trackingid", "refid"}
_BOILERPLATE_LINE = re.compile(
    r"^(?:home|careers?|search jobs?|privacy policy|terms (?:of use|and conditions)|"
    r"cookie (?:settings|preferences)|share this (?:job|role)|apply now)$",
    re.IGNORECASE,
)


def normalize_url(value: str) -> str:
    """Remove recognized tracking parameters while preserving requisition keys."""
    if not isinstance(value, str):
        raise ValueError("URL required")
    parsed = urlsplit(value.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Public HTTP(S) URL required")
    host = parsed.hostname.rstrip(".").encode("idna").decode("ascii").lower()
    query = [
        (key, val)
        for key, val in parse_qsl(parsed.query, keep_blank_values=True)
        if not key.lower().startswith("utm_") and key.lower() not in _TRACKING_KEYS
    ]
    return urlunsplit((parsed.scheme.lower(), host, parsed.path or "/", urlencode(sorted(query)), ""))


def normalize_text(value: object) -> str:
    text = html.unescape(str(value or ""))
    text = re.sub(r"<(script|style|noscript)\b[^>]*>.*?</\1\s*>", " ", text, flags=re.I | re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    text = unicodedata.normalize("NFKC", text)
    lines = []
    for line in text.replace("\r", "\n").split("\n"):
        clean = re.sub(r"^\s{0,3}#{1,6}\s*", "", line).strip(" \t-*|•")
        if clean and not _BOILERPLATE_LINE.fullmatch(clean):
            lines.append(clean)
    return re.sub(r"\s+", " ", " ".join(lines)).strip().casefold()


def stable_hash(value: object) -> str:
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()


def content_fingerprint(description: object) -> str:
    return stable_hash(f"{NORMALIZATION_VERSION}\0{normalize_text(description)}")


def normalized_employer(value: object) -> str:
    text = normalize_text(value)
    text = re.sub(r"\b(?:incorporated|corporation|limited|ltd|inc|llc|plc|company|co)\b", " ", text)
    return re.sub(r"\s+", " ", text).strip(" .,-")


def normalized_location(value: object) -> str:
    return normalize_text(value).replace("viet nam", "vietnam")


def exact_identity_fingerprint(candidate: dict) -> str | None:
    """Fingerprint matching content for review; it is not proof of vacancy identity."""
    company = normalized_employer(candidate.get("company"))
    title = normalize_text(candidate.get("title"))
    location = normalized_location(candidate.get("location"))
    description = normalize_text(candidate.get("description"))
    if not company or not title or not location or len(description) < 80:
        return None
    fields = "\0".join(
        (company, title, location, normalize_text(candidate.get("employment_type")), description)
    )
    return stable_hash(f"{NORMALIZATION_VERSION}\0{fields}")


def external_identity(candidate: dict) -> tuple[str, str] | None:
    namespace = normalize_text(candidate.get("external_namespace"))
    external_id = re.sub(r"\s+", "", str(candidate.get("external_id") or "")).casefold()
    if not namespace or not external_id or len(namespace) > 160 or len(external_id) > 200:
        return None
    return namespace, external_id


def has_distinct_external_ids(left: dict, right: dict) -> bool:
    a, b = external_identity(left), external_identity(right)
    return bool(a and b and a != b)


def verified_posting_ordinal(candidate: dict) -> int | None:
    """Return a date rank only for recognized, source-backed posting dates."""
    if candidate.get("posted_at_source") not in {"ats_api", "schema_date_posted", "visible_text"}:
        return None
    if candidate.get("posted_at_confidence") not in {"high", "medium"}:
        return None
    raw = str(candidate.get("posted_at") or "").strip()
    if not raw:
        return None
    try:
        parsed_date = date.fromisoformat(raw[:10])
    except ValueError:
        try:
            parsed_date = datetime.fromisoformat(raw.replace("Z", "+00:00")).date()
        except ValueError:
            return None
    return parsed_date.toordinal()


def _deferred_queue_age_hours(candidate: dict) -> float:
    raw = str(candidate.get("queue_discovered_at") or "").strip()
    if not raw:
        return 0.0
    try:
        discovered = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return 0.0
    if discovered.tzinfo is None:
        discovered = discovered.replace(tzinfo=timezone.utc)
    try:
        promotion_hours = float(os.getenv("JOBRADAR_DEFERRED_PROMOTION_HOURS", "24"))
    except (TypeError, ValueError):
        promotion_hours = 24.0
    promotion_hours = min(720.0, max(1.0, promotion_hours))
    age_hours = (datetime.now(timezone.utc) - discovered.astimezone(timezone.utc)).total_seconds() / 3600
    return age_hours if age_hours >= promotion_hours else 0.0


def _shingles(value: object, width: int = 3) -> set[str]:
    tokens = normalize_text(value).split()
    if not tokens:
        return set()
    if len(tokens) < width:
        return {" ".join(tokens)}
    return {" ".join(tokens[index:index + width]) for index in range(len(tokens) - width + 1)}


def content_similarity(left: object, right: object) -> float:
    a, b = _shingles(left), _shingles(right)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def near_duplicate_score(left: dict, right: dict) -> float | None:
    """Return a review hint only within a plausible employer/title/location group."""
    if has_distinct_external_ids(left, right):
        return None
    if normalized_employer(left.get("company")) != normalized_employer(right.get("company")):
        return None
    if normalized_location(left.get("location")) != normalized_location(right.get("location")):
        return None
    left_title, right_title = normalize_text(left.get("title")), normalize_text(right.get("title"))
    if not left_title or not right_title:
        return None
    title_ratio = SequenceMatcher(None, left_title, right_title, autojunk=False).ratio()
    if title_ratio < 0.82:
        return None
    description_ratio = content_similarity(left.get("description"), right.get("description"))
    if description_ratio < 0.72:
        return None
    return round(0.35 * title_ratio + 0.65 * description_ratio, 4)


def candidate_priority(
    candidate: dict,
    known_urls: set[str],
    known_external_ids: set[tuple[str, str]],
    unresolved_urls: set[str],
    revalidation_due: bool = False,
) -> tuple[int, str, int, str]:
    """Lower is sooner; preserve queue order, then prefer verified recent dates."""
    try:
        url = normalize_url(candidate.get("job_url") or candidate.get("url") or "")
    except ValueError:
        url = str(candidate.get("job_url") or candidate.get("url") or "")
    ext = external_identity(candidate)
    queue_age_hours = _deferred_queue_age_hours(candidate)
    if url in unresolved_urls:
        band = 1
    elif queue_age_hours:
        # Aged overflow gets a service slot so a steady stream of fresh results
        # cannot defer the same posting forever.
        band = -1
    elif url not in known_urls and (ext is None or ext not in known_external_ids):
        band = 0
    elif verified_posting_ordinal(candidate) is not None:
        band = 2
    elif candidate.get("source_updated_at") or candidate.get("updated_at"):
        band = 3
    elif revalidation_due:
        band = 4
    else:
        band = 5
    ordinal = verified_posting_ordinal(candidate)
    recency_rank = -ordinal if ordinal is not None else 0
    # Queue age is a fairness tie-breaker. Fresh arrivals cannot repeatedly
    # overtake older deferred work, while jobs within the same queue slot still
    # prefer verified recent posting dates.
    queue_rank = str(candidate.get("queue_discovered_at") or "9999")
    return band, queue_rank, recency_rank, url
