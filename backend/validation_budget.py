"""Cumulative, approved live-call and conservative dollar guards for validation runs."""
from __future__ import annotations

import json
import threading
import uuid

from config import ROOT


# Prior observed usage plus approved additional authorizations (including the
# Dec 2026 Back to Basics follow-up allowance).
CAPS = {
    "tinysearch": 113,
    "tinyfetch_urls": 321,
    "jev_evaluations": 102,
    "deepseek_planning": 7,
    "deepseek_explanations": 121,
    "tinyagent_runs": 3,
}
BASELINE_USAGE = {
    "tinysearch": 49,
    "tinyfetch_urls": 151,
    "jev_evaluations": 42,
    "deepseek_planning": 7,
    "deepseek_explanations": 81,
    "tinyagent_runs": 2,
}
APPROVED_ADDITIONAL = {
    "tinysearch": 64,
    "tinyfetch_urls": 170,
    "jev_evaluations": 60,
    "deepseek_planning": 0,
    "deepseek_explanations": 40,
    "tinyagent_runs": 1,
}
BASELINE_DEEPSEEK_INPUT_TOKENS = 98_869
BASELINE_DEEPSEEK_OUTPUT_TOKENS = 22_547
BASELINE_JEV_INPUT_TOKENS = 42_860
DEEPSEEK_PEAK_INPUT_USD_PER_M = 0.30
DEEPSEEK_PEAK_OUTPUT_USD_PER_M = 3.96
JEV_INPUT_USD_PER_M = 0.042
BASELINE_COST_USD = (
    BASELINE_DEEPSEEK_INPUT_TOKENS * DEEPSEEK_PEAK_INPUT_USD_PER_M
    + BASELINE_DEEPSEEK_OUTPUT_TOKENS * DEEPSEEK_PEAK_OUTPUT_USD_PER_M
    + BASELINE_JEV_INPUT_TOKENS * JEV_INPUT_USD_PER_M
) / 1_000_000
COST_CEILING_USD = BASELINE_COST_USD + 3.0
# Reserve at the highest rates exposed in the connected TinyFish wallet. Hobby
# calls may be free, but the live account's active tier is not exposed here.
TINYSEARCH_MAX_USD_PER_REQUEST = 0.005
TINYFETCH_MAX_USD_PER_URL = 0.001
TINYAGENT_USD_PER_STEP = 0.016
TINYAGENT_DEFAULT_MAX_STEPS = 150
TINYAGENT_WRAP_UP_STEPS = 1
TINYAGENT_MAX_BILLED_STEPS = TINYAGENT_DEFAULT_MAX_STEPS + TINYAGENT_WRAP_UP_STEPS
LEDGER = ROOT / "runtime" / "live_validation_usage.json"
_LOCK = threading.Lock()


