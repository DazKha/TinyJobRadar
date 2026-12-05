"""Public SmartRecruiters posting data, acquired through TinyFetch."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from urllib.parse import urlencode, urlsplit

import httpx

from pydantic import BaseModel, Field
from config import settings

PAGE_SIZE = 100


class Posting(BaseModel):
    id: str = Field(min_length=1, max_length=100)
    name: str = Field(min_length=1, max_length=300)
    company: dict
    releasedDate: datetime
    location: dict = Field(default_factory=dict)
    typeOfEmployment: dict = Field(default_factory=dict)
    experienceLevel: dict = Field(default_factory=dict)
    postingUrl: str | None = None
    jobAd: dict = Field(default_factory=dict)


class PostingList(BaseModel):
    offset: int = Field(ge=0)
    limit: int = Field(gt=0)
    totalFound: int = Field(ge=0)
    content: list[Posting]


class PostingDetail(BaseModel):
    id: str = Field(min_length=1, max_length=100)
    name: str = Field(min_length=1, max_length=300)
    company: dict
    releasedDate: datetime
    location: dict = Field(default_factory=dict)
    typeOfEmployment: dict = Field(default_factory=dict)
    experienceLevel: dict = Field(default_factory=dict)
    postingUrl: str | None = None
    applyUrl: str | None = None
    referralUrl: str | None = None
    jobAd: dict = Field(default_factory=dict)


class SourceAccessError(RuntimeError):
    """A terminal public-source access result that should not be retried blindly."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class TinyFetchJsonUnavailable(ValueError):
    """TinyFetch returned rendered page text instead of the endpoint JSON object."""


def company_identifier(url: str) -> str | None:
    p = urlsplit(url)
    parts = p.path.strip('/').split('/')
    if p.hostname == 'jobs.smartrecruiters.com' and parts and re.fullmatch(r'[A-Za-z0-9_-]{1,100}', parts[0]):
        return parts[0]
    return None


def decode_fetch_json(page: dict) -> dict:
    """Decode raw TinyFetch JSON or its JSON/code document node, never inferred prose."""
    text = page.get('text')
    if isinstance(text, dict) and text.get('type') != 'document':
        return text
    payloads: dict[str, dict] = {}
    node_types: list[str] = []
    def visit(node):
        if isinstance(node, dict):
            kind = str(node.get('type') or '').casefold()
            if kind:
                node_types.append(kind)
            if kind in {'code', 'json'} and isinstance(node.get('text'), str):
                try:
                    value = json.loads(node['text'])
                    if isinstance(value, dict):
                        payloads[json.dumps(value, sort_keys=True, separators=(',', ':'))] = value
                except json.JSONDecodeError:
                    pass
            elif kind in {'json', 'application/json'} and isinstance(node.get('value'), dict):
                value = node['value']
                payloads[json.dumps(value, sort_keys=True, separators=(',', ':'))] = value
            elif not kind and isinstance(node.get('text'), str):
                try:
                    value = json.loads(node['text'])
                    if isinstance(value, dict):
                        payloads[json.dumps(value, sort_keys=True, separators=(',', ':'))] = value
                except json.JSONDecodeError:
                    pass
            for value in node.values():
                if isinstance(value, (dict, list)):
                    visit(value)
        elif isinstance(node, list):
            for child in node:
                visit(child)
    if isinstance(text, str):
        try:
            value = json.loads(text)
        except json.JSONDecodeError:
            value = None
        if isinstance(value, dict):
            return value
    visit(text)
    if len(payloads) == 1:
        return next(iter(payloads.values()))
    if len(payloads) > 1:
        raise ValueError('TinyFetch response contained ambiguous JSON objects')
    if isinstance(text, dict) and text.get('type') == 'document':
        rendered = ', '.join(sorted(set(node_types))) or 'empty document'
        raise TinyFetchJsonUnavailable(f'TinyFetch rendered JSON endpoint as {rendered}; original JSON was unavailable')
    raise TinyFetchJsonUnavailable('TinyFetch response did not preserve a raw JSON object')


async def _direct_json(url: str) -> dict:
    """Fetch only a generated SmartRecruiters public API URL, without redirects."""
    parts = urlsplit(url)
    if parts.scheme != 'https' or parts.hostname != 'api.smartrecruiters.com':
        raise ValueError('SmartRecruiters API URL validation failed')
    async with httpx.AsyncClient(timeout=25, follow_redirects=False) as client:
        response = await client.get(url, headers={'Accept': 'application/json'})
    if response.status_code in {401, 403}:
        raise SourceAccessError('access_denied', f'SmartRecruiters public endpoint returned HTTP {response.status_code}')
    if response.status_code == 404:
        raise SourceAccessError('source_not_found', 'SmartRecruiters company or posting was not found')
    response.raise_for_status()
    try:
        value = response.json()
    except ValueError as exc:
        raise ValueError('SmartRecruiters public API returned invalid JSON') from exc
    if not isinstance(value, dict):
        raise ValueError('SmartRecruiters public API response must be a JSON object')
    return value


