# Search planner V3

## Purpose and boundary

DeepSeek helps expand role terminology and diagnose measured discovery-quality problems. It does not run tools, select arbitrary URLs, or control the sync loop. Python constructs and validates every query and owns source restrictions, location/seniority terms, provider calls, budgets, and stop conditions.

The planner never receives a CV, fetched page, search snippet, job description, API key, or local file path. It receives relevant role/responsibility preferences and source metadata only.

## Cached initial plan

The versioned plan schema contains:

- one to three role groups;
- up to six unique safe keywords per group, with at most twelve total;
- up to six location aliases; and
- up to six seniority aliases.

Plan keys hash canonical preferences, source ID/name/type/domain, DeepSeek model, and prompt version. Schedule time is excluded. A valid plan is reused until one of those inputs changes. A deterministic template supplies meaningful core/adjacent terms when DeepSeek is unavailable or returns invalid JSON. A no-key fallback is cached without preventing plan generation if a key is added later.

The first plan generates at most two search queries per generic source. The query builder pins each query to the watched host. General boards add seniority terms; company career pages emphasize roles and geography and allow adjacent titles for Jev to judge from the JD.

Recognized ATS integrations continue to use their structured public feeds and do not need search-plan queries.

## Conditional refinement

The discovery stage records counts for search results, source-owned posting URLs, known and unseen URLs, navigation URLs, ownership mismatches, available posting-date hints, listing access, coverage, and duplicate ratio.

Refinement is eligible only when the search evidence indicates a problem and there is unused detail budget. Current triggers include search results that resolve to no source-owned posting URL or a failed listing check where search returns only known URLs. A successful listing with no unseen jobs, or zero search results by itself, is not a trigger.

Eligible source diagnostics are combined into one DeepSeek request per sync. The response is strict JSON keyed to eligible source IDs. Supported actions are stop, rewrite query, broaden role terms, or suggest an interactive fallback. The model returns only bounded role terms and a short reason—never a URL or raw query. Python rejects malformed/unknown sources and builds at most one extra domain-restricted TinySearch query per eligible source. A suggestion to use TinyAgent does not start it; user confirmation is still required.

If DeepSeek refinement is unavailable or malformed, the initial acquired records and coverage state remain usable. No automatic refinement retry runs in the same sync.

## Trust and execution

Queries are composed from sanitized terms and Python-owned domain/location/seniority constraints. Search snippets and page contents are excluded from planner input, which keeps prompt injection from controlling execution. LLM output cannot widen the source domain, change the candidate budget, run arbitrary tools, or bypass blocked-source behavior.

Search-plan calls and refinement calls have separate telemetry. Token counts are shown only when returned by DeepSeek. The app does not estimate DeepSeek charges from tokens, and TinyFish wallet charges are not reported by the provider API responses used here.
