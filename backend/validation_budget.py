"""Cumulative, approved live-call and conservative dollar guards for validation runs."""
from __future__ import annotations

import json
import threading
import uuid

from config import ROOT


# Previous authorization caps plus this sprint's explicit additional authorization.
CAPS = {
    "tinysearch": 126,
    "tinyfetch_urls": 306,
    "jev_evaluations": 115,
    "deepseek_planning": 20,
    # Cumulative ledger was 37 at this sprint's start; the user approved 50 more.
    "deepseek_explanations": 87,
    "tinyagent_runs": 0,
}
BASELINE_USAGE = {
    "tinysearch": 26,
    "tinyfetch_urls": 56,
    "jev_evaluations": 15,
    "deepseek_planning": 5,
    "deepseek_explanations": 14,
    "tinyagent_runs": 0,
}
APPROVED_ADDITIONAL = {
    "tinysearch": 100,
    "tinyfetch_urls": 250,
    "jev_evaluations": 100,
    "deepseek_planning": 15,
    "deepseek_explanations": 50,
    "tinyagent_runs": 0,
}
COST_CEILING_USD = 0.90  # $0.10 headroom below the user's $1 maximum for estimate variance.
DEEPSEEK_PEAK_INPUT_USD_PER_M = 0.30
DEEPSEEK_PEAK_OUTPUT_USD_PER_M = 1.20
JEV_INPUT_USD_PER_M = 0.042
LEDGER = ROOT / "runtime" / "live_validation_usage.json"
_LOCK = threading.Lock()


def _read() -> dict:
    try:
        data = json.loads(LEDGER.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        data = dict(BASELINE_USAGE)
    for key, initial in BASELINE_USAGE.items():
        data.setdefault(key, initial)
    data.setdefault("estimated_cost_usd", 0.0)
    data.setdefault("reserved_costs", {})
    data.setdefault("deepseek_input_tokens", 0)
    data.setdefault("deepseek_output_tokens", 0)
    data.setdefault("jev_input_tokens", 0)
    data.setdefault("jev_output_tokens", 0)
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


def _reserve(category: str, estimated_cost: float, input_bytes: int, max_output_tokens: int) -> str:
    if category not in {"deepseek_planning", "deepseek_explanations", "jev_evaluations"}:
        raise ValueError(f"No billable reservation is defined for {category}")
    with _LOCK:
        data = _read()
        if data.get(category, 0) + 1 > CAPS[category]:
            raise RuntimeError(f"Approved live-validation cap reached for {category}")
        reserved = sum(float(value) for value in data["reserved_costs"].values())
        actual = float(data.get("estimated_cost_usd", 0.0))
        if actual + reserved + estimated_cost > COST_CEILING_USD:
            raise RuntimeError("Conservative live-validation cost reserve reached the $0.90 stop limit")
        token = str(uuid.uuid4())
        data[category] = data.get(category, 0) + 1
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
        return _read()


def remaining(key: str) -> int:
    if key not in CAPS:
        raise ValueError(f"Unknown live budget category: {key}")
    return max(0, CAPS[key] - usage().get(key, 0))


def remaining_incremental(key: str) -> int:
    if key not in APPROVED_ADDITIONAL:
        raise ValueError(f"Unknown live budget category: {key}")
    return max(0, CAPS[key] - usage().get(key, 0))
