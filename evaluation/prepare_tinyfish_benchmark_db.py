#!/usr/bin/env python3
"""Create a fresh isolated database for the pure TinyFish career benchmark."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
SOURCE_MANIFEST = ROOT / "evaluation" / "tinyfish_benchmark_sources.json"
sys.path.insert(0, str(ROOT / "backend"))

from config import settings  # noqa: E402
from db import connect, init_db  # noqa: E402


EXPECTED_SOURCE_IDS = {"zalo", "fpt_software", "kms", "tma", "elca_vietnam", "vietnamworks"}


def load_manifest() -> dict:
    data = json.loads(SOURCE_MANIFEST.read_text())
    source_ids = {item["id"] for item in data.get("sources", [])}
    if source_ids != EXPECTED_SOURCE_IDS:
        raise ValueError(f"Expected exactly the six approved public sources, got: {sorted(source_ids)}")
    for source in data["sources"]:
        url = source["url"]
        host = (urlsplit(url).hostname or "").lower()
        if not host or "smartrecruiters" in host or "bosch" in host:
            raise ValueError(f"Excluded source found in benchmark manifest: {url}")
        if not source.get("allowed_hostnames") or host not in source["allowed_hostnames"]:
            raise ValueError(f"Canonical source URL host is not explicitly allowed: {url}")
    return data


def prepare(database_path: Path) -> dict:
    output = database_path.expanduser().resolve()
    runtime_root = (ROOT / "runtime").resolve()
    if not output.is_relative_to(runtime_root):
        raise ValueError(f"Isolated benchmark databases must stay under {runtime_root}")
    if output.exists():
        raise FileExistsError(f"Refusing to overwrite existing isolated database: {output}")
    manifest = load_manifest()
    previous_path = settings.database_path
    created = False
    try:
        settings.database_path = output
        output.parent.mkdir(parents=True, exist_ok=True)
        init_db()
        created = True
        stamp = datetime.now(timezone.utc).isoformat()
        with connect() as conn:
            for source in manifest["sources"]:
                conn.execute(
                    "INSERT INTO sources(id,name,url,source_type,enabled,health,acquisition_method,country_scope,created_at,updated_at) "
                    "VALUES(?,?,?,?,1,'unchecked',NULL,?,?,?)",
                    (source["id"], source["name"], source["url"], source["source_type"], source.get("country_scope"), stamp, stamp),
                )
            conn.execute(
                "INSERT INTO preferences(id,data_json,updated_at) VALUES(1,?,?)",
                (json.dumps(manifest["preferences"], ensure_ascii=False), stamp),
            )
            counts = {
                table: int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
                for table in ("sources", "jobs", "candidates", "evaluations", "explanations")
            }
        if counts != {"sources": 6, "jobs": 0, "candidates": 0, "evaluations": 0, "explanations": 0}:
            raise RuntimeError(f"Fresh database validation failed: {counts}")
        return {
            "database": str(output),
            "source_ids": sorted(source["id"] for source in manifest["sources"]),
            "counts": counts,
            "excluded_sources": [item["name"] for item in manifest.get("excluded_sources", [])],
        }
    except Exception:
        if created:
            for suffix in ("", "-wal", "-shm"):
                Path(str(output) + suffix).unlink(missing_ok=True)
        raise
    finally:
        settings.database_path = previous_path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--database", type=Path, default=ROOT / "runtime" / "tinyfish_acquisition_benchmark.sqlite3")
    args = parser.parse_args()
    print(json.dumps(prepare(args.database), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
