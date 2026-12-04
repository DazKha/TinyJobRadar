# TinyJobRadar

TinyJobRadar is a local, personalized inbox for public job postings. Follow career pages and job boards, describe the work and locations you want, and refresh to see new, reposted, updated, and previously known roles. The app keeps an SQLite history so a posting that disappears and returns is not treated as unseen just because its URL changed.

The V3 implementation focuses on reliable incremental discovery: TinyFish leads discovery and page acquisition, a deterministic novelty layer reconciles identities and posting evidence, Jev evaluates JD fit, and DeepSeek is reserved for cached search planning, conditional query refinement, and grounded explanations. Demo mode remains simulated and provider-free.

## Quick start

Requires Python 3.11+ and Node.js 22.12+.

~~~sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
npm ci --prefix frontend
npm run build --prefix frontend
JOBRADAR_MODE=demo JOBRADAR_DB=/tmp/tinyjobradar-demo.db \
  .venv/bin/python -m uvicorn app:app --host 127.0.0.1 --port 8000
~~~

Open [TinyJobRadar](http://127.0.0.1:8000). Demo mode uses visibly simulated jobs and does not call TinyFish, Jev, or DeepSeek. The command above keeps this run's database under `/tmp`; stop the server with Ctrl+C. For frontend development, run `npm run dev --prefix frontend` alongside FastAPI.

### Database files

Without `JOBRADAR_DB`, the app uses persistent `demo.db` or `live.db` in the repository root, selected by `JOBRADAR_MODE`. Demo and Live keep separate job history, sources, and preferences. `JOBRADAR_DB` selects a specific SQLite file; using the same path reuses that database after restart. A `/tmp/...db` path is not automatically deleted, and changing the path creates or opens a different database.

## Use Live discovery

Copy .env.example to .env, set JOBRADAR_MODE=live, and configure the server-side keys:

- TINYFISH_API_KEY for TinySearch, TinyFetch, and the separately confirmed TinyAgent fallback;
- JEV_API_KEY for canonical JD fit decisions;
- DEEPSEEK_API_KEY for cached search planning, conditional query refinement, and shortlisted explanations.

Restart FastAPI after changing .env. Keep all keys server-side. Live refreshes can use provider credits.

To use the normal persistent Live database, start FastAPI with `JOBRADAR_MODE=live` and omit `JOBRADAR_DB`; this reuses `live.db`. To keep a test separate, set a fixed path such as `JOBRADAR_DB=/tmp/tinyjobradar-live.db`. Do not reuse a production database path when you want an isolated run. A manual Live refresh makes real provider requests. For this branch, review the provider-budget accounting caveat in [V3 evaluation](docs/EVALUATION_V3.md) before another Live refresh; the previous validation could not certify the cumulative search-planner request count.

## How refresh works

1. TinyFish searches the configured source domain and reads the public listing page. Recognized public ATS feeds remain as structured-data paths.
2. Search results are leads. Individual posting pages are fetched and checked before becoming job records. TinyFetch sends at most ten URLs per request.
3. Unseen and unresolved candidates are prioritized. Candidates over the per-source detail budget remain in SQLite for a later refresh, and the run is marked incomplete.
4. Stable job identities link URL aliases and source observations. Namespaced requisition IDs and exact corroborating fields can resolve an identity; uncertain near matches are recorded for review rather than merged.
5. Reliable source publication dates remain separate from first discovery and content-change dates. Missing or conflicting dates stay unknown or retain stronger existing evidence.
6. Jev decides JD relevance. Shared evaluation and explanation caches avoid repeating successful work for identical effective inputs. DeepSeek cannot change Jev's decision.

The search planner is generated from roles, desired responsibilities, location, seniority, and source metadata. It never receives CV text. Plans are cached until relevant preferences or source configuration changes. A single batched refinement request is considered only when deterministic diagnostics show poor search coverage. Zero new jobs alone never triggers it. Python keeps the source domain, location/seniority constraints, and request budgets.

TinyAgent is off the default path. The Watchlist action requires a separate confirmation, reveals public listing links only, and stops at CAPTCHA, login, or access denial. Uncertain paid requests are not replayed automatically.

## Personal profile and privacy

Preferences apply to future refreshes. Existing jobs and saved/applied/read state remain in the local database.

One PDF CV can be extracted locally, previewed, edited, redacted, consented, replaced, or deleted. Only sanitized text may reach Jev or DeepSeek after explicit consent. CV data is not sent to TinyFish discovery or the search planner. Files stay under ignored data/private/cv/.

## Daily refresh

Automatic daily refresh is opt-in under Preferences. It uses the same sync service as a manual refresh and defaults to Asia/Ho_Chi_Minh. The local scheduler only runs while the FastAPI process and host are online; use an external system scheduler if unattended hosting is needed.

## Verification

~~~sh
.venv/bin/python -m pytest -q
npm run build --prefix frontend
git diff --check
~~~

Provider tests use mocked HTTPX transports. The test harness clears configured provider credentials by default, and tests provide fake keys where needed; the suite does not intentionally spend provider credits. For the offline browser workflow, start a Demo server on port 8765 with an isolated temporary database, then run `node frontend/scripts/smoke.mjs`. Read the script before setting any `JOBRADAR_QA_*` variables; do not set `JOBRADAR_QA_PAID_SOURCE` unless you intend to authorize a paid Live sync.

## Engineering notes

- [V3 architecture](docs/ARCHITECTURE_V3.md)
- [Novelty Engine](docs/NOVELTY_ENGINE_V3.md)
- [Search planner](docs/SEARCH_PLANNER_V3.md)
- [Evaluation status](docs/EVALUATION_V3.md)
- [V3 decisions](docs/DECISIONS_V3.md)
- [Implementation progress](PROGRESS.md)
- [V3 implementation plan](PLAN_V3.md)

The current implementation is a single-user local app: FastAPI, React/TypeScript, and SQLite. TinyFish provides public-web breadth, while deterministic Python orchestration owns URL validation, source restrictions, candidate budgets, identity, caching, and retries. This keeps the TinyFish ecosystem central without turning source discovery into a collection of custom scrapers or an unrestricted agent loop.

## Demo screenshots

Captured from the running, provider-free Demo application during the V3 browser workflow:

![V3 Discover inbox](docs/screenshots/v3/discover-demo.png)

![V3 Sync History](docs/screenshots/v3/sync-history-demo.png)

![V3 Discover on mobile](docs/screenshots/v3/discover-mobile.png)

## Known limits

- Public career pages can redirect, change layout, or block automated access. A blocked or partial source remains visible in coverage.
- The bounded V3 live sample is documented in [evaluation results](docs/evaluation/v3-live-results.json). It is exploratory, with incomplete source coverage and too little ground truth to claim reliable recall or recommendation accuracy.
- A local scheduler cannot run while the app is closed or the host is asleep.
- The local app has no authentication or multi-user isolation. Bind it to loopback and use one worker.
