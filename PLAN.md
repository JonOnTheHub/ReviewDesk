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
- [ ] 4. LLM extraction (one structured call per review)
  - fields: topic, severity 1-5, safety flag, safety_category, language, summary_en
  - Groq client (rate limit, 429 backoff, cache), json_schema with json_object fallback, repair retry
  - keyword safety lexicon layer, worker job handler
  - 4b. minimal eval runner (moved up from 7) so prompt tuning is measured
- [ ] 5. Telegram safety alerts
  - Notifier interface (Telegram + Console), outbox, dedupe window, retries
- [ ] 6. Embeddings, weekly clustering, Monday 3-line brief
  - embed summary_en, topic grouping + sub-clusters, near-dupe collapse
  - brief numbers computed in code, LLM words only, number validation, hotel-local Monday schedule
- [ ] 7. Pytest eval suite
  - safety recall headline (counts + %), precision, per-language and sarcasm slices, severity accuracy
  - results printed as a table, thresholds set from the measured baseline
- [ ] 8. Chaos simulator CLI (messy synthetic batch at the API, for the live demo)
- [ ] 9. README (architecture diagram, how to run, eval numbers, "what I'd change at scale")

## V2 (parked, do not build)

Reply drafting + LLM-judge groundedness + approve-before-send · resolution tracking with 48h follow-up · Google/Booking connector · dashboard · Langfuse wiring

## Decisions log

- No ORM/Alembic; psycopg 3 + raw SQL + numbered migrations
- Safety = LLM flag OR deterministic lexicon (recall over precision)
- Embeddings run on summary_en
- Gold set authored by reviewer, spot-checked by owner; dev/test split
- "Under 2 minutes" = after images are built; seed uses precomputed extraction cache
- Migrations ship as package data; compose runs migrate before uvicorn
- Ships with API_KEY=change-me in compose, bound to 127.0.0.1 only; README must tell users to change it