def _read() -> dict:
    try:
        data = json.loads(LEDGER.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        data = dict(BASELINE_USAGE)
        data.update({
            "deepseek_input_tokens": BASELINE_DEEPSEEK_INPUT_TOKENS,
            "deepseek_output_tokens": BASELINE_DEEPSEEK_OUTPUT_TOKENS,
            "jev_input_tokens": BASELINE_JEV_INPUT_TOKENS,
            "jev_output_tokens": 2_872,
            "estimated_cost_usd": BASELINE_COST_USD,
        })
    for key, initial in BASELINE_USAGE.items():
        data.setdefault(key, initial)
    data.setdefault("estimated_cost_usd", 0.0)
    data.setdefault("reserved_costs", {})
    data.setdefault("deepseek_input_tokens", 0)
    data.setdefault("deepseek_output_tokens", 0)
    data.setdefault("jev_input_tokens", 0)
    data.setdefault("jev_output_tokens", 0)
    # Reprice the cumulative recorded token counts at today's official peak
    # rates; an older stored estimate may use retired prices.
    token_estimate = (
        int(data["deepseek_input_tokens"]) * DEEPSEEK_PEAK_INPUT_USD_PER_M
        + int(data["deepseek_output_tokens"]) * DEEPSEEK_PEAK_OUTPUT_USD_PER_M
        + int(data["jev_input_tokens"]) * JEV_INPUT_USD_PER_M
    ) / 1_000_000
    data["estimated_cost_usd"] = max(float(data["estimated_cost_usd"]), token_estimate)
    return data


def _write(data: dict) -> None:
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    temp = LEDGER.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    temp.replace(LEDGER)


def consume(key: str, amount: int = 1) -> None:
    if key not in CAPS or amount < 0:
        raise ValueError(f"Unknown live budget category: {key}")
    if amount == 0:
        return
    with _LOCK:
        data = _read()
        if data.get(key, 0) + amount > CAPS[key]:
            raise RuntimeError(f"Approved live-validation cap reached for {key}")
        data[key] = data.get(key, 0) + amount
        _write(data)


def _reserve(category: str, estimated_cost: float, input_bytes: int, max_output_tokens: int, count: int = 1) -> str:
    if category not in {"deepseek_planning", "deepseek_explanations", "jev_evaluations", "tinysearch", "tinyfetch_urls", "tinyagent_runs"}:
        raise ValueError(f"No billable reservation is defined for {category}")
    with _LOCK:
        data = _read()
        if count < 1 or data.get(category, 0) + count > CAPS[category]:
            raise RuntimeError(f"Approved live-validation cap reached for {category}")
        reserved = sum(float(value) for value in data["reserved_costs"].values())
        actual = float(data.get("estimated_cost_usd", 0.0))
        if actual + reserved + estimated_cost > COST_CEILING_USD:
            raise RuntimeError("Conservative live-validation cost reserve reached the authorized $3.00 incremental stop limit")
        token = str(uuid.uuid4())
        data[category] = data.get(category, 0) + count
        data["reserved_costs"][token] = round(estimated_cost, 8)
        _write(data)
        return token


def begin_deepseek_request(category: str, request_bytes: int, max_output_tokens: int) -> str:
    input_token_bound = int(request_bytes * 1.35) + 1024
    estimate = (
        input_token_bound * DEEPSEEK_PEAK_INPUT_USD_PER_M
        + max_output_tokens * DEEPSEEK_PEAK_OUTPUT_USD_PER_M
    ) / 1_000_000
    return _reserve(category, estimate, request_bytes, max_output_tokens)


def begin_jev_request(request_bytes: int) -> str:
    input_token_bound = int(request_bytes * 1.35) + 1024
    estimate = input_token_bound * JEV_INPUT_USD_PER_M / 1_000_000
    return _reserve("jev_evaluations", estimate, request_bytes, 0)


def begin_tinyfish_request(category: str, units: int = 1) -> str:
    """Reserve at the most expensive currently published TinyFish tier."""
    if category == "tinysearch":
        estimate = TINYSEARCH_MAX_USD_PER_REQUEST * units
    elif category == "tinyfetch_urls":
        estimate = TINYFETCH_MAX_USD_PER_URL * units
    else:
        raise ValueError(f"Not a TinyFish Search/Fetch budget category: {category}")
    return _reserve(category, estimate, 0, 0, count=units)


def begin_tinyagent_run() -> str:
    # max_steps is deliberately omitted from the request on standard accounts.
    # The documented default is 150 steps, plus one possible wrap-up step.
    estimated_cost = (TINYAGENT_DEFAULT_MAX_STEPS + TINYAGENT_WRAP_UP_STEPS) * TINYAGENT_USD_PER_STEP
    return _reserve("tinyagent_runs", estimated_cost, 0, 0)


def settle_fixed_reservation(reservation: str, actual_cost: float | None = None) -> None:
    """Finalize a fixed-cost request. Unknown execution outcomes keep the full reservation."""
    if actual_cost is None:
        return
    with _LOCK:
        data = _read()
        reserved = data["reserved_costs"].pop(reservation, None)
        if reserved is None:
            return
        data["estimated_cost_usd"] = round(float(data.get("estimated_cost_usd", 0.0)) + max(0.0, float(actual_cost)), 8)
        _write(data)


def settle_request(reservation: str, provider: str, input_tokens: int | None, output_tokens: int | None = None) -> None:
    """Replace a conservative reservation with actual usage; unknown outcomes keep their reserve."""
    if input_tokens is None:
        return
    input_tokens = max(0, int(input_tokens))
    output_tokens = max(0, int(output_tokens or 0))
    if provider == "deepseek":
        cost = (input_tokens * DEEPSEEK_PEAK_INPUT_USD_PER_M + output_tokens * DEEPSEEK_PEAK_OUTPUT_USD_PER_M) / 1_000_000
        token_fields = ("deepseek_input_tokens", "deepseek_output_tokens")
    elif provider == "jev":
        cost = input_tokens * JEV_INPUT_USD_PER_M / 1_000_000
        token_fields = ("jev_input_tokens", "jev_output_tokens")
    else:
        raise ValueError(f"Unknown billable provider: {provider}")
    with _LOCK:
        data = _read()
        if reservation not in data["reserved_costs"]:
            return
        del data["reserved_costs"][reservation]
        data["estimated_cost_usd"] = round(float(data.get("estimated_cost_usd", 0.0)) + cost, 8)
        data[token_fields[0]] = data.get(token_fields[0], 0) + input_tokens
        data[token_fields[1]] = data.get(token_fields[1], 0) + output_tokens
        _write(data)


def usage() -> dict:
    with _LOCK:
        data = _read()
        _write(data)
        return data


def remaining(key: str) -> int:
    if key not in CAPS:
        raise ValueError(f"Unknown live budget category: {key}")
    return max(0, CAPS[key] - usage().get(key, 0))


def remaining_incremental(key: str) -> int:
    if key not in APPROVED_ADDITIONAL:
        raise ValueError(f"Unknown live budget category: {key}")
    return max(0, CAPS[key] - usage().get(key, 0))
