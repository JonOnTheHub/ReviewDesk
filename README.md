# ReviewDesk

A self-hosted review desk for small hotels. It reads guest reviews, sends a Telegram alert when one reports a safety or hygiene problem, groups repeat complaints, and messages the owner a short brief every Monday.

It handles English, Nigerian Pidgin, Yoruba and mixed-language reviews. A safety complaint buried in a long, friendly review can sit unread for days; this is built to surface it.

## How it works

```mermaid
flowchart LR
    CSV[CSV upload] --> API[FastAPI]
    API --> DB[(Postgres + pgvector)]
    API -- keyword hit --> ALERT[Safety alert]
    DB --> W[Worker]
    W -- one call per review --> LLM[Groq LLM]
    W -- English summary --> EMB[Local embedding model]
    LLM -- safety flag --> ALERT
    EMB --> GROUP[Group similar complaints]
    GROUP --> BRIEF[Monday brief]
    ALERT --> TG[Telegram]
    BRIEF --> TG
```

- **Two safety layers.** A review is flagged if the LLM *or* a keyword list says so. Keyword alerts are raised at upload, so they still work when the LLM is down or rate-limited.
- **Code does the counting.** The LLM words only the "top complaint" line of the brief. A line containing a number it was not given is replaced by a template.
- **Grouping across languages.** Each review is summarised in English, embedded locally, and clustered by similarity.
- **One database, no extra services.** The job queue and alert outbox are Postgres tables.

## Run the demo

You need Docker. The first build downloads PyTorch and an embedding model: the image is about 3 GB, and on a slow connection the build took about 50 minutes. Later starts take seconds.

```bash
cp .env.example .env
docker compose up -d --build --wait
docker compose exec -T app python -m reviewdesk.simulate
```

The simulator sends 13 synthetic reviews, plus one repeat and one broken row. You should get 4 safety alerts straight away and a weekly brief a few minutes later. Briefs go out from Monday 08:00 hotel time, so before that on a Monday you will have to wait.

**Keys are optional but change what you see:**

| `.env` setting | Without it |
|---|---|
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | Alerts and briefs are printed in `docker compose logs worker` |
| `GROQ_API_KEY` (free tier) | Keyword alerts and counts still work; no AI summaries or grouping |

Change `API_KEY` before using this for anything real. The Compose database password is a demo value too. Both services listen on `127.0.0.1` only.

## Use your own reviews

A demo hotel (`demo-hotel`) is created at startup. Add your own:

```bash
docker compose exec -T db psql -U reviewdesk -d reviewdesk \
  -c "INSERT INTO hotels (slug, name, timezone) VALUES ('my-hotel', 'My Hotel', 'Africa/Lagos');"
```

Upload a CSV with the columns `external_id`, `body`, `reviewed_at` (ISO date), and optionally `rating`, `rating_max`. Other columns are ignored.

```bash
curl -X POST "http://127.0.0.1:8000/v1/reviews/csv?hotel=my-hotel&source=csv" \
  -H "X-API-Key: $API_KEY" --data-binary @reviews.csv
```

Uploading the same rows again does nothing.

## Evaluation

The gold set is 150 **synthetic**, hand-labelled reviews: 100 for development and 50 held out. Results on the 50 held-out reviews, 24 of them safety complaints:

| Layer | Caught | Recall (95% interval) | False alarms |
|---|---|---|---|
| LLM (`openai/gpt-oss-20b`) | 23/24 | 96% (80–99%) | 2/26 |
| Keyword list | 24/24 | 100% (86–100%) | 0/26 |
| Combined | 24/24 | 100% (86–100%) | 2/26 |

Read these with care:

- **The LLM row is the fairest number.** The prompt was tuned only on the development reviews. The keyword list was written while looking at all 150, so its score (and the combined one) is optimistic.
- **The sample is small** and synthetic, written by the same process that built the system. Real reviews will be messier.
- **Other fields are weaker:** topic 66%, exact severity 64% (within one step 96%), language 86%, safety category 86%.

Full output: [`evals/results_test.txt`](evals/results_test.txt). Re-run with `python -m evals.run --split dev`.

## Limits

- CSV upload only; no connectors to Google, Booking or social media.
- One API key covers every hotel, so this is not ready for multiple separate customers.
- Groq's free tier allows roughly 100 requests a day per model. Larger volumes queue up.
- Review text goes to Groq for extraction and to Telegram in alert excerpts. Check that this suits your guests' privacy before using real data.
- Only identical review text is de-duplicated in alerts (7 days).
- The grouping threshold rests on very few examples.
- Only the previous week's brief is sent; older missed weeks are skipped.

## What I would change at scale

- Per-business authentication and data isolation.
- Connectors that pull reviews in, instead of CSV files.
- A paid or self-hosted LLM, with batching.
- Run more workers (jobs are already claimed with `SKIP LOCKED`; rate limiting would need to be shared).
- Persist complaint groups and track each to resolution: who owns it, was it fixed, did it come back.
- Evaluate on real, consented reviews.

## Talking to a business

I asked the owner of a lounge in Lagos how he handles reviews. He reads them only sometimes; mostly his social media handler reads, replies and flags what matters. That is one conversation, not research, but it suggests the daily user may not be the owner, and that reviews need to arrive without anyone exporting a file.

## Development

```bash
pip install -e ".[dev]"
docker compose up -d --wait db
API_KEY=x pytest -q                  # unit tests
API_KEY=x pytest -q -m integration   # needs the database
ruff check . && ruff format --check .
```

Stack: Python 3.12, FastAPI, Pydantic v2, psycopg 3 with raw SQL, Postgres 16 + pgvector, Groq, sentence-transformers, scikit-learn.

Built with an AI coding agent writing the implementation from reviewed, task-by-task specs.

## Licence

MIT
