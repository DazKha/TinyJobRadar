# TinyJobRadar

TinyJobRadar is a local, single-user job discovery app for checking a personal watchlist once a day. It finds posting URLs, verifies individual job pages, preserves vacancy history, and evaluates only new or materially changed inputs so refreshes do not repeatedly spend AI tokens on the same jobs.

## How it works

```mermaid
flowchart TD
  A[Watchlist + preferences] --> B[Cached DeepSeek Flash search plan]
  B --> C{Source capability}
  C -->|General web| D[TinySearch: discover posting URL leads]
  D --> E[Global URL queue and identity check]
  E --> F[TinyFetch: verify posting page and date evidence]
  C -->|SmartRecruiters| G[Public postings API: filter release metadata]
  G --> H[Public detail API: verify full JD and release date]
  F --> I[Persist vacancy history and source observations]
  H --> I
  I --> J[Shared Jev evaluation cache]
  J --> K[Jev: structured Choice + Score assessment]
  K --> L[DeepSeek Flash: concise evidence-backed explanation]
  L --> M[Personalized Radar]
```

For general websites, TinyFish remains the acquisition backbone: TinySearch finds individual posting URL leads and TinyFetch verifies listing and detail pages. Deterministic role queries are the baseline; cached DeepSeek search terms are a measured complement. SmartRecruiters is routed through its public postings and detail endpoints when available. A live Bosch test showed TinyFetch JSON mode rendered that endpoint as paragraphs and discarded the raw object, so the small official API adapter uses direct HTTP after the failed structured-data probe and remembers the capability for later refreshes. This path supplies employer-scoped IDs and `releasedDate`; that is the posting's release date, not necessarily the underlying vacancy's original creation date. Only verified substantive JDs can be evaluated. TinyAgent is an optional, user-enabled fallback for a small public-source allowlist; this account's `max_steps` control is beta-gated, so it remains disabled until that capability is available. Jev makes the primary fit decision with one Choice and three Scores. A versioned product policy separates career relevance from qualification evidence and uncertainty. DeepSeek Flash creates cached search plans and concise evidence-backed explanations for Strong/Possible jobs. DeepSeek cannot override Jev. A measured conditional refinement added no verified relevant jobs and is disabled.

Vacancy identity is keyed by canonical posting URL and reliable employer-scoped external IDs. Evaluation identity is a separate SHA-256 fingerprint of normalized job content, preferences, consented sanitized CV, model, rubric, and prompt versions. Different vacancies with the same JD remain separate jobs but may share a cached evaluation. Reliable source publication evidence is kept separate from first-seen and last-verified timestamps; unknown dates stay unknown.

Explanations use versioned, stable evidence IDs for exact JD/CV passages, verified job metadata, preferences, Jev outputs, and CV-consent state. DeepSeek returns IDs rather than long quotations; Python checks IDs and claim support, then resolves citations to exact stored text. Unknown IDs and weakly supported claims are rejected. Career-fit claims require relevant substantive JD evidence; a title match alone does not establish career fit. Unsupported optional claims are dropped while required summary/recommendation claims remain strict. The explanation cache version changes independently of Jev evaluation fingerprints. When the explanation policy changes, older results are re-keyed only after their claims pass the new validator; incompatible entries are not reused. Failed generation displays a labeled deterministic fallback and uses the fingerprint-based retry cooldown. See the [matching and evidence benchmark](evaluation/matching_quality_benchmark.md) for the labeled Jev review and the [daily-use report](evaluation/daily_use_readiness.md) for current live results.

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

`LIVE_VALIDATION_MODE=true` enables the local cumulative test caps in `backend/validation_budget.py`. The app's normal local mode leaves this flag false. Current official TinyAgent pricing is $0.016/step, while TinySearch and TinyFetch are free within their rate/day allowances. The live-validation account returned 403 when the bounded-run `max_steps` control was supplied; the app therefore does not run TinyAgent unless account capability is confirmed and the step cap can be enforced. See [provider contracts](docs/provider-contracts.md).

## Measured live validation

The original five-source TinySearch/TinyFetch sample used three real pipeline refreshes and verified 12 distinct jobs; its 0/12 date coverage and source limitations remain documented in [the source-by-source benchmark](evaluation/benchmark.md) and [raw run evidence](evaluation/live_discovery_sprint.json). The follow-up Bosch experiment read the official SmartRecruiters inventory (209 records, three pages), filtered candidates by release date and user metadata, and verified every selected JD with matching official `releasedDate` evidence. An unchanged follow-up avoided detail refetches. See [the structured acquisition evidence](evaluation/live_acquisition_smartrecruiters.json).

