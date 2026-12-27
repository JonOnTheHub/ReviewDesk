# PLAN.md — ReviewDesk MVP

Status key: [ ] not started · [~] in progress · [x] done (review passed)

## MVP

- [x] 1. Skeleton, docker-compose, config, DB schema
  - repo skeleton, pyproject, .gitattributes (LF), .env.example, ruff/pytest config
  - docker-compose (app + postgres/pgvector; worker service and baked embedding model come later, step 4 and step 6).
  - Settings, migration runner, schema (hotels, reviews, extractions, alerts, jobs, llm_calls, briefs)
  - /health, X-API-Key auth dependency
- [x] 2. Synthetic data + gold set (~150 labelled: EN, Pidgin, code-switched, sarcasm, near-dupes, hidden safety/hygiene, hard negatives, a few injection attempts)
  - static JSONL authored in ~5 chunks of ~30 (data/gold/\*.jsonl), validated by evals/gold.py
  - dev/test split (~100/50), near-duplicate groups stay in one split; no generator script
- [x] 3. Source adapter interface + CSV adapter into one Pydantic schema
  - IncomingReview schema + normalized content hash
  - SourceAdapter protocol + CSV adapter (canonical column names)
  - idempotent ingest into the DB, enqueueing one extract job per new review
  - POST CSV endpoint with X-API-Key auth and a body size cap
- [x] 4. LLM extraction (one structured call per review)
  - fields: topic, severity 1-5, safety flag, safety_category, language, summary_en
  - Groq client (rate limit, 429 backoff, cache), json_schema with json_object fallback, repair retry
  - keyword safety lexicon layer, worker job handler
  - 4b. minimal eval runner (moved up from 7) so prompt tuning is measured
  - 4.1 to 4.5 done: schema, lexicon, Groq client, prompt+extract, eval harness; 4.6 persistence + worker
- [x] 5. Telegram safety alerts
  - Notifier interface (Telegram + Console), outbox, dedupe window, retries
- [x] 6. Embeddings, weekly clustering, Monday 3-line brief
  - embed summary_en, cluster by similarity, identical texts count once
  - brief numbers computed in code, LLM words only, number validation, hotel-local Monday schedule
- [x] 7. Pytest eval suite
  - safety recall headline (counts + %), precision, per-language and sarcasm slices, severity accuracy
  - results printed as a table, thresholds set from the measured baseline
- [x] 8. Chaos simulator CLI (messy synthetic batch at the API, for the live demo)
- [x] 9. README (architecture diagram, how to run, eval numbers, "what I'd change at scale")

## V2 (parked, do not build)

Reply drafting + LLM-judge groundedness + approve-before-send · resolution tracking with 48h follow-up · Google/Booking connector · dashboard · Langfuse wiring

## Decisions log

- No ORM/Alembic; psycopg 3 + raw SQL + numbered migrations
- Safety = LLM flag OR deterministic lexicon (recall over precision)
- Embeddings run on summary_en
- Gold set authored by reviewer, spot-checked by owner; dev/test split
- "Under 2 minutes" = after images are built; the demo hotel is seeded at startup and extractions run live (no precomputed cache)
- Migrations ship as package data; compose runs migrate before uvicorn
- Ships with API_KEY=change-me in compose, bound to 127.0.0.1 only; README must tell users to change it
- Prompt v1, dev split (n=100): LLM alone caught 29/31 dangerous reviews (2/69 false alarms); combined with the keyword list 31/31. The keyword list was tuned while looking at the gold set, so its score is not held-out. Test split not yet run.
- Prompt v2 (dev, first 80 of 100): LLM alone 27/28 dangerous caught, 0/52 false alarms; v1 had 2/69 false alarms. Prompt frozen at v2.
- Repo lives at C:\dev\ReviewDesk: Docker on Windows could not read the Dockerfile from the OneDrive path (spaces and a comma in it).
- app and worker share one image (image: reviewdesk-app, pull_policy: never); worker starts after app is healthy so migrations have run.
- Groq free tier is roughly 10 requests/min, 100 requests/day: eval has a disk cache and request budget, worker postpones on 429 and pauses 5 min.
- Clustering ignores topic labels (too unreliable) and uses similarity only.
- Test split (n=50, run once): LLM alone 23/24 with 2/26 false alarms; combined 24/24. See evals/results_test.txt.
