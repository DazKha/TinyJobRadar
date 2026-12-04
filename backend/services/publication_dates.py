from __future__ import annotations

import json
import re
import unicodedata
import calendar
from datetime import date, datetime, timedelta
from html import unescape
from html.parser import HTMLParser
from urllib.parse import urljoin

from services.identity import canonicalize_url, observation_date


EN_MONTH = r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
DATE_VALUE = rf"(?:20\d{{2}}-\d{{1,2}}-\d{{1,2}}|\d{{1,2}}[/.\-]\d{{1,2}}[/.\-]20\d{{2}}|{EN_MONTH}\.?\s+\d{{1,2}},?\s+20\d{{2}}|\d{{1,2}}\s+{EN_MONTH}\.?\s+20\d{{2}}|\d{{1,2}}\s+(?:thg\.?|thang)\s*\d{{1,2}}(?:\s*,?\s*|\s+nam\s+)20\d{{2}}|\d+\s+(?:days?|weeks?|months?)\s+ago|\d+\s+(?:ngay|tuan|thang)\s+truoc|today|yesterday|hom\s+nay|hom\s+qua)"
POSTED_LABEL = re.compile(
    rf"(?i)(?:date\s+posted|job\s+posted|posted\s+on|posted|published\s+on|published|employer\s+posted|"
    rf"ngay\s+dang(?:\s+tuyen|\s+tin)?|dang(?:\s+tuyen|\s+ngay)?|duoc\s+dang)\s*[:：\-]?\s*({DATE_VALUE})"
)
DATE_FORMATS = (
    "%B %d, %Y", "%b %d, %Y", "%B %d %Y", "%b %d %Y",
    "%B. %d, %Y", "%b. %d, %Y", "%d %B %Y", "%d %b %Y", "%Y-%m-%d",
)


