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

For general websites, TinyFish is the acquisition backbone: TinySearch finds individual posting URL leads and TinyFetch verifies listing and detail pages. Deterministic role queries are the baseline; cached DeepSeek search terms are a measured complement. The general product also retains its SmartRecruiters connector, but that connector was excluded from the isolated Pure TinyFish benchmark. TinyAgent is a narrow public-source discovery path. Standard-account runs omit the beta-gated `max_steps`, use a supported duration and structured output, and reserve the documented default-step exposure. Jev makes the primary fit decision with one Choice and three Scores. A versioned product policy separates career relevance from qualification evidence and uncertainty. DeepSeek Flash creates cached search plans and concise evidence-backed explanations for Strong/Possible jobs. DeepSeek cannot override Jev. A measured conditional refinement added no verified relevant jobs and is disabled.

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

Provider endpoints, request formats, limits, model identifiers, and prices were checked against official documentation on 2026-12-06. See [provider-contracts.md](docs/provider-contracts.md). TinyFetch `published_date` is page-level metadata, not proof of a vacancy's publication date. Search snippets and fetch timestamps are never treated as verified job descriptions or posting dates. Website restrictions are respected; blocked pages are surfaced as incomplete.

`LIVE_VALIDATION_MODE=true` enables local cumulative test caps in `backend/validation_budget.py`; normal local mode leaves this flag false. TinyAgent costs $0.016/step. Standard-account runs omit beta-gated `max_steps`; the application reserves 151 default steps including a possible wrap-up step, uses a 300-second duration, and supports cancellation. Duration and cancellation are not guaranteed billing caps. TinySearch and TinyFetch are free within published allowances, while the local benchmark ledger uses the higher displayed wallet rates as a conservative ceiling. See [provider contracts](docs/provider-contracts.md).

## Pure TinyFish acquisition benchmark (2026-12-06)

This iteration used a fresh database containing Zalo Careers, FPT Software Careers, KMS Technology, TMA Solutions, ELCA Vietnam, and VietnamWorks. Public Dover postings redirected to a recruiter sign-in page, so VietnamWorks replaced TinyFish/Dover. The watchlist and user database were not modified. Bosch, SmartRecruiters-powered sources, and direct listing APIs contributed zero benchmark vacancies.

The controlled acquisition comparison found 60 URLs with TinySearch and 136 with TinyFetch listing extraction. After source, role, and posting-path validation, these produced 35 and 17 individual posting URLs. TinySearch followed by TinyFetch verified four standalone vacancies; listing extraction verified five standalone, four incremental vacancies. The methods shared one verified vacancy identity and no shared canonical posting URL. Together they produced **8 unique verified vacancies**; seven were in Vietnam or had no location stated, and one KMS role was explicitly in Mexico. Nine of 17 detail attempts returned substantive JDs (**52.9%**). Four of eight verified jobs had visible `Post Date` evidence (**50%**). Seven Vietnam-or-unspecified roles were pending Jev, so this run has no generated Jev recommendations or DeepSeek explanations.

The sole authorized TinyAgent experiment ran on FPT Software without `max_steps`. It returned an access restriction after **40 steps**, took **169.1 seconds**, cost **$0.64** at the documented rate, and discovered no URL or additional verified vacancy. It was not retried. Maximum exposure was prechecked at **$2.754**, within the authorized $2.93 allowance.

Two consecutive refreshes used the same database and watchlist; an additional post-fix refresh confirmed TMA listing parsing while the remaining TinySearch quota was exhausted. Deduplication held across repeated refreshes, known detail fetches were avoided, and deferred candidates remained queued. The final database had 11 rows and 77 deferred candidates. FPT and ELCA were healthy in final source reporting; KMS, TMA, VietnamWorks, and Zalo were partial. The app UI showed all six sources, the verified job list, visible date labels, and per-source health. The fresh database had no AI cache entries; existing regression fixtures verify cache reuse without provider calls.

The app-ledger estimate for this iteration was **$0.865**, plus a conservative **$0.072** for preliminary TinyFish probes outside the ledger. This estimate uses the highest displayed Search/Fetch rates and is not an invoice. These bounded observations show useful TinyFish discovery, with material source and date gaps; no verified reference inventory exists, so recall and broad daily coverage remain unmeasured. Full methods, vacancy-level evidence, usage, cost, refresh history, and source failures are in the [Pure TinyFish benchmark report](evaluation/tinyfish_acquisition_benchmark.md) and [raw evidence](evaluation/tinyfish_acquisition_benchmark.json).

## Earlier mixed-source records (historical; excluded from this benchmark)

Prior reports and run evidence remain in the repository for historical comparison, including [the original general-web benchmark](evaluation/benchmark.md), [the earlier discovery sprint](evaluation/live_discovery_sprint.json), and [daily-use readiness report](evaluation/daily_use_readiness.md). Those mixed-source records are not inputs to the Pure TinyFish dataset or its vacancy counts. The general product's SmartRecruiters adapter remains preserved separately.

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

- Public access to a career page does not guarantee that TinyFetch's listing extraction exposes individual job links. ELCA's extracted listing had role IDs without titles; Zalo and VietnamWorks did not expose relevant individual links in the checked listing page.
- The TinyAgent result was blocked and no agent-only vacancy was found. The live run is evidence about this one FPT task, not a general capability conclusion.
- The Pure TinyFish benchmark is small, has 50% verified date coverage, and lacks a reference inventory. It cannot establish recall or consistent daily coverage.
- No new live Jev or DeepSeek calls were made in the isolated benchmark. Rows remain pending fit assessment; evidence-grounded explanation behavior and cache reuse are covered by the regression suite.
- The app is local and single-user. Daily scheduling stops when the host process stops.

## Personal dogfooding protocol

The following 5–7 day trial is ready to run; it has **not** been performed yet.

1. On day 0, save roles and desired responsibilities, choose explicit location/seniority/employment preferences, add a small varied watchlist, and optionally review sanitized CV text before enabling consent.
2. Enable a daily time in Settings. Keep the computer and API process running at that time; local scheduling cannot refresh while the host is asleep or offline.
3. Each day, open Radar and review newly discovered jobs by posting date. Treat “date unavailable” as unknown, inspect the original posting for high-priority jobs, then save or mark applied.
4. Record the date, sync status, sources completely/partially checked, verified new jobs, date coverage, recommendation groups, duplicate reconciliations, detail fetches avoided, Jev/DeepSeek calls and cache hits, estimated cost, and any false positive/false new.
5. At the end, review a handful of accepted and rejected roles against the full JD, note blocked or stale sources, and decide whether role preferences or date filters need adjustment. Keep provider failures separate from “no new jobs found.”
