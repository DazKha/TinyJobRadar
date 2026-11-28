"""Measure the account-level wallet delta around one explicitly authorized live check."""

import argparse
import json
import os
import subprocess
import sys
import time
from decimal import Decimal
from pathlib import Path

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("--confirm-paid-run", action="store_true")
    args = parser.parse_args()
    if not args.confirm_paid_run:
        parser.error("Pass --confirm-paid-run to authorize the agent run")
    key = dotenv_values(ROOT / ".env").get("TINYFISH_API_KEY")
    if not key:
        parser.error("Set TINYFISH_API_KEY in .env")

    def wallet():
        response = httpx.get(
            "https://agent.tinyfish.ai/v1/wallet",
            headers={"X-API-Key": key},
            timeout=10,
        )
        response.raise_for_status()
        body = response.json()
        return Decimal(body["available_balance"]), body["currency"]

    path = ROOT / "results"
    path.mkdir(exist_ok=True)
    try:
        before, currency = wallet()
        run = subprocess.run(
            [
                sys.executable,
                str(ROOT / "live_check.py"),
                args.url,
                "--keywords",
                "",
                "--location",
                "",
                "--seniority",
                "",
                "--confirm-paid-run",
                "--output",
                str(path / "wallet-run.json"),
            ],
            env={
                **os.environ,
                "JOBRADAR_MODE": "live",
                "JOBRADAR_DB": str(path / "wallet.db"),
            },
            check=False,
        )
        samples = []
        for _ in range(5):
            time.sleep(5)
            after, observed_currency = wallet()
            if observed_currency != currency:
                raise ValueError("Wallet currency changed")
            samples.append(str(before - after))
    except (httpx.HTTPError, KeyError, ValueError) as error:
        parser.exit(1, f"Wallet measurement unavailable ({type(error).__name__})\n")
    report = {
        "source": args.url,
        "currency": currency,
        "wallet_delta_samples": samples,
        "sample_interval_seconds": 5,
        "run_exit_code": run.returncode,
        "method": "Account-level available balance difference; excludes any unposted charge and cannot attribute other account activity.",
    }
    (path / "wallet-measurement.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