class _HTMLEvidenceParser(HTMLParser):
    BLOCK_TAGS = {"address", "article", "br", "dd", "div", "dl", "dt", "h1", "h2", "h3", "h4", "li", "main", "p", "section", "tr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.visible: list[str] = []
        self.jsonld: list[str] = []
        self.metadata: dict[str, list[str]] = {}
        self.microdata_dates: list[str] = []
        self.microdata_identifiers: list[str] = []
        self.language: str | None = None
        self._skip: list[str] = []
        self._script_type: str | None = None
        self._script_parts: list[str] = []
        self._jobposting_depth: int | None = None
        self._depth = 0
        self._tags: list[str] = []

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        attrs = {key.lower(): value or "" for key, value in attrs}
        self._depth += 1
        self._tags.append(tag)
        if tag in self.BLOCK_TAGS and not self._skip:
            self.visible.append("\n")
        if tag == "html" and attrs.get("lang"):
            self.language = attrs["lang"]
        if tag in {"script", "style", "noscript"}:
            self._skip.append(tag)
        if tag == "script":
            self._script_type = attrs.get("type", "").lower()
            self._script_parts = []
        if tag == "meta":
            key = (attrs.get("property") or attrs.get("name") or attrs.get("itemprop") or "").casefold()
            content = attrs.get("content", "").strip()
            if key and content:
                self.metadata.setdefault(key, []).append(content)
        if "jobposting" in attrs.get("itemtype", "").casefold() and "itemscope" in attrs:
            self._jobposting_depth = self._depth
        in_jobposting = self._jobposting_depth is not None
        if in_jobposting and attrs.get("itemprop", "").casefold() == "dateposted":
            value = attrs.get("datetime") or attrs.get("content") or attrs.get("value")
            if value:
                self.microdata_dates.append(value.strip())
        if in_jobposting and attrs.get("itemprop", "").casefold() == "identifier":
            value = attrs.get("content") or attrs.get("value")
            if value:
                self.microdata_identifiers.append(value.strip())

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag == "script" and self._script_type in {"application/ld+json", "application/json+ld"}:
            value = "".join(self._script_parts).strip()
            if value:
                self.jsonld.append(value)
        if tag in self._skip:
            self._skip.remove(tag)
        while self._tags:
            popped = self._tags.pop()
            if popped == tag and self._jobposting_depth == self._depth:
                self._jobposting_depth = None
            self._depth = max(0, self._depth - 1)
            if popped == tag:
                break
        if tag in self.BLOCK_TAGS and not self._skip:
            self.visible.append("\n")
        if tag == "script":
            self._script_type = None
            self._script_parts = []

    def handle_data(self, data):
        if self._script_type in {"application/ld+json", "application/json+ld"}:
            self._script_parts.append(data)
        elif not self._skip:
            value = " ".join(data.split())
            if value:
                self.visible.append(value)


def inspect_html(value: str) -> dict:
    parser = _HTMLEvidenceParser()
    try:
        parser.feed(value or "")
        parser.close()
    except Exception:
        pass
    return {
        "visible_text": " ".join(parser.visible),
        "jsonld": parser.jsonld,
        "metadata": parser.metadata,
        "microdata_dates": parser.microdata_dates,
        "microdata_identifiers": parser.microdata_identifiers,
        "language": parser.language,
    }


def _jsonld_job_postings(html: str) -> list[dict]:
    page = inspect_html(html)
    matches: list[dict] = []

    def walk(item):
        if isinstance(item, dict):
            types = item.get("@type", [])
            types = [types] if isinstance(types, str) else types if isinstance(types, list) else []
            if any(str(value).rsplit("/", 1)[-1].casefold() == "jobposting" for value in types):
                matches.append(item)
            for child in item.values():
                walk(child)
        elif isinstance(item, list):
            for child in item:
                walk(child)

    for payload in page["jsonld"]:
        try:
            walk(json.loads(payload))
        except (TypeError, json.JSONDecodeError):
            continue
    return matches


def _fold_vietnamese(value: str) -> str:
    value = value.replace("đ", "d").replace("Đ", "D")
    return "".join(char for char in unicodedata.normalize("NFD", value) if unicodedata.category(char) != "Mn")


def _parse_date(raw: str, observed_at: datetime, locale: str | None = None) -> tuple[date | None, str | None, bool]:
    cleaned = " ".join(unescape(raw).strip().replace("\u00a0", " ").split()).rstrip(".,")
    low = _fold_vietnamese(cleaned).casefold()
    relative_en = re.fullmatch(r"(\d+)\s+(day|days|week|weeks|month|months)\s+ago", low)
    relative_vi = re.fullmatch(r"(\d+)\s+(ngay|tuan|thang)\s+truoc", low)
    anchor_date = observation_date(observed_at)
    if low in {"today", "hom nay"}:
        return anchor_date, "medium", True
    if low in {"yesterday", "hom qua"}:
        return anchor_date - timedelta(days=1), "medium", True
    if relative_en or relative_vi:
        match = relative_en or relative_vi
        amount, unit = int(match.group(1)), match.group(2)
        if unit.startswith(("month", "thang")):
            month_index = anchor_date.year * 12 + anchor_date.month - 1 - amount
            year, month_index = divmod(month_index, 12)
            month = month_index + 1
            day_value = min(anchor_date.day, calendar.monthrange(year, month)[1])
            return date(year, month, day_value), "medium", True
        days = amount * (7 if unit.startswith(("week", "tuan")) else 1)
        return anchor_date - timedelta(days=days), "medium", True
    try:
        parsed = datetime.fromisoformat(cleaned.replace("Z", "+00:00")).date()
        return parsed, "high", False
    except ValueError:
        pass
    try:
        return date.fromisoformat(cleaned), "high", False
    except ValueError:
        pass
    numeric = re.fullmatch(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](20\d{2})", cleaned)
    if numeric:
        first, second, year = map(int, numeric.groups())
        if first > 12 and second <= 12:
            day_value, month = first, second
        elif second > 12 and first <= 12:
            month, day_value = first, second
        elif (locale or "").casefold().startswith("vi"):
            day_value, month = first, second
        else:
            return None, None, False
        try:
            return date(year, month, day_value), "high", False
        except ValueError:
            return None, None, False
    normalized = _fold_vietnamese(cleaned)
    normalized = re.sub(r"\bthg\.?\s*", "", normalized, flags=re.I)
    normalized = re.sub(r"\s+năm\s+", " ", normalized, flags=re.I)
    normalized = re.sub(r"\s+tháng\s+", " ", normalized, flags=re.I)
    normalized = " ".join(normalized.split())
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(normalized, fmt).date(), "high", False
        except ValueError:
            continue
    vn = re.fullmatch(r"(\d{1,2})\s+(?:thang\s+)?(\d{1,2})\s+(20\d{2})", normalized, re.I)
    if vn:
        day_value, month, year = map(int, vn.groups())
        try:
            return date(year, month, day_value), "high", False
        except ValueError:
            pass
    return None, None, False


def _posting_matches(posting: dict, url: str | None, titles: list[str]) -> bool:
    page_url = None
    if url:
        try:
            page_url = canonicalize_url(url)
        except ValueError:
            pass
    has_association_url = False
    for key in ("url", "mainEntityOfPage"):
        value = posting.get(key)
        for item in value if isinstance(value, list) else [value]:
            candidate_url = (item.get("@id") or item.get("url")) if isinstance(item, dict) else item
            if page_url and isinstance(candidate_url, str):
                has_association_url = True
                try:
                    if canonicalize_url(urljoin(url, candidate_url)) == page_url:
                        return True
                except ValueError:
                    continue
    if page_url and has_association_url:
        return False
    posting_title = " ".join(str(posting.get("title") or "").casefold().split())
    if not posting_title:
        return False
    for title in titles:
        title = " ".join(str(title or "").casefold().split())
        if title and (title == posting_title or title in posting_title or posting_title in title):
            return True
        left, right = set(title.split()), set(posting_title.split())
        if left and right and len(left & right) / min(len(left), len(right)) >= 0.85:
            return True
    return False


def _identifier(postings: list[dict], microdata: list[str]) -> tuple[str | None, str | None]:
    values: set[tuple[str, str]] = set()
    for posting in postings:
        raw = posting.get("identifier")
        if isinstance(raw, str):
            values.add((raw.strip(), "jobposting"))
        elif isinstance(raw, dict):
            value = raw.get("value") or raw.get("@id")
            if value is not None:
                values.add((str(value).strip(), str(raw.get("name") or "jobposting").strip()))
        elif isinstance(raw, list):
            for child in raw:
                if isinstance(child, dict) and child.get("value") is not None:
                    values.add((str(child["value"]).strip(), str(child.get("name") or "jobposting").strip()))
    values.update((value.strip(), "jobposting-microdata") for value in microdata if value.strip())
    values = {(value, name) for value, name in values if value}
    return next(iter(values)) if len(values) == 1 else (None, None)


def _page_metadata_date(value: str | None, observed_at: datetime, locale: str | None) -> tuple[str | None, str | None]:
    if not value:
        return None, None
    parsed, _, relative = _parse_date(value, observed_at, locale)
    if relative or not parsed:
        return None, value.strip()
    return parsed.isoformat(), value.strip()


def extract_posted_date(
    text: str,
    observed_at: datetime,
    *,
    page_url: str | None = None,
    page_title: str | None = None,
    candidate_title: str | None = None,
    page_published_date: str | None = None,
    locale: str | None = None,
) -> dict:
    """Use only vacancy-associated date evidence; TinyFetch's published_date remains page metadata."""
    is_html = "<" in (text or "") and ">" in (text or "")
    page = inspect_html(text) if is_html else {
        "visible_text": text or "", "jsonld": [], "metadata": {},
        "microdata_dates": [], "microdata_identifiers": [], "language": None,
    }
    locale = locale or page.get("language")
    postings = _jsonld_job_postings(text) if is_html else []
    associated = [item for item in postings if _posting_matches(item, page_url, [page_title or "", candidate_title or ""])]
    structured: list[tuple[str, str]] = []
    for item in associated:
        raw = item.get("datePosted")
        if isinstance(raw, str):
            structured.append((raw, "schema_jobposting"))
        elif isinstance(raw, list):
            structured.extend((value, "schema_jobposting") for value in raw if isinstance(value, str))
    if len(page.get("microdata_dates", [])) == 1:
        structured.extend((raw, "microdata_jobposting") for raw in page["microdata_dates"])

    evidence: list[dict] = []
    for raw, source in structured:
        parsed, confidence, relative = _parse_date(raw, observed_at, locale)
        if parsed:
            evidence.append({"date": parsed.isoformat(), "raw": raw, "source": source, "confidence": confidence, "relative": relative})

    body = re.split(r"(?i)\b(?:similar jobs|related jobs|you may also like|recommended jobs|cong viec tuong tu|viec lam lien quan)\b", page["visible_text"], maxsplit=1)[0][:24000]
    for match in POSTED_LABEL.finditer(_fold_vietnamese(body)):
        raw = match.group(1).strip()
        parsed, confidence, relative = _parse_date(raw, observed_at, locale)
        if parsed:
            evidence.append({"date": parsed.isoformat(), "raw": raw, "source": "visible_text_relative" if relative else "visible_text", "confidence": confidence, "relative": relative})

    unique_dates = {item["date"] for item in evidence}
    page_date, page_date_raw = _page_metadata_date(page_published_date, observed_at, locale)
    relation = "unconfirmed_page_metadata" if page_date else "unparsed_page_metadata" if page_date_raw else "unavailable"
    conflict = len(unique_dates) > 1
    future = False
    chosen = None
    if len(unique_dates) == 1 and evidence:
        only_date = date.fromisoformat(next(iter(unique_dates)))
        if only_date > observation_date(observed_at):
            conflict = future = True
        else:
            for source in ("schema_jobposting", "microdata_jobposting", "visible_text", "visible_text_relative"):
                chosen = next((item for item in evidence if item["source"] == source), None)
                if chosen:
                    break
            if chosen and page_date:
                relation = "corroborates_vacancy_date" if page_date == only_date.isoformat() else "page_date_differs_from_vacancy_date"
    if conflict:
        chosen = None
    identifier, identifier_name = _identifier(associated, page.get("microdata_identifiers", []))
    return {
        "posted_at": date.fromisoformat(chosen["date"]) if chosen else None,
        "posted_at_raw": chosen["raw"] if chosen else None,
        "posted_at_source": chosen["source"] if chosen else None,
        "posted_at_confidence": chosen["confidence"] if chosen else None,
        "posted_at_observed_at": observed_at.isoformat() if chosen and chosen["relative"] else None,
        "date_evidence": evidence,
        "publication_conflict": conflict,
        "future_publication_evidence": future,
        "page_metadata_published_date": page_date,
        "page_metadata_published_date_raw": page_date_raw,
        "page_metadata_date_relation": relation,
        "external_identifier": identifier,
        "external_identifier_name": identifier_name,
        "page_language": locale,
        "jobposting": associated[0] if len(associated) == 1 else None,
        "visible_text": page["visible_text"],
    }