def posting_detail_to_job(value: dict, expected_company: str) -> dict:
    detail = PostingDetail.model_validate(value)
    company = detail.company.get('name')
    ident = detail.company.get('identifier')
    if not company or (ident and ident.casefold() != expected_company.casefold()):
        raise ValueError('SmartRecruiters detail employer mismatch')
    sections = detail.jobAd.get('sections') or {}
    def section_text(*names):
        for name in names:
            section = sections.get(name)
            if isinstance(section, dict):
                value = section.get('text')
                if isinstance(value, str) and value.strip():
                    return value.strip()
        return ''
    responsibilities = section_text('jobDescription', 'responsibilities', 'jobResponsibilities')
    qualifications = section_text('qualifications', 'requirements', 'experience')
    if len(responsibilities) < 100 or len(qualifications) < 80:
        raise ValueError('SmartRecruiters detail lacks substantive responsibilities or qualifications')
    def clean(value):
        from html import unescape
        from html.parser import HTMLParser
        class Text(HTMLParser):
            def __init__(self): super().__init__(); self.parts=[]
            def handle_data(self, data):
                if data.strip(): self.parts.append(data.strip())
        parser=Text(); parser.feed(unescape(value)); return '\n'.join(parser.parts)
    responsibilities, qualifications = clean(responsibilities), clean(qualifications)
    description = f'Responsibilities\n{responsibilities}\n\nQualifications\n{qualifications}'
    if len(description) < 450:
        raise ValueError('SmartRecruiters detail is too short to verify as a job description')
    public_url = detail.postingUrl or f'https://jobs.smartrecruiters.com/{expected_company}/{detail.id}'
    raw_location = detail.location.get('fullLocation') or ', '.join(str(detail.location.get(key)) for key in ('city','region','country') if detail.location.get(key))
    location_parts = [part.strip() for part in str(raw_location or '').split(',') if part.strip()]
    location = ', '.join(location_parts) or None
    employment = employment_category(
        detail.typeOfEmployment.get('label') or '', detail.name,
        detail.experienceLevel.get('label') or '',
    ) or None
    position_types = [str(item.get('valueLabel','')) for item in detail.jobAd.get('customField',[]) if isinstance(item,dict)]
    if any(x.casefold() == 'intern' for x in position_types):
        employment = 'Internship'
    released = detail.releasedDate
    if released.tzinfo is None:
        released = released.replace(tzinfo=timezone.utc)
    released = released.astimezone(timezone.utc)
    return {
        'title': detail.name, 'company': company, 'location': location,
        'employment_type': employment, 'description': description,
        'posted_at': released.date(), 'posted_at_raw': detail.releasedDate.isoformat(),
        'posted_at_source': 'smartrecruiters_released_date', 'posted_at_confidence': 'high',
        'date_evidence': [{'date': released.date().isoformat(), 'raw': detail.releasedDate.isoformat(), 'source': 'smartrecruiters_released_date', 'confidence': 'high'}],
        'publication_conflict': False, 'page_metadata_published_date': None,
        'page_metadata_published_date_raw': None, 'page_metadata_date_relation': 'official_posting_release_date',
        'job_url': public_url, 'apply_url': detail.applyUrl,
        'external_namespace': f'smartrecruiters.com:{(ident or expected_company).casefold()}', 'external_id': detail.id,
    }


