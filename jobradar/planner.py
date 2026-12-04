"""Bounded, validated search-plan helpers. Provider execution stays in app.py."""

from __future__ import annotations

import json
import re
from urllib.parse import urlsplit

from .identity import stable_hash

PROMPT_VERSION = "cached-search-plan-v1"
REFINEMENT_PROMPT_VERSION = "conditional-query-refinement-v1"


def canonical_plan_key(preferences: dict, source: dict, model: str) -> str:
    mode = str(preferences.get("search_mode") or "title").strip().casefold()
    prompt_preferences = {
        key: re.sub(r"\s+", " ", str(preferences.get(key) or "")).strip().casefold()
        for key in ("keywords", "location", "seniority", "employment_preferences", "search_mode")
    }
    if mode == "jd":
        prompt_preferences["desired_jd"] = re.sub(
            r"\s+", " ", str(preferences.get("desired_jd") or "")
        ).strip().casefold()
    source_url = urlsplit(str(source.get("url") or ""))
    relevant = {
        "preferences": prompt_preferences,
        "source": {
            "name": re.sub(r"\s+", " ", str(source.get("name") or "")).strip().casefold(),
            "kind": str(source.get("kind") or "").casefold(),
            "domain": (source_url.hostname or "").rstrip(".").encode("idna").decode("ascii").lower(),
        },
        "model": model,
        "prompt_version": PROMPT_VERSION,
    }
    serialized = json.dumps(relevant, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return stable_hash(serialized)


def _clean_terms(values, limit):
    if not isinstance(values, list):
        return []
    output, seen = [], set()
    for value in values:
        if not isinstance(value, str):
            continue
        term = re.sub(r"\s+", " ", value).strip()
        if not term or len(term) > 64 or re.search(r"https?://|[^\w\s+#./-]", term, re.I):
            continue
        key = term.casefold()
        if key not in seen:
            seen.add(key)
            output.append(term)
        if len(output) == limit:
            break
    return output


def _strict_terms(values, limit, required=False):
    if not isinstance(values, list) or len(values) > limit or (required and not values):
        return None
    output = []
    seen = set()
    for value in values:
        if not isinstance(value, str):
            return None
        term = re.sub(r"\s+", " ", value).strip()
        if not term or len(term) > 64 or re.search(r"https?://|[^\w\s+#./-]", term, re.I):
            return None
        if term.casefold() in seen:
            return None
        seen.add(term.casefold())
        output.append(term)
    return output


def validate_search_plan(value: object) -> dict | None:
    """Accept only a small JSON-shaped role and alias plan."""
    if not isinstance(value, dict) or set(value) != {"role_groups", "location_aliases", "seniority_aliases"}:
        return None
    raw_groups = value.get("role_groups")
    if not isinstance(raw_groups, list) or not 1 <= len(raw_groups) <= 3:
        return None
    groups, all_terms = [], set()
    for group in raw_groups:
        if not isinstance(group, dict) or set(group) != {"name", "keywords"}:
            return None
        name = re.sub(r"\s+", " ", str(group.get("name") or "")).strip()
        keywords = _strict_terms(group.get("keywords"), 6, required=True)
        if not name or len(name) > 40 or keywords is None:
            return None
        all_terms.update(term.casefold() for term in keywords)
        groups.append({"name": name, "keywords": keywords})
    if not groups or len(all_terms) > 12:
        return None
    locations = _strict_terms(value.get("location_aliases"), 6, required=True)
    seniority = _strict_terms(value.get("seniority_aliases"), 6)
    if locations is None or seniority is None:
        return None
    return {"role_groups": groups, "location_aliases": locations, "seniority_aliases": seniority}


def deterministic_search_plan(preferences: dict) -> dict:
    roles = [part.strip() for part in str(preferences.get("keywords") or "").split(",") if part.strip()]
    roles = _clean_terms(roles, 6)
    if not roles and preferences.get("search_mode") == "jd":
        roles = _clean_terms(re.findall(r"[A-Za-z][A-Za-z+.#/-]{2,}(?:\s+[A-Za-z][A-Za-z+.#/-]{2,})?", str(preferences.get("desired_jd") or "")), 4)
    roles = roles or ["Software Engineer"]
    groups = [{"name": "Core roles", "keywords": roles[:6]}]
    corpus = " ".join(roles).casefold()
    adjacent = []
    if re.search(r"\b(ai|ml|machine learning|llm|artificial intelligence)\b", corpus):
        adjacent = ["Applied AI Engineer", "LLM Engineer", "AI Software Engineer"]
    elif re.search(r"\b(backend|software|platform|developer)\b", corpus):
        adjacent = ["Backend Engineer", "Software Developer", "Platform Engineer"]
    elif re.search(r"\b(data|analytics)\b", corpus):
        adjacent = ["Data Engineer", "Analytics Engineer", "Machine Learning Engineer"]
    if adjacent and not all(term.casefold() in {role.casefold() for role in roles} for term in adjacent):
        groups.append({"name": "Adjacent roles", "keywords": adjacent})
    location = [part.strip() for part in str(preferences.get("location") or "Vietnam").split(",") if part.strip()]
    location = _clean_terms(location, 6) or ["Vietnam"]
    expanded = []
    for place in location:
        expanded.append(place)
        normalized = re.sub(r"[^a-z]", "", place.casefold())
        aliases = {
            "hochiminhcity": ["HCMC", "Ho Chi Minh City"], "hcmc": ["Ho Chi Minh City", "Vietnam"],
            "hcm": ["Ho Chi Minh City", "Vietnam"], "tphcm": ["Ho Chi Minh City", "Vietnam"],
            "saigon": ["Ho Chi Minh City", "Vietnam"], "hanoi": ["Hanoi", "Ha Noi"],
            "danang": ["Da Nang", "Vietnam"], "vietnam": ["Vietnam", "Viet Nam"],
            "vietnamese": ["Vietnam", "Viet Nam"],
        }
        expanded.extend(aliases.get(normalized, []))
    seniority = _clean_terms(str(preferences.get("seniority") or "").split(","), 6)
    seniority_aliases = []
    for level in seniority:
        seniority_aliases.append(level)
        if level.casefold() in {"fresher", "graduate"}:
            seniority_aliases.extend(["Entry level", "Graduate"])
        elif level.casefold() in {"intern", "internship"}:
            seniority_aliases.extend(["Intern", "Internship"])
    return validate_search_plan({
        "role_groups": groups,
        "location_aliases": _clean_terms(expanded, 6),
        "seniority_aliases": _clean_terms(seniority_aliases, 6),
    }) or {"role_groups": groups[:1], "location_aliases": ["Vietnam"], "seniority_aliases": []}


def search_queries(source: dict, plan: dict) -> list[str]:
    host = urlsplit(str(source.get("url") or "")).hostname
    if not host:
        return []
    location = " OR ".join(f'"{term}"' for term in plan["location_aliases"][:3])
    seniority = " OR ".join(f'"{term}"' for term in plan["seniority_aliases"][:3])
    queries = []
    for group in plan["role_groups"][:2]:
        roles = " OR ".join(f'"{term}"' for term in group["keywords"][:6])
        parts = [f"site:{host}"]
        if source.get("kind") == "company":
            parts.extend([roles, location])
        else:
            parts.extend([roles, location, seniority])
        query = " ".join(part for part in parts if part)
        queries.append(query[:500])
    return queries[:2]


def validate_refinements(value: object, eligible_source_ids: set[str]) -> dict[str, dict] | None:
    """Validate bounded role-term suggestions; model output never supplies a URL or raw query."""
    if not isinstance(value, dict) or set(value) != {"refinements"}:
        return None
    raw = value.get("refinements")
    if not isinstance(raw, list) or len(raw) > len(eligible_source_ids):
        return None
    output = {}
    allowed = {"stop", "rewrite_query", "broaden_role_terms", "suggest_interactive_fallback"}
    for item in raw:
        if not isinstance(item, dict) or set(item) != {"source_id", "action", "role_terms", "reason"}:
            return None
        source_id = item.get("source_id")
        action = item.get("action")
        reason = item.get("reason")
        if not isinstance(source_id, str) or source_id not in eligible_source_ids or source_id in output:
            return None
        if action not in allowed or not isinstance(reason, str) or not reason.strip() or len(reason) > 180:
            return None
        terms = _strict_terms(item.get("role_terms"), 6, required=action in {"rewrite_query", "broaden_role_terms"})
        if terms is None:
            return None
        output[source_id] = {"source_id": source_id, "action": action, "role_terms": terms, "reason": reason.strip()}
    return output
