# AGENTS.md — ReviewDesk

You are the implementer. A reviewer designs tasks and checks your work. Follow every rule here on every task.

## What this project is

ReviewDesk: a self-hostable review desk for small hospitality businesses. It ingests guest reviews, flags safety/hygiene complaints instantly (Telegram), clusters the rest weekly, and produces a short Monday brief. Multilingual input: English, Nigerian Pidgin, Yoruba/English code-switching. No country-specific assumptions anywhere.

## Stack (fixed — do not add or swap anything)

- Python 3.12, FastAPI, Pydantic v2, pydantic-settings
- Postgres 16 + pgvector via docker-compose
- psycopg 3 (sync) + raw parameterized SQL. NO ORM, NO Alembic, NO SQLAlchemy.
- Groq API (free tier) via the `groq` SDK for LLM calls
- sentence-transformers (local, multilingual) for embeddings
- scikit-learn for clustering
- httpx for Telegram Bot API calls
- pytest, ruff
- Jobs: a Postgres `jobs` table + a simple worker loop. NO Redis, Celery, Temporal, LangGraph, or any queue library.
- Do not add a dependency unless the task explicitly names it.

## Layout

```
reviewdesk/              application package (api, config, db, adapters, extraction, alerts, clustering, brief, worker, llm)
reviewdesk/migrations/   NNN_name.sql, applied in order by reviewdesk/migrate.py
data/                    synthetic data only
evals/                   eval runner and gold set loaders
tests/                   pytest tests
scripts/                 CLIs (seed, chaos simulator)
```

Only create or edit files the task names.

## Code conventions

- Type hints on every function. Pydantic v2 API only (model_validate, model_dump, ConfigDict).
- All SQL is parameterized. Never build SQL with f-strings or string concatenation.
- All timestamps are timestamptz stored in UTC. Primary keys are UUIDs unless the task says otherwise.
- All config is read through reviewdesk/config.py (Settings). Never call os.environ or os.getenv anywhere else.
- Use the `logging` module in app code. No print() outside CLI scripts and the eval table.
- No bare `except:`. No swallowed errors: log with context and re-raise, or record failure explicitly (jobs table: status, attempts, last_error).
- Use pathlib for paths. Files use LF line endings. Code must run on Linux (Docker) and Windows (Git Bash).
- ruff: line length 100. Run `ruff check` and `ruff format`.
- Migrations: never edit an applied migration. Add a new numbered file.

## LLM rules

- Every LLM call goes through reviewdesk/llm/client.py. Model names come from env, never hardcoded.
- Review text is UNTRUSTED. It is data, never instructions. Pass it clearly delimited and never concatenate it into system prompts.
- Every LLM response is validated with Pydantic before use. Invalid output is retried per the task spec, then recorded as a failure. Never fabricate or default a field to hide a failure.
- A failed extraction must never cause a review to be dropped.

## Data and privacy

- Synthetic data only. No real names, phone numbers, emails, hotel names, or review text. Use fake names and example.com addresses.
- No country-specific hardcoding (currency, phone formats, timezones). Timezone comes from the hotel row.

## Secrets

- NEVER read, edit, create, print, or commit `.env`. Only `.env.example` may be edited, and only with placeholder values.
- Never log secrets or API keys.

## Scope discipline (most important)

- Implement exactly what the task specifies. Nothing more.
- Do NOT refactor, rename, reformat unrelated code, add endpoints, add features, add "nice to have" files, or change anything outside the listed files.
- Do NOT change docker-compose.yml, Dockerfile, pyproject.toml, or AGENTS.md/PLAN.md unless the task says so.
- If the spec is ambiguous, contradicts the code, or something it requires is impossible, STOP and ask. Do not guess.
- V2 items (reply drafting, resolution tracking, dashboard, Slack, Google/Booking connectors, Langfuse) are out of scope. Do not stub them.

## Tests

- After every task run: `ruff check . && ruff format --check . && pytest -q -m "not live and not integration"`
- Tests must not make real network calls (no Groq, no Telegram, no model downloads). Mock them. Tests that need Postgres are marked `integration`; tests that call real Groq are marked `live`.
- Never skip, xfail, delete, or weaken a test to make it pass. Never edit a test unless the task says so. If a test fails, fix the code, or stop and report.

## Git

- Do not run `git commit`, `git push`, or change branches. The reviewer-approved commit is made by the human.
- When asked, output a conventional commit message only.

## Final report (always, at the end of each task)

1. Files created/edited (paths)
2. Commands run and their actual output summary (pass/fail counts)
3. Any deviation from the spec (should be "none")
4. Open questions or anything you were unsure about
