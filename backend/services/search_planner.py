from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from config import settings
from db import connect, json_load
from models import PlanGroup, Preferences, SearchPlan
from providers.deepseek import DeepSeekClient
from services.identity import sha256_json
from services.matching import PLANNER_PROMPT_VERSION
from validation_budget import remaining_incremental


def deterministic_plan(preferences: dict) -> SearchPlan:
    roles = [x.strip() for x in preferences.get("roles", []) if x.strip()]
    work = preferences.get("desired_work") or ""
    phrases = [
        value.strip(" .:-") for value in re.split(r"[,;\n]|\band\b", work, flags=re.I)
        if len(value.strip(" .:-")) >= 3
    ]
    core = list(dict.fromkeys(roles[:8] + phrases[:8])) or ["open roles"]
    adjacent = [value for value in phrases[8:16] if value.casefold() not in {role.casefold() for role in core}]
    return SearchPlan(
        role_groups=[PlanGroup(name="Preferred roles and work", keywords=core[:8])]
        + ([PlanGroup(name="Additional work terms", keywords=list(dict.fromkeys(adjacent))[:8])] if adjacent else []),
        location_aliases=list(dict.fromkeys(preferences.get("location", [])))[:12],
        seniority_aliases=list(dict.fromkeys(preferences.get("seniority", [])))[:12],
    )


async def get_search_plan(preferences: dict, provider: DeepSeekClient | None = None) -> tuple[SearchPlan, bool, str | None, dict]:
    relevant = {key: preferences.get(key) for key in ("roles", "desired_work", "location", "seniority", "employment_type")}
    cache_key = sha256_json({"preferences": relevant, "model": settings.deepseek_model, "prompt": PLANNER_PROMPT_VERSION})
    with connect() as conn:
        cached = conn.execute("SELECT result_json FROM search_plans WHERE cache_key=?", (cache_key,)).fetchone()
    if cached:
        return SearchPlan.model_validate_json(cached["result_json"]), True, None, {}
    if not settings.deepseek_api_key:
        plan = deterministic_plan(preferences)
        return plan, False, "DeepSeek key missing; deterministic plan used", {}
    # Live-validation authorization for this sprint does not include new search
    # planning calls. Preserve a deterministic baseline and keep cached plans
    # usable without charging or consuming a DeepSeek request.
    if settings.live_validation_mode and remaining_incremental("deepseek_planning") <= 0:
        return deterministic_plan(preferences), False, "Search planner budget exhausted; deterministic plan used", {}
    usage = {}
    try:
        plan, usage = await (provider or DeepSeekClient()).plan(preferences)
        error = None
    except Exception as exc:
        plan = deterministic_plan(preferences)
        error = f"Search planner fallback: {exc.__class__.__name__}: {str(exc)[:180]}"
        usage = getattr(exc, "usage", {})
    with connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO search_plans(cache_key,result_json,model,prompt_version,created_at) VALUES(?,?,?,?,?)",
            (cache_key, plan.model_dump_json(), settings.deepseek_model, PLANNER_PROMPT_VERSION, datetime.now(timezone.utc).isoformat()),
        )
    return plan, False, error, usage
