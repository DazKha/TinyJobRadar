"""Deterministic normalization, identity hints, and discovery ordering."""

from __future__ import annotations

import hashlib
import html
import re
import unicodedata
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
    """Fingerprint corroborating fields; missing employer/location stays unresolved."""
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
) -> tuple[int, str]:
    """Lower is sooner; URL is the stable tie-breaker for deterministic paging."""
    try:
        url = normalize_url(candidate.get("job_url") or candidate.get("url") or "")
    except ValueError:
        url = str(candidate.get("job_url") or candidate.get("url") or "")
    ext = external_identity(candidate)
    if url in unresolved_urls:
        band = 1
    elif url not in known_urls and (ext is None or ext not in known_external_ids):
        band = 0
    elif candidate.get("posted_at") and candidate.get("posted_at_source") in {
        "ats_api", "schema_date_posted", "visible_text"
    }:
        band = 2
    elif candidate.get("source_updated_at") or candidate.get("updated_at"):
        band = 3
    elif revalidation_due:
        band = 4
    else:
        band = 5
    return band, url
