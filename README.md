# TinyJobRadar

TinyJobRadar is a local workspace for discovering public job postings, saving roles, and tracking applications. SQLite preserves job identity and saved, applied, read, and first-seen state across syncs.

## Quick start

Requires Python 3.11+ and Node.js 22.12+.

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
npm ci --prefix frontend
npm run build --prefix frontend
python -m uvicorn app:app --host 127.0.0.1 --port 8000
```

Open [TinyJobRadar](http://127.0.0.1:8000). Demo mode is the default. It uses clearly labelled simulated jobs and makes no provider requests. For frontend development, run `npm run dev --prefix frontend` alongside FastAPI.

## Live discovery

Copy `.env.example` to `.env`, set `JOBRADAR_MODE=live`, and provide the existing server-side variables:

- `TINYFISH_API_KEY` for TinySearch, TinyFetch, and the optional TinyAgent fallback;
- `JEV_API_KEY` for JD-mode candidate decisions;
- `DEEPSEEK_API_KEY` for evidence-grounded explanations.

Restart FastAPI after changing `.env`. Never put these keys in frontend code. Live use can spend provider credits.

Live sync first uses a public structured feed when the selected career site is recognized: SmartRecruiters, Dover, Greenhouse, and Ashby boards use their public board feeds. The Bosch Vietnam URL maps to Bosch's SmartRecruiters feed with a Vietnam country filter. These feeds provide source-owned posting URLs, full JD text, and a reliable publication date when supplied. Other sites use one domain-scoped TinySearch query and TinyFetch for the listing and up to 20 detail URLs, batched in groups of at most 10. Search results are leads, not verified jobs; unrelated domains, other tenants on shared boards, navigation pages, and unreadable details are excluded. Partial coverage is reported when individual postings cannot be verified.

Title mode matches comma-separated role keywords as alternatives and applies clear location/seniority constraints. JD mode sends one Jev Choice plus five Jev Score questions per candidate in context-sized batches. Choice remains the decision band; Jev's overall fit score is normalized to 0–100 for diagnostics and within-band ranking, never as a hiring probability. DeepSeek explains only Strong/Possible decisions. Discover shows current Strong/Possible jobs by default in JD mode; “Show other decisions” reveals review and rejected jobs without deleting them. Python validates CV/JD quotes and constructs displayed claims from Jev's decision and verified evidence. Low-confidence or inconsistent results are routed for review. Unchanged JD/profile/CV/model inputs reuse stored decisions.

The Discover feed defaults to reliable source posting dates from the last 30 days and separates undated jobs. Verified postings older than 30 days are excluded from new sync candidates; previously saved jobs remain in the database. **New** means a verified posting date from the last seven days; first discovery is shown separately and never makes an older posting New. The job view can sort by posting date, fit with recency, or first discovery. Fit with recency orders Jev decision bands first, then posting-age groups (up to 7, 14, and 30 days), then Jev's diagnostic score within each group; it does not present a hiring probability. In Preferences, you can upload one private PDF CV, review/edit its locally extracted text, inspect an automatic PII-redacted preview, and explicitly consent before sanitized text is sent to Jev and DeepSeek. The PDF and local file path remain on this computer. Scanned PDFs are not supported (no OCR).

TinyAgent is not part of default sync. From Watchlist, **Interactive fallback…** requires a separate browser confirmation and only reveals first-page listing links. It stops at CAPTCHA, login, or access denial. Blocked sources are skipped by bulk sync; selecting **Retry source** manually retries discovery. A timeout is not replayed automatically; inspect its remote run ID first.

Use one Uvicorn worker bound to loopback. Live and Demo use separate database files by default. Set `JOBRADAR_DB` to override the file location. Only public read-only listing acquisition is in scope; LinkedIn postings can be imported manually.

## Verification

```sh
python -m pytest -q
npm run build --prefix frontend
git diff --check
```

Automated provider tests use mocked HTTPX transports. They do not call providers or spend credits. `python live_check.py` is a potentially billable historical validation tool; the V2 default path is exercised by mocked tests. Do not run live checks unless you explicitly intend to use provider credits.

For an offline browser smoke, start a Demo server with a temporary database on port 8765, then run `node frontend/scripts/smoke.mjs`. Set `CHROMIUM_PATH` if Chrome is not installed at Playwright's default path. Leave `JOBRADAR_QA_LIVE` unset to keep the workflow Demo-only; screenshots go to `docs/screenshots` unless `JOBRADAR_SCREENSHOTS` is set.

## Project notes

- [V2 architecture](docs/ARCHITECTURE_V2.md) · [V2 decisions](docs/DECISIONS_V2.md) · [V2 evaluation](docs/EVALUATION_V2.md) · [Progress](PROGRESS.md)
- Earlier live sync and benchmark evidence in `docs/evaluation/` and `docs/BENCHMARK.md` records the original TinyAgent MVP and is historical, not V2 Search/Fetch validation.
