# TinyJobRadar V2 — Career profile and CV feature specification

## User outcome

A user can upload one active PDF CV, inspect/edit its extracted text, consent to provider processing, and receive job matching that accounts for both career direction and demonstrated experience. The CV is private local data, not a public repository asset.

## Scope

### Upload and lifecycle
- One active CV profile in the first release.
- PDF only; initial maximum 10 MB.
- Validate file signature and parseability; do not trust filename or browser MIME type.
- Generate a random server-side storage filename. Never use the original filename as a filesystem path.
- Store PDF and extracted text under a private local directory outside frontend static roots.
- Use local PDF text extraction (pypdf is a candidate; inspect project dependencies and test before adding).
- If the document is image-only or extracted text is too short, report that OCR is unsupported; do not silently proceed with an empty CV.
- Show extracted text to the user, allow editing, and require explicit consent before any provider call.
- Replace/delete must remove the prior PDF, extracted text, consent state, and CV-dependent cache.
- Preserve jobs, saved/applied/read state, and user preferences on CV deletion.
- Keep the original local filename for display only if needed; never send it to providers.

### Privacy boundary
- Do not send PDF bytes, filesystem path, original filename, email, phone, street address, or personal contact links to Jev or DeepSeek.
- Send only the user-approved extracted text after redacting contact PII.
- Retain professional evidence: role/company names, dates, education, projects, publications, skills, responsibilities, and measurable outcomes.
- Do not log CV text, extracted text, raw provider payloads, or PII.
- Do not return extracted text in general /api/state; expose it only through a dedicated local profile endpoint used by the preview/edit screen.
- Add the private CV directory to .gitignore; tests use synthetic fixtures, never the user's actual CV.
- Explain in UI that approved sanitized CV content is sent to TypeSafe Jev for matching and DeepSeek for explanations.
- No provider request until consent is explicitly saved.

## CV-aware matching contract

Career preferences and CV evidence are distinct:
- Preferences: desired role/work, preferred location, seniority, employment type, career direction.
- CV evidence: skills, roles, projects, research/publications, education, dates, achievements.

In JD mode, shared Jev state contains sanitized CV evidence once, preferences once, and candidate records. For each candidate submit:
- one Choice: strong / possible / not_relevant / insufficient_evidence;
- Score: overall fit, skill evidence, responsibility alignment, experience fit, career alignment.

The Score primitive accepts an ordered rubric with 2–10 levels. Use five ordered levels for this product. Map the expected ordered position/index (0–4) to a display score (0–100) by multiplying by 25. Preserve the raw provider result, probabilities, and confidence. Verify the exact response schema against the official provider contract before coding; do not assume an undocumented numeric field name.

Score is not hiring probability. Choice remains the canonical decision band. Score is for within-band ranking and diagnostic explanation. If Choice and overall Score conflict materially, or confidence is low, set needs_review.

No Python weighted average or second semantic scoring model. Python may validate outputs, enforce explicit hard constraints, normalize the documented ordered Score output, and persist it.

If no active CV or no consent, preserve preference-only matching and do not imply that CV evidence was evaluated.

## Explanation output

DeepSeek returns structured JSON per candidate:
- verdict: specific, actionable conclusion;
- evidence_pairs: 2–4 pairs with exact CV excerpt, exact JD excerpt, and why they align;
- score_breakdown: explain the Jev dimensions without recalculating them;
- gaps_and_risks: classify as not demonstrated in CV, partial evidence, explicit requirement gap, or unknown;
- role_reality: summarize actual responsibilities from the JD;
- career_relevance: distinguish qualification fit from fit with the user's stated direction;
- application_strategy: actual CV experiences/projects/research to emphasize, keywords to surface, and relevant interview preparation;
- caveats: missing/ambiguous evidence.

Validate candidate IDs, schema, and every quote against the sanitized CV or fetched JD. Drop unsupported quotes. DeepSeek may not alter Jev Choice, scores, confidence, or invent facts. Do not describe a skill as absent solely because the CV does not mention it.

## Suggested API shape

Use existing FastAPI patterns and inspect current state/preferences endpoints before deciding final names:
- POST /api/cv: multipart PDF upload; returns parse status and a profile identifier, not extracted text in shared state.
- GET /api/cv: local profile metadata and preview text for the dedicated CV screen.
- PUT /api/cv: update user-edited extracted text.
- DELETE /api/cv: remove active profile and invalidate dependent caches.
- POST /api/cv/consent: record explicit consent/version for sanitized provider use.

Use CSRF/origin and loopback protections consistent with existing app. Limit upload body before reading entire file. Ensure path traversal is impossible. Avoid exposing uploaded content via static file serving.

## UI acceptance
- Upload, parse, preview, edit, consent, replace, delete.
- Clear active/consent status.
- Clear message for scanned PDF / unsupported OCR.
- Explain which providers receive sanitized CV text.
- User can continue using TinyJobRadar without uploading a CV.
- A CV change visibly invalidates prior CV-based match results and triggers rematching only on the next explicit sync.

## Test cases
- valid text PDF;
- invalid PDF signature despite .pdf extension;
- oversized PDF;
- empty/image-only PDF;
- PII redaction;
- no provider call before consent;
- payload contains sanitized CV but no file bytes/path/contact details;
- replace/delete cleanup;
- CV hash changes cache key;
- job interaction state preserved;
- malicious filename/path traversal;
- no CV data in /api/state, logs, static assets, or Git.