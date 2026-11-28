# JobRadar

JobRadar is a local workspace for tracking open roles. Follow public career pages, let TinyFish discover postings, then save roles and track applications. SQLite preserves user state across syncs.

![JobRadar Discover showing live postings](docs/screenshots/discover-live.png)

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

On Windows PowerShell, activate with `.venv\Scripts\Activate.ps1`. Open [JobRadar](http://127.0.0.1:8000). The default is Demo mode. Select **Sync sources** to populate the feed with clearly labeled simulated jobs. Demo mode makes no external acquisition requests. For frontend development, run `npm run dev --prefix frontend` alongside FastAPI on port 8000.

## Live mode

1. Copy `.env.example` to `.env`, set `JOBRADAR_MODE=live`, and paste your TinyFish API key into `TINYFISH_API_KEY`. Restart FastAPI.
2. Open **Watchlist** and add a permitted public careers or recruitment listings URL, or use a popular preset for Bosch Vietnam, VNG, or TinyFish. Presets are starting URLs; some boards may redirect or need a more specific listings page.
3. In **Preferences**, choose a title search or JD matching, add desired titles/role examples, and set a Vietnam city or remote filter. JD mode checks responsibilities and required skills, so a Developer role can match an AI Engineer target when its actual description supports the fit. Add responsibilities or paste a JD; each result shows its evidence-based match explanation. Location matching recognizes common Vietnamese and English city aliases.
4. Select **Sync source** or **Sync sources** and watch **Sync history**. Discover shows source provenance and links back to the posting. **Saved**, **Applied**, and **Manual import** work in both modes.

Use a single Uvicorn worker bound to loopback. Live and Demo use separate database files by default. Set `JOBRADAR_DB` to override the file location. Agent runs may incur charges. If a run times out, use its remote ID to check the provider before launching another run. Only public listings are in scope. LinkedIn listings can be added manually.

## Verification

```sh
python diagnose.py
python -m pytest -q
npm run build --prefix frontend
```

The [live validation CLI](live_check.py) runs one potentially billable acquisition through the application provider. Run it with a fresh database when the server is active.

```sh
mkdir -p results
JOBRADAR_DB=results/validation.db python live_check.py https://jobs.ashbyhq.com/linear \
  --name Linear --keywords '' --location '' --seniority '' --confirm-paid-run
```

For the Chromium smoke test, start a separate Demo instance with a fresh database on port 8765 and keep the populated Live instance on port 8000. Install Chromium with `cd frontend && npx playwright install chromium`, or set `CHROMIUM_PATH` to an installed Chromium binary. From the repository root, run `node frontend/scripts/smoke.mjs`. Set `JOBRADAR_QA_PAID_SOURCE` to an existing active source name only when you want the browser test to start a potentially billable live sync.

## Results and project notes

- The first live batch stored 60 jobs across Cloudflare, Mozilla, and Linear via Ashby. A second batch added zero and preserved saved, applied, and read state. [Live sync evidence](docs/evaluation/live-sync.json)
- TinyFish and the site-configured Chromium baseline each matched 60 out of 60 reference URLs. Chromium was faster. TinyFish used one source-independent template. [Benchmark results and methodology](docs/BENCHMARK.md)
- [Architecture and limitations](docs/ARCHITECTURE.md) · [Decision log](docs/DECISIONS.md) · [Demo script and CV bullets](docs/DEMO.md) · [Progress](PROGRESS.md)
- [Discover on desktop](docs/screenshots/discover-live.png) · [Discover on mobile](docs/screenshots/discover-mobile.png) · [Live sync history](docs/screenshots/sync-history-live.png) · [Live progress](docs/screenshots/sync-progress-live.png)
