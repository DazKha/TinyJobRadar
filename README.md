# TinyJobRadar

TinyJobRadar is a local, single-user job discovery app for checking a personal watchlist once a day. It finds posting URLs, verifies individual job pages, preserves vacancy history, and evaluates only new or materially changed inputs so refreshes do not repeatedly spend AI tokens on the same jobs.

## How it works

```mermaid
flowchart TD
  A[Watchlist + preferences] --> B[Cached DeepSeek Flash search plan]
  B --> C[TinySearch: discover posting URL leads]
  C --> D[Global URL queue and identity check]
  D --> E[TinyFetch: verify posting page and date evidence]
  E --> F[Persist vacancy history and source observations]
  F --> G[Shared Jev evaluation cache]
  G --> H[Jev: structured Choice + Score assessment]
  H --> I[DeepSeek Flash: concise evidence-backed explanation]
  I --> J[Personalized Radar]
```

TinySearch finds individual posting URL leads. Deterministic role queries are the baseline; cached DeepSeek search terms are a measured complement. TinyFetch reads listing and detail pages, and only verified substantive job descriptions can be evaluated. TinyAgent is disabled. Jev makes the primary fit decision with one Choice and three Scores. DeepSeek Flash creates cached search plans and concise explanations for Strong/Possible jobs. DeepSeek cannot override Jev. A measured conditional refinement added no verified relevant jobs and is disabled.

Vacancy identity is keyed by canonical posting URL and reliable employer-scoped external IDs. Evaluation identity is a separate SHA-256 fingerprint of normalized job content, preferences, consented sanitized CV, model, rubric, and prompt versions. Different vacancies with the same JD remain separate jobs but may share a cached evaluation. Reliable source publication evidence is kept separate from first-seen and last-verified timestamps; unknown dates stay unknown.

## Run locally

Requirements: Python 3.10+, Node.js 20+, and npm.

1. Keep the existing root `.env` private. On a new checkout, copy `.env.example` to `.env` and add provider keys. The default model setting is `DEEPSEEK_MODEL=deepseek-flash`.
2. From the repository root, create the Python environment and install dependencies:

   ```sh
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r backend/requirements.txt
   ```

3. Start the API in one terminal:

   ```sh
   source .venv/bin/activate
   uvicorn main:app --app-dir backend --reload --port 8000
   ```

4. Start the UI in another terminal:

   ```sh
   cd frontend
   npm install
   npm run dev
   ```

5. Open `http://localhost:5173`, set preferences, and add a company career page or public job board in Watchlist. Click **Refresh** to begin discovery.

SQLite, the live-validation ledger, and any uploaded CV are kept under the ignored `runtime/` directory. The CV PDF is extracted locally; the user reviews and edits the text before enabling consent for external evaluation. Replacing or deleting the CV removes old CV-linked evaluation and explanation cache entries as well as the private PDF. A one-time migration clears legacy cache rows that cannot be tied to a CV fingerprint.

The daily schedule is opt-in and defaults to 08:00 in `Asia/Ho_Chi_Minh`. The machine and API process must be running at the scheduled time. Source coverage, posting-date evidence, and refresh history are shown in the app; an inaccessible or linkless source is reported as partial.

## Provider contracts and budgets

The provider endpoints, request formats, limits, model identifiers, and prices were checked against official documentation on 2026-12-05. See [provider-contracts.md](docs/provider-contracts.md). TinyFetch `published_date` is page-level metadata, not proof of a vacancy's publication date. Search snippets and fetch timestamps are never treated as verified job descriptions or posting dates. Website restrictions are respected; blocked pages are surfaced as incomplete.

`LIVE_VALIDATION_MODE=true` enables the local cumulative test caps in `backend/validation_budget.py`. The app's normal local mode leaves this flag false. TinyAgent remains unused unless separately approved for a specific interactive run.

## Measured live validation

Three real pipeline refreshes used the same isolated SQLite database and preferences across Bosch, TinyFish/Dover, VNG, ITviec, and VietnamWorks. The run verified 12 distinct jobs, of which 11 were recommendations. A full repeat added four previously unresolved Bosch vacancies, skipped detail fetches for four already verified jobs, hit Jev cache four times, and reused three successful explanations. A targeted VietnamWorks refresh reused eight Jev assessments and eight explanations. All five sources remained partial. See [the measured source-by-source benchmark](evaluation/benchmark.md) and [raw run evidence](evaluation/live_discovery_sprint.json).

Publication-date coverage was **0/12**. For every verified posting, TinyFetch's `published_date` was null and no job-associated `JobPosting.datePosted` or explicit visible posting date was found. A date on a non-vacancy page remained page metadata. The parser issue was not the observed cause in this sample; the source pages did not provide trustworthy vacancy-level evidence. The application therefore keeps those dates unknown rather than substituting crawl, page, or discovery time.

Deterministic query terms produced more leads. Cached planner-only terms added five verified postings in the sampled runs, four recommended by Jev; this small observed marginal yield supports keeping the planner as a complement, not as a replacement or recall claim. One live refinement produced no verified relevant job and is now disabled.

## Local validation and screenshots

Run the regression suite, Python source syntax check, and frontend production build:

```sh
source .venv/bin/activate
pytest -q
python - <<'PY'
from pathlib import Path
for root in (Path('backend'), Path('evaluation'), Path('tests')):
    for path in root.rglob('*.py'):
        if '.venv' not in path.parts:
            compile(path.read_text(), str(path), 'exec')
print('Python syntax OK')
PY
cd frontend && npm run build
```

Rendered application captures from the isolated live-validation database (re-capture with `npm run capture:screenshots` while the API and Vite are running):

- [Radar desktop](evaluation/screenshots/radar-desktop.png)
- [Job detail drawer](evaluation/screenshots/job-detail-desktop.png)
- [Watchlist](evaluation/screenshots/watchlist-desktop.png)
- [Settings](evaluation/screenshots/settings-desktop.png)
- [Radar mobile](evaluation/screenshots/radar-mobile.png)

## Known limits

- Reliable publication-date coverage remains 0/12 in this sample. Unknown stays unknown; date accuracy cannot be computed without reliable source dates.
- ITviec was `bot_blocked`, VNG detail fetches intermittently returned `proxy_error`, the public TinyFish/Dover pages did not contain substantive job text, and some VietnamWorks results led to generic or unrelated pages. TinyAgent is disabled; no access restrictions were bypassed.
- The search comparison is a bounded sample without a complete verified inventory, so it cannot establish recall.
- The app is local and single-user. Daily scheduling stops when the host process stops.
- The benchmark's $0.00957 provider cost is a conservative peak-rate estimate based on recorded token usage, not a billing receipt. TinySearch and TinyFetch were within their published free allowances; TinyAgent usage was zero.
