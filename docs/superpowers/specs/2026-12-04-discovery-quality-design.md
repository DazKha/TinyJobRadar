# TinyJobRadar Discovery Quality Sprint

## Scope

Improve trustworthy posting-date coverage, search yield, vacancy identity handling, and source-level evidence in the existing application. Keep the current backend, frontend, and provider responsibilities. Do not add TinyAgent execution, new infrastructure, or unrelated product features.

## Date evidence

Keep date extraction next to job-page normalization. Request TinyFetch HTML for individual detail pages while retaining Markdown for listings. Read TinyFetch `published_date` as provider-supplied page metadata, and parse structured `JobPosting.datePosted` only when the JSON-LD object identifies the vacancy on the fetched page. Add visible English and Vietnamese publication labels and explicit relative dates, preserving raw evidence, observation time, source, and confidence. Reject future dates and conflicting publication evidence conservatively; ignore `dateModified`, HTTP timestamps, search timestamps, and unrelated JSON-LD. Relative-date evidence is resolved against its recorded observation time and is not re-aged when replayed from cache. If evidence does not meet these rules, retain an unknown date.

## Search and scheduling within sync

Preserve deterministic role queries as the baseline. Add cached planner terms as bounded complementary queries, with per-query-class counters for leads, valid posting URLs, verified jobs, unique relevant vacancies, and duplicate hits. Use at most the existing configured query/refinement budgets. Refine only when diagnostics show poor search quality, never only because there are no new vacancies. Order unseen candidates ahead of known candidates and old deferred queue entries, while retaining deferred work.

## Identity and evaluation

Stop stripping `www` from hosts during URL canonicalization. Keep only recognized tracking-parameter removal. Use conservative normalization that folds case and whitespace but retains punctuation and numeric/negation/technology distinctions in fingerprints. Version normalization, content, vacancy identity, evaluation, and explanation fingerprints. Promote an old cache entry only if recomputing its original fingerprint against current input proves equivalent normalization and all old input fields still match; otherwise leave the cache entry unused. Extend external identity extraction to reliable, employer-scoped posting identifiers from supported structured metadata. Continue to require strong vacancy evidence to merge records; identical JD fingerprints can share evaluation cache entries but cannot merge vacancies.

Keep deterministic role queries as the baseline and cached LLM-generated terms as a complement. Attribute lead, verification, recommendation, duplicate, latency, and usage outcomes by query class. Disable conditional refinement when the live sample shows no verified relevant-job yield. Reserve detail-fetch capacity for the oldest unresolved candidates on every run so newly surfaced and recent leads do not permanently starve the backlog.

## Evidence, tests, and validation

Add focused replay fixtures for English/Vietnamese and structured dates, unrelated or conflicting JSON-LD, future and cached-relative dates, URL host distinctions, metadata identity, historical resurfacings, cross-source duplicates, same-JD distinct vacancies, material requirement changes, concurrency, and reposts. Extend source diagnostics and the benchmark report with lead and duplicate counts, verified/date-verified jobs, relevant recommendations, extraction failures, coverage state, latency, and measured provider usage.

After the new cumulative provider budget is confirmed, run the actual sync pipeline against an isolated database and public Bosch, TinyFish, VNG, ITviec, and VietnamWorks sources where accessible. Run two consecutive refreshes against the same database, inspect individual evidence URLs and records, and record inaccessible or partial sources without bypassing restrictions. TinyAgent remains disabled. If the approved budget cannot cover all proposed sources or repeat runs, report the reduced coverage explicitly.

## Acceptance

- No unsupported date becomes a publication date.
- Newly observed jobs are prioritized without starvation of deferred candidates.
- LLM planner terms add measurable, separately attributed search coverage without replacing deterministic queries.
- Identity normalization does not collapse distinct hosts or vacancies based only on shared content.
- Controlled repeat refresh reuses details and successful AI caches for unchanged effective inputs.
- Live results and limitations are reported per source; no recall claim is made without a verified inventory.
