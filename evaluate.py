"""Compare an actual JobRadar sync with HTTP, Chromium and indexed search baselines."""

import argparse
import concurrent.futures
import json
import re
import time
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx
from dotenv import dotenv_values

from app import canonical
from benchmark import Links, score

ROOT = Path(__file__).resolve().parent
SOURCES = ROOT / "docs/evaluation/sources.json"
FIELDS = ("url", "title", "company", "location", "employment_type", "posted_at")
DETAIL_HOSTS = {
    "www.mozilla.org",
    "boards.greenhouse.io",
    "job-boards.greenhouse.io",
    "jobs.ashbyhq.com",
}


class TextLinks(Links):
    def __init__(self):
        super().__init__()
        self.href = None
        self.text = []
        self.records = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.href = dict(attrs).get("href")
            self.text = []

    def handle_data(self, data):
        if self.href:
            self.text.append(data.strip())

    def handle_endtag(self, tag):
        if tag == "a" and self.href:
            self.records.append(
                {"url": self.href, "title": " ".join(filter(None, self.text))}
            )
            self.href = None


def identity(url):
    url = canonical(url)
    parts = urlsplit(url)
    match = re.fullmatch(r"/cloudflare/jobs/(\d+)/?", parts.path)
    if parts.hostname in {"boards.greenhouse.io", "job-boards.greenhouse.io"} and match:
        return "https://boards.greenhouse.io/cloudflare/jobs/" + match[1]
    return parts._replace(path=parts.path.rstrip("/") or "/").geturl()


def selected(records, source, base):
    rule = re.compile(
        source["detail_pattern"].replace(
            r"boards\.greenhouse", r"(?:job-)?boards\.greenhouse"
        )
    )
    result = {}
    for record in records:
        url = urljoin(base, record.get("url") or "")
        if rule.search(url) and identity(url) not in result:
            result[identity(url)] = dict(
                record, url=url, company=source["name"].split(" via ")[0]
            )
    return list(result.values())[:20]


def static_fetch(source):
    with httpx.Client(timeout=18) as client:
        response = client.get(source["url"])
        response.raise_for_status()
    parser = TextLinks()
    parser.feed(response.text)
    return selected(parser.records, source, source["url"])


def search(source, key):
    response = httpx.get(
        "https://api.search.tinyfish.ai",
        params={"query": source["search"]},
        headers={"X-API-Key": key},
        timeout=20,
    )
    response.raise_for_status()
    return selected(response.json()["results"], source, source["url"])


def timed(operation, *args):
    start = time.monotonic()
    try:
        return {
            "records": operation(*args),
            "seconds": round(time.monotonic() - start, 2),
        }
    except httpx.HTTPStatusError as exc:
        error = f"HTTP {exc.response.status_code}"
    except (httpx.RequestError, ValueError, KeyError) as exc:
        error = type(exc).__name__
    return {
        "records": [],
        "seconds": round(time.monotonic() - start, 2),
        "error": error,
    }


def check_link(url):
    # Only the three benchmark boards are contacted, even if output contains other URLs.
    try:
        with httpx.Client(timeout=12) as client:
            for _ in range(4):
                if identity(url).split("/")[2] not in DETAIL_HOSTS:
                    return "not_checked"
                with client.stream("GET", url) as response:
                    if response.is_redirect:
                        url = urljoin(url, response.headers.get("location", ""))
                    elif response.status_code in (401, 403, 429):
                        return "blocked"
                    elif response.is_success and re.search(
                        r"/jobs/\d+/?$|/position/gh/\d+/?$|/linear/[\da-f-]{36}$",
                        urlsplit(url).path,
                    ):
                        return "reachable"
                    else:
                        return "invalid"
    except (httpx.RequestError, ValueError):
        return "not_checked"
    return "invalid"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sync_snapshot")
    parser.add_argument("ground_truth")
    parser.add_argument("browser_results")
    parser.add_argument("--output", default="docs/evaluation/results.json")
    args = parser.parse_args()

    def load(path):
        return json.loads(Path(path).read_text())

    snapshot = load(args.sync_snapshot)
    truth = {row["id"]: row["records"] for row in load(args.ground_truth)}
    browser = {row["id"]: row for row in load(args.browser_results)}
    key = dotenv_values(ROOT / ".env").get("TINYFISH_API_KEY")
    if not key:
        parser.error("Set TINYFISH_API_KEY in .env for the TinySearch comparison")
    results = []
    for source in load(SOURCES):
        source_id = source["id"]
        run = next(row for row in snapshot["runs"] if row["name"] == source["name"])
        methods = {
            "search": timed(search, source, key),
            "http": timed(static_fetch, source),
            "browser": browser[source_id],
            "tinyfish": {
                "records": [
                    job
                    for job in snapshot["jobs"]
                    if source["name"] in (job["sources"] or "").split(", ")
                ],
                "seconds": run["elapsed_seconds"],
                "status": run["status"],
            },
        }
        results.append(
            {
                "source": source_id,
                "truth_count": len(truth[source_id]),
                "methods": methods,
            }
        )
    candidates = {
        record["url"]
        for result in results
        for method in result["methods"].values()
        for record in method["records"]
    }
    urls = sorted(candidates)
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        validity = dict(zip(urls, pool.map(check_link, urls)))
    for result in results:
        expected = {identity(record["url"]) for record in truth[result["source"]]}
        for name, method in result["methods"].items():
            records = method["records"]
            method.update(
                score({identity(record["url"]) for record in records}, expected)
            )
            method["fields_present"] = {
                field: sum(bool(r.get(field)) for r in records) for field in FIELDS
            }
            method["field_completeness"] = (
                sum(method["fields_present"].values()) / (len(FIELDS) * len(records))
                if records
                else None
            )
            method["url_validity"] = {
                label: sum(validity[r["url"]] == label for r in records)
                for label in ("reachable", "invalid", "blocked", "not_checked")
            }
            method["cost_usd"] = 0 if name in ("http", "browser") else None
            for record in records:
                record.pop("visible_text", None)
    Path(args.output).write_text(
        json.dumps(results, indent=2, ensure_ascii=False) + "\n"
    )


if __name__ == "__main__":
    main()
