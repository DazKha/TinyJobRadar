"""Compare manually verified job URL ground truth against live and fetch results."""

import argparse
import json
import time
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx

from app import canonical


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            href = dict(attrs).get("href")
            if href:
                self.links.append(href)


def normalized(urls):
    result = set()
    for u in urls:
        try:
            result.add(canonical(u))
        except (ValueError, TypeError):
            pass
    return result


def score(pred, truth):
    hits = len(pred & truth)
    return dict(
        found=len(pred),
        correct=hits,
        precision=hits / len(pred) if pred else None,
        recall=hits / len(truth) if truth else None,
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("live_report")
    p.add_argument(
        "ground_truth", help="JSON array of manually verified matching job URLs"
    )
    p.add_argument(
        "--job-path",
        required=True,
        help="Documented URL path substring identifying individual job pages for static fetch baseline",
    )
    p.add_argument(
        "--search-results",
        help="Optional JSON array of matching URLs returned by a search baseline",
    )
    p.add_argument("--output", default="results/benchmark.json")
    a = p.parse_args()
    live = json.loads(Path(a.live_report).read_text())
    truth = normalized(json.loads(Path(a.ground_truth).read_text()))
    if not truth:
        p.error("Ground truth must contain verified job URLs")
    if live["run"]["status"] not in ("completed", "partial"):
        p.error("Live run must have completed or partial status")
    results = {
        "source": live["source"],
        "ground_truth_count": len(truth),
        "tinyfish": {
            **score(normalized(j["url"] for j in live["jobs"]), truth),
            "seconds": live["elapsed_seconds"],
            "coverage": live["run"]["status"],
        },
        "limitations": "Static HTTP fetch only; no JavaScript, pagination or semantic filtering. Search results supplied manually. URL aliases may affect scores.",
    }
    start = time.monotonic()
    try:
        r = httpx.get(live["source"], timeout=20, follow_redirects=False)
        r.raise_for_status()
        parser = Links()
        parser.feed(r.text)
        links = normalized(urljoin(str(r.url), x) for x in parser.links)
        pred = {u for u in links if a.job_path in urlsplit(u).path}
        results["fetch"] = {
            **score(pred, truth),
            "seconds": round(time.monotonic() - start, 2),
            "candidate_urls": sorted(pred),
        }
    except httpx.HTTPError as e:
        results["fetch"] = {
            "error": str(e),
            "seconds": round(time.monotonic() - start, 2),
        }
    if a.search_results:
        results["search"] = score(
            normalized(json.loads(Path(a.search_results).read_text())), truth
        )
    out = Path(a.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, indent=2))
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
