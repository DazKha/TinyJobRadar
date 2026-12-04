from __future__ import annotations

import hashlib
import ipaddress
import json
import re
import socket
from datetime import date, datetime, timedelta
from html import unescape
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit


TRACKING_KEYS = {"fbclid", "gclid", "dclid", "msclkid", "mc_cid", "mc_eid"}


def canonicalize_url(url: str) -> str:
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower()
    if scheme not in {"http", "https"}:
        raise ValueError("Only HTTP and HTTPS URLs are supported")
    if not parts.hostname or parts.username or parts.password:
        raise ValueError("URL must have a public hostname and no embedded credentials")
    host = parts.hostname.lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    port = parts.port
    netloc = host if not port or (scheme == "http" and port == 80) or (scheme == "https" and port == 443) else f"{host}:{port}"
    query = []
    for key, value in parse_qsl(parts.query, keep_blank_values=True):
        low = key.lower()
        if low in TRACKING_KEYS or low.startswith("utm_") or low.startswith("pk_"):
            continue
        query.append((key, value))
    query.sort(key=lambda pair: (pair[0].lower(), pair[1]))
    path = re.sub(r"/{2,}", "/", parts.path or "/")
    if path != "/":
        path = path.rstrip("/")
    return urlunsplit((scheme, netloc, path, urlencode(query, doseq=True), ""))