Publication-date coverage in the original unstructured five-source sample was **0/12**: TinyFetch's page-level `published_date` was null on verified postings and their pages had no associated `JobPosting.datePosted` or accepted visible date. A live Bosch page check likewise returned `published_date=null` and no visible posting-date label. That HTML path lacked vacancy-level evidence; the official SmartRecruiters data API exposes a per-posting `releasedDate`, which now provides **15/15** verified dates for the structured Bosch sample. TinyJobRadar keeps page dates separate and never substitutes crawl, discovery, or generic modification time.

Deterministic query terms produced more leads. Cached planner-only terms added five verified postings in the sampled runs, four recommended by Jev; this small observed marginal yield supports keeping the planner as a complement, not as a replacement or recall claim. One live refinement produced no verified relevant job and is now disabled.

The daily-use sprint adds a preference-driven SmartRecruiters filter, source-capability memory, opt-in daily refresh, cache-safe explanation validation, and a compact recommendation feed. The default **For you** list combines Priority and Worth exploring recommendations; Adjacent and Not relevant roles remain in All jobs. In two consecutive mixed-source refreshes, Bosch returned 209/209 public listing records and 19/19 selected detail JDs with 19/19 official release dates; the repeat avoided all Bosch detail fetches. General-web coverage remained partial: VietnamWorks verified 3/13 selected detail URLs and found one reliable visible date; VNG verified 0/2; Dover/TinyFish verified 0/5; ITviec remained blocked without retry. The actual recommendation and explanation benchmark, measured provider usage, and error analysis are in [the daily-use readiness report](evaluation/daily_use_readiness.md). These results do not establish recall.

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

- The previous general-web sample remains at 0/12 reliable dates. The SmartRecruiters/Bosch structured sample is 15/15 using official posting-release evidence; other employers without vacancy-level metadata can still have unknown dates.
- ITviec was `bot_blocked`, VNG detail fetches returned `proxy_error`/HTTP errors, the public TinyFish/Dover pages did not contain substantive job text, and some VietnamWorks results led to generic or unrelated pages. Two bounded TinyAgent attempts for Dover and VNG returned HTTP 403 because the account does not have the documented `max_steps` beta capability; no run steps or workarounds were used. The optional TinyAgent path is guarded and remains unavailable until a bounded run can be enforced.
- The search comparison is a bounded sample without a complete manually verified relevant-job inventory, so it cannot establish recall. The Bosch listing's reported total of 209 postings was retrieved page by page, but only the 15 metadata-eligible subset was detail-verified.
- The app is local and single-user. Daily scheduling stops when the host process stops.
- A previous isolated evidence validation accepted four explanations with 92/92 exact references. In this sprint, the first mixed-source runs accepted only 5 of 23 pipeline explanation attempts; optional-claim rejection and cache-compatibility safeguards were added afterward. A targeted live retest accepted the Full-Stack AI Developer explanation and reused it on a zero-call repeat. The remaining live budget was exhausted before a fresh generation could verify the final GreenNode validator change; the controlled regression fixture passes. See the daily-use report for the denominator and limitation. CV consent was off; qualification evidence was not personalized from a real CV.
- The cumulative ledger contains 183,499 DeepSeek input and 32,924 output tokens plus 161,700 Jev input tokens. Repriced conservatively at current published peak rates, the total is **$0.19222**, of which **$0.07147** is attributable to the current authorized sprint from its recorded baseline. This is a token-based estimate, not a billing receipt. The explanation and Jev request-count caps were reached; no further calls were made. TinyAgent returned 403 before reporting steps, so its ledger cost is $0; the actual wallet invoice was not inspected.

## Personal dogfooding protocol

The following 5–7 day trial is ready to run; it has **not** been performed yet.

1. On day 0, save roles and desired responsibilities, choose explicit location/seniority/employment preferences, add a small varied watchlist, and optionally review sanitized CV text before enabling consent.
2. Enable a daily time in Settings. Keep the computer and API process running at that time; local scheduling cannot refresh while the host is asleep or offline.
3. Each day, open Radar and review newly discovered jobs by posting date. Treat “date unavailable” as unknown, inspect the original posting for high-priority jobs, then save or mark applied.
4. Record the date, sync status, sources completely/partially checked, verified new jobs, date coverage, recommendation groups, duplicate reconciliations, detail fetches avoided, Jev/DeepSeek calls and cache hits, estimated cost, and any false positive/false new.
5. At the end, review a handful of accepted and rejected roles against the full JD, note blocked or stale sources, and decide whether role preferences or date filters need adjustment. Keep provider failures separate from “no new jobs found.”
