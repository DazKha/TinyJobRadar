"""Cumulative provider-call caps used only during explicitly approved live validation."""
from __future__ import annotations

import json
import threading

from config import ROOT

CAPS = {
    "tinysearch": 30,
    "tinyfetch_urls": 80,
    "jev_evaluations": 30,
    "deepseek_planning": 5,
    "deepseek_explanations": 15,
    "tinyagent_runs": 0,
}
LEDGER = ROOT / "runtime" / "live_validation_usage.json"
_LOCK = threading.Lock()


def consume(key: str, amount: int = 1) -> None:
    if key not in CAPS or amount < 0:
        raise ValueError(f"Unknown live budget category: {key}")
    if amount == 0:
        return
    with _LOCK:
        LEDGER.parent.mkdir(parents=True, exist_ok=True)
        try:
            usage = json.loads(LEDGER.read_text())
        except (FileNotFoundError, json.JSONDecodeError):
            usage = {name: 0 for name in CAPS}
        if usage.get(key, 0) + amount > CAPS[key]:
            raise RuntimeError(f"Approved live-validation cap reached for {key}")
        usage[key] = usage.get(key, 0) + amount
        temporary = LEDGER.with_suffix(".tmp")
        temporary.write_text(json.dumps(usage, indent=2) + "\n")
        temporary.replace(LEDGER)


def usage() -> dict:
    try:
        return json.loads(LEDGER.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {name: 0 for name in CAPS}


def remaining(key: str) -> int:
    if key not in CAPS:
        raise ValueError(f"Unknown live budget category: {key}")
    return max(0, CAPS[key] - usage().get(key, 0))
