"""Run a single live source through the actual application provider."""

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

import app as m


async def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("url")
    p.add_argument("--name", default="Live validation")
    p.add_argument("--keywords", default="Software Engineer, AI Engineer")
    p.add_argument("--location", default="Vietnam")
    p.add_argument("--seniority", default="Intern, Fresher, Junior")
    p.add_argument("--desired-jd", default="", help="Enable JD matching when nonblank")
    p.add_argument("--output", default="results/live.json")
    p.add_argument("--confirm-paid-run", action="store_true")
    a = p.parse_args()
    if m.MODE != "live" or not m.KEY:
        p.error("Set JOBRADAR_MODE=live and TINYFISH_API_KEY in .env")
    if not a.confirm_paid_run:
        p.error("Add --confirm-paid-run to authorize one potentially billable run")
    url = m.canonical(a.url)
    sid = "validation-" + m.uuid.uuid4().hex
    rid = m.uuid.uuid4().hex
    with m.db() as c:
        c.execute("INSERT INTO sources(id,name,url,kind,active) VALUES(?,?,?,?,1)", (sid, a.name, url, "company"))
        c.execute(
            "INSERT INTO runs(id,batch,source_id,status,progress,started) VALUES(?,?,?,?,?,?)",
            (rid, rid, sid, "queued", "Waiting", m.now()),
        )
    prefs = dict(keywords=a.keywords, location=a.location, seniority=a.seniority,
                 search_mode="jd" if a.desired_jd.strip() else "title", desired_jd=a.desired_jd)
    start = time.monotonic()
    await m.worker(dict(id=sid, url=url, name=a.name), prefs, rid, asyncio.Semaphore(1))
    run = m.rows("SELECT * FROM runs WHERE id=?", (rid,))[0]
    jobs = m.rows(
        "SELECT jobs.* FROM jobs JOIN provenance p ON p.url=jobs.url WHERE p.source_id=?",
        (sid,),
    )
    report = dict(
        source=url,
        preferences=prefs,
        elapsed_seconds=round(time.monotonic() - start, 2),
        run=run,
        jobs=jobs,
        verification="Requires manual comparison against source",
    )
    out = Path(a.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(
        json.dumps(
            dict(
                status=run["status"],
                found=run["found"],
                remote_id=run["remote_id"],
                report=str(out),
                error=run["error"],
            ),
            indent=2,
        )
    )
    return 0 if run["status"] in ("completed", "partial") else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