def external_identity(url: str) -> tuple[str, str] | tuple[None, None]:
    """Extract a namespaced SmartRecruiters requisition id when present."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    segments = [unquote(segment) for segment in parts.path.split("/") if segment]
    if host.endswith("smartrecruiters.com") and len(segments) >= 2:
        employer = re.sub(r"[^a-z0-9]+", "-", segments[0].casefold()).strip("-")
        match = re.match(r"(\d{6,})", segments[1])
        if employer and match:
            return f"smartrecruiters.com:{employer}", match.group(1)
    return None, None


def validate_public_url(url: str, resolve_dns: bool = True) -> str:
    canonical = canonicalize_url(url)
    host = urlsplit(canonical).hostname or ""
    if host in {"localhost", "localhost.localdomain"} or host.endswith((".local", ".internal", ".localhost", ".test")):
        raise ValueError("Private and local URLs are not allowed")
    try:
        ip = ipaddress.ip_address(host)
        if not ip.is_global:
            raise ValueError("Private and local IP addresses are not allowed")
    except ValueError as exc:
        if "not allowed" in str(exc):
            raise
    else:
        return canonical
    if resolve_dns:
        try:
            addresses = {item[4][0] for item in socket.getaddrinfo(host, None)}
        except socket.gaierror as exc:
            raise ValueError("Source hostname could not be resolved") from exc
        if not addresses or any(not ipaddress.ip_address(addr).is_global for addr in addresses):
            raise ValueError("Source resolves to a private or local address")
    return canonical


def normalize_text(value: str | None) -> str:
    value = unescape(value or "").lower()
    value = re.sub(r"https?://\S+", " ", value)
    value = re.sub(r"[^\w+#.]+", " ", value, flags=re.UNICODE)
    return " ".join(value.split())


def sha256_json(value) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def content_fingerprint(title: str, company: str, location: str | None, employment_type: str | None, description: str) -> str:
    substantive = normalize_text(description)
    return sha256_json({
        "title": normalize_text(title),
        "company": normalize_text(company),
        "location": normalize_text(location),
        "employment_type": normalize_text(employment_type),
        "description": substantive,
    })


ISO_DATE = re.compile(r"\b(20\d{2}-\d{2}-\d{2})\b")
VISIBLE_DATE = re.compile(
    r"(?i)\b(?:date\s+posted|posted\s+on|posted|published\s+on|published|job\s+posted)\s*[:\-]?\s*"
    r"((?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+\d{1,2},?\s+20\d{2}|\d{1,2}\s+(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+20\d{2}|20\d{2}-\d{2}-\d{2}|\d+\s+(?:days?|weeks?|months?)\s+ago|today|yesterday)"
)
DATE_FORMATS = ("%B %d, %Y", "%b %d, %Y", "%B %d %Y", "%b %d %Y", "%d %B %Y", "%d %b %Y", "%Y-%m-%d")
DATE_VALUE = (
    r"(?:(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|"
    r"Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+\d{1,2},?\s+20\d{2}|"
    r"\d{1,2}\s+(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|"
    r"Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+20\d{2}|"
    r"20\d{2}-\d{2}-\d{2}|\d+\s+(?:days?|weeks?|months?)\s+ago|today|yesterday)"
)
EMPLOYER_POSTED = re.compile(rf"(?i)\bemployer\s+posted\s*[:\-]?\s*({DATE_VALUE})")
EXPLICIT_POSTED = re.compile(rf"(?i)\b(?:date\s+posted|posted\s+on|posted|published\s+on|published|job\s+posted)\s*[:\-]?\s*({DATE_VALUE})")


def _parse_date(raw: str, observed_at: datetime) -> tuple[date | None, str | None]:
    cleaned = raw.strip().replace(",", ",")
    low = cleaned.lower()
    if low == "today":
        return observed_at.date(), "medium"
    if low == "yesterday":
        return (observed_at - timedelta(days=1)).date(), "medium"
    relative = re.fullmatch(r"(\d+)\s+(day|days|week|weeks|month|months)\s+ago", low)
    if relative:
        amount = int(relative.group(1))
        unit = relative.group(2)
        days = amount * (7 if unit.startswith("week") else 30 if unit.startswith("month") else 1)
        return (observed_at - timedelta(days=days)).date(), "medium"
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt).date(), "high"
        except ValueError:
            pass
    return None, None


def extract_posted_date(text: str, observed_at: datetime) -> dict:
    # JobPosting.datePosted is explicit publication evidence; generic page modified dates are ignored.
    schema = re.search(r'(?is)["\']datePosted["\']\s*:\s*["\']([^"\']+)', text)
    if schema:
        raw = schema.group(1).strip()
        parsed = _date_from_iso_datetime(raw)
        if parsed:
            return {"posted_at": parsed, "posted_at_raw": raw, "posted_at_source": "schema_jobposting", "posted_at_confidence": "high"}
    # Related-job panels often repeat fresh dates. Only inspect the current posting block.
    posting_text = re.split(r"(?i)\b(?:similar jobs|related jobs|you may also like|recommended jobs)\b", text, maxsplit=1)[0][:18000]
    employer_posted = EMPLOYER_POSTED.search(posting_text)
    if employer_posted:
        raw = employer_posted.group(1).strip()
        parsed, confidence = _parse_date(raw, observed_at)
        if parsed:
            return {"posted_at": parsed, "posted_at_raw": raw, "posted_at_source": "visible_text", "posted_at_confidence": confidence}
    visible = EXPLICIT_POSTED.search(posting_text) or VISIBLE_DATE.search(posting_text)
    if visible:
        raw = visible.group(1).strip()
        parsed, confidence = _parse_date(raw, observed_at)
        if parsed:
            return {"posted_at": parsed, "posted_at_raw": raw, "posted_at_source": "visible_text", "posted_at_confidence": confidence}
    iso = ISO_DATE.search(posting_text)
    if iso and re.search(r"(?i)(posted|published|date\s+posted)", posting_text[max(0, iso.start()-80):iso.end()+30]):
        parsed, confidence = _parse_date(iso.group(1), observed_at)
        if parsed:
            return {"posted_at": parsed, "posted_at_raw": iso.group(1), "posted_at_source": "visible_text", "posted_at_confidence": confidence}
    return {"posted_at": None, "posted_at_raw": None, "posted_at_source": None, "posted_at_confidence": None}


def _date_from_iso_datetime(raw: str) -> date | None:
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        return None


def relative_freshness(posted_at: str | date | None, observed_at: datetime, window_days: int = 30) -> str:
    if not posted_at:
        return "unknown_publication_date"
    parsed = date.fromisoformat(posted_at) if isinstance(posted_at, str) else posted_at
    age = (observed_at.date() - parsed).days
    if age < -1:
        return "unknown_publication_date"
    if age <= window_days:
        return "recently_posted"
    return "older_posting"
