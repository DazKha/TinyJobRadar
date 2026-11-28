# Live acquisition benchmark

Measured November 28, 2026 on the first 20 visible roles from the initial default-order listings view. Cloudflare was a client-rendered company page with a Load more control and links to Greenhouse. Mozilla rendered its listings table in the initial HTML. Linear’s public Ashby board assembled sections and links in the browser. None required login for the measured view.

The reference snapshot was captured from the rendered listings and reviewed in order against the visible source rows, including distinct links for repeated role titles. It shares extraction rules with the independently timed Chromium baseline. That dependence favors Chromium on URL overlap, and this sample does not test generalization to changing layouts, deep pagination, or filtered search. [Reference snapshot](evaluation/ground-truth.json)

## Observed results

| Source | Method | Matched / returned | Precision | Recall | Fields present | Reachable URLs | Time |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Cloudflare | Search | 0 / 10 | 0% | 0% | 50% | 8 / 10 | 1.87 s |
| Cloudflare | HTTP | 0 / 0 | — | 0% | — | — | 0.19 s |
| Cloudflare | Chromium | 20 / 20 | 100% | 100% | 83% | 20 / 20 | 4.45 s |
| Cloudflare | TinyFish | 20 / 20 | 100% | 100% | 83% | 20 / 20 | 49.77 s |
| Mozilla | Search | 0 / 4 | 0% | 0% | 50% | 2 / 4 | 1.02 s |
| Mozilla | HTTP | 20 / 20 | 100% | 100% | 50% | 20 / 20 | 0.57 s |
| Mozilla | Chromium | 20 / 20 | 100% | 100% | 67% | 20 / 20 | 2.84 s |
| Mozilla | TinyFish | 20 / 20 | 100% | 100% | 83% | 20 / 20 | 52.46 s |
| Linear on Ashby | Search | 2 / 5 | 40% | 10% | 50% | 3 / 5 | 1.45 s |
| Linear on Ashby | HTTP | 0 / 0 | — | 0% | — | — | 0.15 s |
| Linear on Ashby | Chromium | 20 / 20 | 100% | 100% | 83% | 20 / 20 | 3.56 s |
| Linear on Ashby | TinyFish | 20 / 20 | 100% | 100% | 83% | 20 / 20 | 38.91 s |

Precision and recall measure URL overlap with 20 reference links per source. Candidates are deduplicated, and Cloudflare’s two official Greenhouse hostname forms are treated as equivalent. Completeness counts populated URL, title, company, location, employment type and posting date fields. This measures presence. For example, TinyFish supplied Mozilla employment types that were absent from the list snapshot, and this benchmark does not independently verify each of those values. A reachable URL returned a successful HTTP response at an allowed detail route after bounded redirects. This check does not prove a posting is still open. Two Cloudflare search links could not be verified under the host and timeout rules. Latency excludes URL verification and local Chromium launch overhead. [Raw results](evaluation/results.json) · [CSV](../benchmark.csv)

## Cost and implementation effort

| Method | Direct variable cost observed | Source-specific work |
| --- | --- | --- |
| TinySearch | Per-query charge unavailable. The provider documents a free daily tier. | One site-scoped query and one detail URL pattern per site. |
| HTTP | No metered API used. | One detail URL pattern per site. The baseline reads anchors from initial HTML. |
| Chromium | No metered API used. | One detail URL pattern per site plus separate metadata mappings for Cloudflare cards, Mozilla rows, and Ashby cards. |
| TinyFish | A separate Mozilla run produced a **$0.048 USD** account wallet decrease. Per-run charges for the scored batch were unavailable. | No per-site extraction rules or selector changes. The same prompt and schema accepted three different URLs. |

The Mozilla wallet delta held across five readings taken at five-second intervals after the run. This measures the account balance change, so attribution assumes no other account activity. Local compute and bandwidth were outside the cost measurements. [Wallet evidence](evaluation/wallet-measurement.json)

TinyFish matched the configured browser across these sites and surfaced jobs missing from the static responses on Cloudflare and Ashby. The configured browser took under five seconds per site. For a stable server-rendered board like Mozilla, static HTTP recovered every scoped URL in 0.57 seconds. The strongest observed reason to use TinyFish is onboarding heterogeneous sources without maintaining extraction mappings.

## Reproduce

Start live mode with a fresh database, add the three configured URLs with the displayed source names, blank the preferences, and run one sync. Wait for all runs to terminate, then export `/api/state` to `results/first-sync.json`. Capture and review current reference listings and run the browser baseline in a separate invocation.

```sh
mkdir -p results
node frontend/scripts/render-jobs.mjs > results/ground-truth.json
node frontend/scripts/render-jobs.mjs > results/browser.json
python evaluate.py results/first-sync.json results/ground-truth.json results/browser.json \
  --output results/benchmark.json
```

See the README for Chromium setup. Indexed results and available jobs change over time. Run `python measure_wallet.py https://www.mozilla.org/en-US/careers/listings/ --confirm-paid-run` only when the TinyFish account is idle and a billable repeat is intended. [Source configuration](evaluation/sources.json)
