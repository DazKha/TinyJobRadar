from __future__ import annotations

import hashlib
import ipaddress
import json
import re
import socket
import unicodedata
from datetime import date, datetime, timezone
from html import unescape
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit


TRACKING_KEYS = {"fbclid", "gclid", "dclid", "msclkid", "mc_cid", "mc_eid"}
FACT_NORMALIZATION_VERSION = "fact-text-v2"
CONTENT_FINGERPRINT_VERSION = "content-v2"
VACANCY_IDENTITY_VERSION = "vacancy-identity-v2"


def canonicalize_url(url: str) -> str:
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower()
    if scheme not in {"http", "https"}:
        raise ValueError("Only HTTP and HTTPS URLs are supported")
    if not parts.hostname or parts.username or parts.password:
        raise ValueError("URL must have a public hostname and no embedded credentials")
    host = parts.hostname.lower().rstrip(".")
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


def external_identity(
    url: str,
    structured_identifier: str | None = None,
    identifier_name: str | None = None,
    employer_name: str | None = None,
) -> tuple[str, str] | tuple[None, None]:
    """Return only strong, employer-scoped requisition identity evidence."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    segments = [unquote(segment) for segment in parts.path.split("/") if segment]
    if host.endswith("smartrecruiters.com") and len(segments) >= 2:
        employer = re.sub(r"[^a-z0-9]+", "-", segments[0].casefold()).strip("-")
        match = re.match(r"(\d{6,})", segments[1])
        if employer and match:
            return f"smartrecruiters.com:{employer}", match.group(1)
    if structured_identifier:
        value = " ".join(str(structured_identifier).split()).strip()
        if 1 <= len(value) <= 160 and not re.fullmatch(r"(?i)(job|jobs|vacancy|position|unknown|none|null)", value):
            company = re.sub(r"[^a-z0-9]+", "-", normalize_text(employer_name).casefold()).strip("-") if employer_name else ""
            provider = re.sub(r"[^a-z0-9]+", "-", normalize_text(identifier_name).casefold()).strip("-") if identifier_name else "jobposting"
            host_scope = (parts.hostname or "").lower().rstrip(".")
            if company and host_scope:
                return f"structured-v2:{host_scope}:{company}:{provider}", value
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
    """Normalize factual text without erasing punctuation that changes meaning."""
    value = unicodedata.normalize("NFKC", unescape(value or "")).casefold()
    value = re.sub(r"https?://[^\s)\]>]+", " <url> ", value)
    return " ".join(value.split())


def legacy_normalize_text(value: str | None) -> str:
    """Reproduce v1 normalization only to validate a safe historical-cache promotion."""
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
        "version": CONTENT_FINGERPRINT_VERSION,
        "title": normalize_text(title),
        "company": normalize_text(company),
        "location": normalize_text(location),
        "employment_type": normalize_text(employment_type),
        "description": substantive,
    })


def legacy_content_fingerprint(title: str, company: str, location: str | None, employment_type: str | None, description: str) -> str:
    return sha256_json({
        "title": legacy_normalize_text(title),
        "company": legacy_normalize_text(company),
        "location": legacy_normalize_text(location),
        "employment_type": legacy_normalize_text(employment_type),
        "description": legacy_normalize_text(description),
    })


def extract_posted_date(text: str, observed_at: datetime, **kwargs) -> dict:
    """Backward-compatible import; publication evidence rules live in their focused parser."""
    from services.publication_dates import extract_posted_date as extract

    return extract(text, observed_at, **kwargs)


def observation_date(observed_at: datetime) -> date:
    """Use the configured user timezone when anchoring and classifying date-only evidence."""
    from zoneinfo import ZoneInfo

    from config import settings

    if observed_at.tzinfo is None:
        observed_at = observed_at.replace(tzinfo=timezone.utc)
    try:
        return observed_at.astimezone(ZoneInfo(settings.timezone)).date()
    except Exception:
        return observed_at.astimezone(timezone.utc).date()


def relative_freshness(posted_at: str | date | None, observed_at: datetime, window_days: int = 30) -> str:
    if not posted_at:
        return "unknown_publication_date"
    parsed = date.fromisoformat(posted_at) if isinstance(posted_at, str) else posted_at
    age = (observation_date(observed_at) - parsed).days
    if age < 0:
        return "unknown_publication_date"
    if age <= window_days:
        return "recently_posted"
    return "older_posting"