def metadata_candidate(posting: Posting, source: dict, preferences: dict, now: datetime, window_days: int) -> dict | None:
    if (posting.company.get('identifier') or '').casefold() != company_identifier(source['url']).casefold():
        return None
    released = posting.releasedDate
    if released.tzinfo is None:
        released = released.replace(tzinfo=timezone.utc)
    released = released.astimezone(timezone.utc)
    age = (now.date() - released.date()).days
    if age < 0 or age > window_days:
        return None
    location = posting.location.get('fullLocation') or ', '.join(str(posting.location.get(k)) for k in ('city','country') if posting.location.get(k))
    def loc_norm(value: str) -> str:
        value=value.casefold().replace('hcmc','ho chi minh').replace('ho chi minh city','ho chi minh')
        return re.sub(r'[^a-z0-9]+',' ',value).strip()
    wanted_locations = [loc_norm(x) for x in preferences.get('location', [])]
    actual_location = loc_norm(location or '')
    if wanted_locations and location and not any(x in actual_location or actual_location in x for x in wanted_locations if x and actual_location):
        return None
    title = posting.name
    seniority = ' '.join(preferences.get('seniority', [])).casefold()
    level = (posting.experienceLevel.get('label') or '').casefold()
    intern_fresher = any(x in seniority for x in ('intern','fresher','junior'))
    if not intern_fresher and re.search(r'\b(intern|fresher|junior)\b', level + ' ' + title, re.I):
        return None
    if re.search(r'\b(senior|principal|director|lead)\b', title, re.I) and intern_fresher:
        return None
    desired = ' '.join(preferences.get('roles', []) + [preferences.get('desired_work','')]).casefold()
    technical = {'ai','software','engineer','developer','backend','data','llm','embedded','python','machine','learning'}
    title_tokens = set(re.findall(r'[a-z]+', title.casefold()))
    if desired and not (title_tokens & technical):
        return None
    wanted_employment = {employment_category(value) for value in preferences.get('employment_type', [])}
    wanted_employment.discard('')
    candidate_employment = employment_category(
        posting.typeOfEmployment.get('label') or '', title,
        posting.experienceLevel.get('label') or '',
    )
    if wanted_employment and candidate_employment and candidate_employment not in wanted_employment:
        return None
    public_url = posting.postingUrl or f'https://jobs.smartrecruiters.com/{company_identifier(source["url"])}/{posting.id}'
    return {'canonical_url': public_url, 'original_url': public_url, 'title': title,
            'snippet': f'{location or ""} {posting.typeOfEmployment.get("label","")}',
            'source_ids': [source['id']], 'query_classes': ['smartrecruiters_structured'],
            'query_classes_by_source': {source['id']: ['smartrecruiters_structured']},
            'query_terms': {}, 'recent_hint': True, 'rank': 0,
            'smartrecruiters': {'company': company_identifier(source['url']), 'id': posting.id,
                                'releasedDate': posting.releasedDate.isoformat(),
                                'url': public_url, 'location': location,
                                'employment_type': candidate_employment}}


def employment_category(label: str, title: str = '', experience_level: str = '') -> str:
    value = ' '.join(f'{label} {title} {experience_level}'.casefold().split())
    if re.search(r'\b(intern|internship)\b', value):
        return 'Internship'
    if 'full' in value and 'time' in value:
        return 'Full-time'
    if 'part' in value and 'time' in value:
        return 'Part-time'
    if 'contract' in value:
        return 'Contract'
    if 'temporary' in value or re.search(r'\btemp\b', value):
        return 'Temporary'
    return label.strip()


async def discover_postings(source: dict, preferences: dict, tinyfish, window_days: int):
    company = company_identifier(source['url'])
    if not company:
        raise ValueError('Not a SmartRecruiters company source')
    base = f'https://api.smartrecruiters.com/v1/companies/{company}/postings'
    limit, offset, total, output = PAGE_SIZE, 0, None, []
    cached_direct = source.get('acquisition_method') == 'smartrecruiters_public_api'
    use_direct = cached_direct
    tinyfetch_attempts = 0
    tinyfetch_json_pages = 0
    tinyfetch_rendered_pages = 0
    direct_pages = 0
    fallback_reason = None
    while total is None or offset < total:
        params = {'country': 'vn', 'limit': limit, 'offset': offset}
        url = f'{base}?{urlencode(params)}'
        if use_direct:
            payload = await _direct_json(url)
            direct_pages += 1
        else:
            try:
                tinyfetch_attempts += 1
                response = await tinyfish.fetch([url], live=True, format='json')
                page = next(iter(response.get('results', [])), None)
                if page is None:
                    raise ValueError('TinyFetch returned no SmartRecruiters listing result')
                payload = decode_fetch_json(page)
                tinyfetch_json_pages += 1
            except Exception as tinyfish_error:
                if settings.live_validation_mode and 'approved live-validation cap reached' in str(tinyfish_error).casefold():
                    raise
                # The experiment confirmed TinyFetch renders this JSON endpoint as text.
                fallback_reason = str(tinyfish_error)[:180]
                tinyfetch_rendered_pages += int(isinstance(tinyfish_error, TinyFetchJsonUnavailable))
                payload = await _direct_json(url)
                direct_pages += 1
                if isinstance(tinyfish_error, TinyFetchJsonUnavailable):
                    use_direct = True
        listing = PostingList.model_validate(payload)
        if total is None:
            total = listing.totalFound
        if listing.totalFound != total or listing.offset != offset:
            raise ValueError('SmartRecruiters pagination metadata changed unexpectedly')
        output.extend(listing.content)
        if not listing.content:
            if offset < total:
                raise ValueError(f'SmartRecruiters pagination stopped at {offset} before reported total {total}')
            break
        offset += len(listing.content)
        if offset > 5000:
            raise ValueError('SmartRecruiters listing exceeded bounded pagination limit')
    now = datetime.now(timezone.utc)
    candidates = [c for posting in output if (c := metadata_candidate(posting, source, preferences, now, window_days))]
    method = 'smartrecruiters_public_api' if use_direct else 'tinyfetch_json'
    for candidate in candidates:
        candidate['smartrecruiters']['acquisition_method'] = method
    candidates.sort(key=lambda item: (
        -datetime.fromisoformat(item['smartrecruiters']['releasedDate'].replace('Z', '+00:00')).timestamp(),
        -metadata_relevance(item['title'], preferences),
        item['canonical_url'],
    ))
    return candidates, {
        'inventory_reported': total or 0, 'records_retrieved': len(output),
        'metadata_candidates': len(candidates), 'pages': (offset + limit - 1)//limit if offset else 0,
        'acquisition_method': method, 'tinyfetch_attempts': tinyfetch_attempts,
        'tinyfetch_json_pages': tinyfetch_json_pages, 'tinyfetch_rendered_pages': tinyfetch_rendered_pages,
        'direct_api_pages': direct_pages, 'cached_direct_route': cached_direct,
        'tinyfetch_fallback_reason': fallback_reason,
    }


