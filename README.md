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

TinySearch finds individual posting URL leads. TinyFetch reads listing and detail pages, and only verified substantive job descriptions become recommendations. TinyAgent is reserved for genuinely interactive public pages; it does not run automatically. Jev makes the primary fit decision with one Choice and three Scores. DeepSeek Flash creates cached search plans, at most one bounded refinement request when search results are mostly invalid links, and concise explanations for Strong/Possible jobs. DeepSeek cannot override Jev.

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

The provider endpoints, request formats, limits, model identifiers, and current prices were checked against official documentation on 2026-12-04. See [provider-contracts.md](docs/provider-contracts.md). Search snippets are never treated as verified job descriptions or publication dates. Website restrictions are respected; blocked pages are surfaced as incomplete.

`LIVE_VALIDATION_MODE=true` enables the local cumulative test caps in `backend/validation_budget.py`. The app's normal local mode leaves this flag false. TinyAgent remains unused unless separately approved for a specific interactive run.

## Measured live validation

Real calls were authorized and made against a Bosch SmartRecruiters source using an isolated SQLite database. The complete counts, job evidence links, timing, token counts, costs, and limitations are in [evaluation/benchmark.md](evaluation/benchmark.md) and [evaluation/live_validation.json](evaluation/live_validation.json).

The observed first refresh verified four jobs; a later incremental search added three and reconciled one SmartRecruiters URL variant. The immediate repeat made zero detail-fetch, Jev, or DeepSeek explanation calls. It reused five detail records, seven Jev cache entries, and five explanation cache entries. Every verified job in this source had no reliable publication-date evidence, so the UI correctly showed **Posting date unavailable** and none counted as verified recently posted. The source's listing page did not expose individual posting links and six detail pages from one search were not substantive, so all live syncs reported partial coverage.

The same-source plan comparison returned 11 valid posting URLs for the cached DeepSeek-assisted query plan and 14 for deterministic terms. They overlapped on 9 URLs; the model plan added 2 unique leads and deterministic terms added 5. This is mixed evidence, not a recall improvement. Keep deterministic role aliases enabled for breadth.

## Local validation and screenshots

Run the regression suite and frontend build:

```sh
source .venv/bin/activate
pytest -q
python -m compileall -q backend evaluation tests
cd frontend && npm run build
```

Rendered application captures from the live-backed test database:

- [Radar desktop](evaluation/screenshots/radar-desktop.png)
- [Job detail drawer](evaluation/screenshots/job-detail-desktop.png)
- [Watchlist](evaluation/screenshots/watchlist-desktop.png)
- [Settings](evaluation/screenshots/settings-desktop.png)
- [Radar mobile](evaluation/screenshots/radar-mobile.png)

## Known limits

- Public sites expose inconsistent posting-date metadata; missing or ambiguous dates remain null. The live Bosch sample did not establish date coverage or accuracy.
- The Bosch listing page redirects to a general careers page, and several result URLs did not expose a substantive JD through TinyFetch. TinyAgent was not run, so dynamic interaction coverage remains untested.
- The plan comparison is a bounded sample from one source, not a recall benchmark with complete ground truth.
- The app is local and single-user. Daily scheduling stops when the host process stops.
- The benchmark records successful sync token usage, but provider token usage for failed or standalone planner requests was not available in the local summaries; total cost is therefore an estimate, not a billing receipt.
