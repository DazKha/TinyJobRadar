# Codex handoff — TinyJobRadar V2

You are continuing an existing repository, not starting a new project.

## Read first

1. AGENTS.md
2. PLAN_V2.md
3. docs/ARCHITECTURE_V2.md
4. docs/DECISIONS_V2.md
5. docs/PROVIDER_CONTRACTS_V2.md
6. docs/EVALUATION_V2.md
7. README.md, current docs, app.py, frontend contracts, migrations, and tests.

The current code is the source of truth for V1 behavior. The V2 docs define the target. Do not assume V2 is implemented.

## Execution instructions

1. Inspect git status and current branch. Preserve uncommitted user work.
2. Create implementation/v2-lean from the current handoff branch before application-code changes. Do not work on main.
3. Run baseline tests and frontend build; record pre-existing failures.
4. Audit app.py, frontend/src/api.ts, frontend/src/main.tsx, SQLite migrations, and tests.
5. Execute PLAN_V2.md phases in order. Do not stop after another plan.
6. Keep the implementation lean. Reuse FastAPI, React/TypeScript, SQLite, HTTPX, URL canonicalization, persistence, and SSE code.
7. Use HTTPX for documented TinyFish, TypeSafe System One, and DeepSeek contracts. Do not add an agent framework or unnecessary SDK dependency.
8. Preserve JEV_API_KEY and DEEPSEEK_API_KEY from the user's local .env. Do not rename or print values. Send JEV_API_KEY as TypeSafe Bearer auth and DEEPSEEK_API_KEY as DeepSeek Bearer auth.
9. Keep secrets server-side. Do not add .env to Git, logs, screenshots, API responses, or frontend bundles.
10. Automated tests use mocked HTTPX transports. No live calls from pytest, app startup, or Demo mode.
11. Provide explicit opt-in live validation. Do not spend TinyFish, Jev, or DeepSeek credits unless the user explicitly starts the live validation.
12. Do not auto-retry billable requests after ambiguous timeout/disconnect. Keep remote Agent IDs and explain uncertainty.
13. Do not use TinyAgent to bypass CAPTCHA, login, access denial, or other restrictions.
14. Do not invent step counts, costs, posting fields, match evidence, or benchmark results.
15. Run python -m pytest -q, npm run build --prefix frontend, and git diff --check. Run browser smoke if Chromium is available.
16. Update README, AGENTS.md, architecture/decision/evaluation docs, and PROGRESS.md to reflect verified behavior. Distinguish mocked tests from live validation.
17. Report changed files, tests, provider calls (mocked/live), usage tokens, Agent steps/cost if available, and remaining limitations.

## Priority

1. Search + Fetch acquisition.
2. Jev batched JD decisions.
3. DeepSeek batched explanations.
4. Explicit TinyAgent fallback and source blocking.
5. Run metrics, cache, and minimal UI.
6. Bosch/VNG/zero-result regressions and docs.

## Decisions already made

- Product: TinyJobRadar.
- Matching: hybrid, with minimal deterministic hard constraints and Jev semantic decisions.
- Explanation: DeepSeek.
- Acquisition: TinySearch + TinyFetch first.
- TinyAgent: fallback only, explicit approval, narrow listing-link task.
- No LangGraph, vector database, embeddings, or multi-agent design.
- Keep local-first app and SQLite.



## New approved requirements — freshness, CV, and explanation quality

The user approved three additions after the original handoff. Read the amendment at the end of PLAN_V2.md and docs/CAREER_PROFILE_V2.md. These requirements supersede any earlier conflicting V2 text.

1. Fix freshness semantics. A job posted in May and first discovered in November must not show New. Keep source posted date separate from first_seen/last_seen. Add the 24h/3d/7d/14d/30d/Any time filter, default 30 days, with unknown dates shown separately.
2. Add one-active-CV PDF upload, local text extraction, preview/edit, PII redaction, explicit consent, replace/delete, and ignored private storage. Do not hardcode a local machine path or commit the CV. The local file path supplied by the user may be used only for a local smoke test if available.
3. Use Jev Choice plus five Score questions per candidate in JD mode. Keep Choice as the decision band; Score is a 0–100 normalized fit signal, not a hiring probability.
4. Improve DeepSeek output into structured CV↔JD evidence pairs, score interpretation, gaps/risks, role reality, career relevance, and concrete application strategy. Validate every quote against its source.
5. Keep preferences separate from CV evidence. If no CV is active/consented, retain preference-only matching.

Implement these as part of the same V2 plan; do not create a separate framework or rewrite the app. Update tests, schema, frontend types, and docs. Never make provider calls before explicit consent to send sanitized CV text.