def metadata_relevance(title: str, preferences: dict) -> int:
    """Small deterministic boost for explicit role terms; Jev remains the matcher."""
    value = title.casefold()
    aliases = {
        'ai': ('ai', 'artificial intelligence', 'llm', 'machine learning'),
        'software': ('software', 'developer', 'programmer'),
        'backend': ('backend', 'back-end', 'api'),
    }
    score = 0
    for role in preferences.get('roles', []):
        role_value = str(role).casefold()
        terms = aliases.get(role_value.split()[0], (role_value,))
        if any(term in value for term in terms):
            score += 2
    for term in ('ai', 'llm', 'backend', 'software engineer', 'software developer'):
        if term in value:
            score += 1
    return score


async def fetch_posting_detail(candidate: dict, tinyfish) -> tuple[dict, dict]:
    meta = candidate['smartrecruiters']
    endpoint = f'https://api.smartrecruiters.com/v1/companies/{meta["company"]}/postings/{meta["id"]}'
    started = datetime.now(timezone.utc)
    if meta.get('acquisition_method') == 'smartrecruiters_public_api':
        payload = await _direct_json(endpoint)
        transport = 'smartrecruiters_public_api_cached'
        tinyfetch_attempts = 0
        direct_api_requests = 1
    else:
        tinyfetch_attempts = 1
        try:
            response = await tinyfish.fetch([endpoint], live=True, format='json')
            page = next(iter(response.get('results', [])), None)
            if page is None:
                raise ValueError('TinyFetch returned no SmartRecruiters detail result')
            payload = decode_fetch_json(page)
            transport = 'tinyfetch_json'
            direct_api_requests = 0
        except Exception as tinyfish_error:
            if settings.live_validation_mode and 'approved live-validation cap reached' in str(tinyfish_error).casefold():
                raise
            payload = await _direct_json(endpoint)
            direct_api_requests = 1
            if isinstance(tinyfish_error, TinyFetchJsonUnavailable):
                transport = 'smartrecruiters_public_api_after_tinyfetch_rendered_json'
            else:
                transport = f'smartrecruiters_public_api_after_{type(tinyfish_error).__name__}'
    details = posting_detail_to_job(payload, meta['company'])
    if details['external_id'] != meta['id']:
        raise ValueError('SmartRecruiters detail id does not match listing record')
    listing_date = datetime.fromisoformat(meta['releasedDate'].replace('Z', '+00:00')).date()
    if details['posted_at'] != listing_date:
        raise ValueError('SmartRecruiters listing and detail release dates disagree')
    elapsed = round((datetime.now(timezone.utc)-started).total_seconds()*1000)
    return details, {
        'transport': transport, 'latency_ms': elapsed, 'endpoint': endpoint,
        'tinyfetch_attempts': tinyfetch_attempts, 'direct_api_requests': direct_api_requests,
    }
