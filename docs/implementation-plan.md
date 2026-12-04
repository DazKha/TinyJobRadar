# TinyJobRadar implementation plan

1. **Foundation:** initialize the isolated project, keep secrets and private files out of Git, document the verified provider contracts, and create the SQLite/API shell.
2. **Discovery slice:** add watchlist and preference APIs, cached search planning, TinySearch candidate discovery, TinyFetch detail retrieval, conservative date parsing, URL identity, and durable sync summaries.
3. **Personalization:** add private PDF text extraction and consent, Jev fit evaluation, DeepSeek Flash explanations, and persistent fingerprints so repeat refreshes avoid duplicate calls.
4. **Product:** build Radar, Watchlist, Saved, and Settings screens; connect refresh state and job actions; add opt-in daily scheduling.
5. **Quality:** add focused regression fixtures for identity, freshness, date evidence, cache keys, and provider failures; run local checks and, only within an authorized cap, live provider validation.
