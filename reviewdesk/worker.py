import argparse
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from reviewdesk.alert_sender import AlertNotFound, send_alert
from reviewdesk.alerts import primary_category, raise_alert
from reviewdesk.brief import PROMPT_VERSION as BRIEF_PROMPT_VERSION
from reviewdesk.config import get_settings
from reviewdesk.db import connect
from reviewdesk.embeddings import Embedder, load_embedder
from reviewdesk.extraction.extract import ChatClient, ExtractionInvalid, extract_review
from reviewdesk.extraction.lexicon import find_safety_hits
from reviewdesk.extraction.prompt import PROMPT_VERSION
from reviewdesk.extraction.store import find_cached_extraction, save_extraction
from reviewdesk.llm.client import CallRecord, GroqClient, LlmRateLimited
from reviewdesk.notify import ConsoleNotifier, Notifier, TelegramNotifier
from reviewdesk.weekly import deliver_brief, enqueue_due_briefs

logger = logging.getLogger(__name__)
HANDLED_KINDS = ("extract_review",)

CLAIM_JOB = """
UPDATE jobs
SET status = 'running', locked_at = now(), attempts = attempts + 1, updated_at = now()
WHERE id = (
    SELECT id FROM jobs
    WHERE status = 'queued' AND run_at <= now() AND kind = ANY(%s)
    ORDER BY (kind = 'send_alert') DESC, (kind = 'generate_brief'), run_at, created_at
    LIMIT 1
    FOR UPDATE SKIP LOCKED
)
RETURNING id, hotel_id, kind, payload, attempts, max_attempts
"""

INSERT_EMBED_JOB = """
INSERT INTO jobs (hotel_id, kind, payload, dedupe_key)
VALUES (%s, 'embed_review', %s, %s)
ON CONFLICT (kind, dedupe_key) WHERE dedupe_key IS NOT NULL DO NOTHING
"""

LOAD_SUMMARY = """
SELECT summary_en FROM extractions
WHERE review_id = %s
ORDER BY created_at DESC
LIMIT 1
"""

UPSERT_EMBEDDING = """
INSERT INTO embeddings (review_id, model, embedding)
VALUES (%s, %s, %s::vector)
ON CONFLICT (review_id) DO UPDATE SET
    model = EXCLUDED.model, embedding = EXCLUDED.embedding
"""


class PermanentJobError(Exception):
    """The job can never succeed, so it must not be retried."""


@dataclass(frozen=True)
class Job:
    id: UUID
    hotel_id: UUID
    kind: str
    payload: dict[str, Any]
    attempts: int
    max_attempts: int


def claim_job(conn: psycopg.Connection[Any], kinds: tuple[str, ...] = HANDLED_KINDS) -> Job | None:
    if not kinds:
        return None
    row = conn.execute(CLAIM_JOB, (list(kinds),)).fetchone()
    conn.commit()
    if row is None:
        return None
    return Job(
        id=row["id"],
        hotel_id=row["hotel_id"],
        kind=row["kind"],
        payload=row["payload"],
        attempts=row["attempts"],
        max_attempts=row["max_attempts"],
    )


def finish_job(conn: psycopg.Connection[Any], job_id: UUID) -> None:
    conn.execute(
        "UPDATE jobs SET status = 'succeeded', locked_at = NULL, last_error = NULL, "
        "updated_at = now() WHERE id = %s",
        (job_id,),
    )


def retry_or_fail(
    conn: psycopg.Connection[Any],
    job: Job,
    error: str,
    delay_seconds: float,
    permanent: bool = False,
) -> None:
    if permanent or job.attempts >= job.max_attempts:
        conn.execute(
            "UPDATE jobs SET status = 'failed', locked_at = NULL, last_error = %s, "
            "updated_at = now() WHERE id = %s",
            (error[:2000], job.id),
        )
        return
    conn.execute(
        "UPDATE jobs SET status = 'queued', locked_at = NULL, last_error = %s, "
        "run_at = now() + make_interval(secs => %s), updated_at = now() WHERE id = %s",
        (error[:2000], delay_seconds, job.id),
    )


def postpone_job(conn: psycopg.Connection[Any], job: Job, seconds: float) -> None:
    conn.execute(
        "UPDATE jobs SET status = 'queued', locked_at = NULL, attempts = attempts - 1, "
        "last_error = 'rate limited', run_at = now() + make_interval(secs => %s), "
        "updated_at = now() WHERE id = %s",
        (seconds, job.id),
    )


def requeue_stale(conn: psycopg.Connection[Any], older_than_seconds: float = 600.0) -> int:
    conn.execute(
        "UPDATE jobs SET status = 'failed', locked_at = NULL, last_error = 'worker crashed', "
        "updated_at = now() WHERE status = 'running' AND attempts >= max_attempts "
        "AND locked_at < now() - make_interval(secs => %s)",
        (older_than_seconds,),
    )
    cursor = conn.execute(
        "UPDATE jobs SET status = 'queued', locked_at = NULL, updated_at = now() "
        "WHERE status = 'running' AND locked_at < now() - make_interval(secs => %s)",
        (older_than_seconds,),
    )
    conn.commit()
    return cursor.rowcount


def handle_extract_review(
    conn: psycopg.Connection[Any], client: ChatClient, model: str, job: Job
) -> None:
    try:
        review_id = UUID(job.payload["review_id"])
    except (KeyError, ValueError, TypeError) as exc:
        raise PermanentJobError("job payload has no valid review_id") from exc
    row = conn.execute(
        "SELECT body, content_hash FROM reviews WHERE id = %s", (review_id,)
    ).fetchone()
    if row is None:
        raise PermanentJobError("review not found")
    extraction = find_cached_extraction(conn, row["content_hash"], model, PROMPT_VERSION)
    if extraction is None:
        extraction = extract_review(client, model, row["body"])
    hit_objects = find_safety_hits(row["body"])
    hits = [hit.label for hit in hit_objects]
    extraction_id = save_extraction(conn, review_id, model, PROMPT_VERSION, extraction, hits)
    if extraction.safety_flag or hit_objects:
        category = (
            extraction.safety_category if extraction.safety_flag else primary_category(hit_objects)
        )
        if extraction.safety_flag and hit_objects:
            reason = "both"
        else:
            reason = "llm" if extraction.safety_flag else "lexicon"
        raise_alert(conn, job.hotel_id, review_id, category, reason, extraction_id)
    conn.execute(
        INSERT_EMBED_JOB,
        (job.hotel_id, Jsonb({"review_id": str(review_id)}), str(review_id)),
    )


def handle_embed_review(conn: psycopg.Connection[Any], embedder: Embedder, job: Job) -> None:
    try:
        review_id = UUID(job.payload["review_id"])
    except (KeyError, ValueError, TypeError) as exc:
        raise PermanentJobError("job payload has no valid review_id") from exc
    row = conn.execute(LOAD_SUMMARY, (review_id,)).fetchone()
    if row is None:
        raise PermanentJobError("review has no extraction")
    vector = str(embedder.embed(row["summary_en"]))
    conn.execute(UPSERT_EMBEDDING, (review_id, embedder.model_name, vector))


def handle_generate_brief(
    conn: psycopg.Connection[Any],
    client: ChatClient | None,
    brief_model: str,
    notifier: Notifier,
    default_chat_id: str,
    job: Job,
) -> None:
    try:
        week_start = date.fromisoformat(job.payload["week_start"])
    except (KeyError, ValueError, TypeError) as exc:
        raise PermanentJobError("job payload has no valid week_start") from exc
    deliver_brief(conn, client, brief_model, notifier, default_chat_id, job.hotel_id, week_start)


def handle_send_alert(
    conn: psycopg.Connection[Any], notifier: Notifier, default_chat_id: str, job: Job
) -> None:
    try:
        alert_id = UUID(job.payload["alert_id"])
    except (KeyError, ValueError, TypeError) as exc:
        raise PermanentJobError("job payload has no valid alert_id") from exc
    try:
        send_alert(conn, notifier, default_chat_id, alert_id, job.attempts >= job.max_attempts)
    except AlertNotFound as exc:
        raise PermanentJobError(str(exc)) from exc


def process_one(
    conn: psycopg.Connection[Any],
    client: ChatClient | None,
    model: str,
    context: dict[str, Any] | None = None,
    notifier: Notifier | None = None,
    default_chat_id: str = "",
    embedder: Embedder | None = None,
    brief_model: str = "",
) -> str:
    """Run at most one job. Returns idle, done, retry, failed or rate_limited."""
    kinds = ("extract_review",) if client is not None else ()
    if notifier is not None:
        kinds = (*kinds, "send_alert", "generate_brief")
    if embedder is not None:
        kinds = (*kinds, "embed_review")
    job = claim_job(conn, kinds)
    if job is None:
        return "idle"
    if context is not None:
        context["review_id"] = job.payload.get("review_id")
        is_brief = job.kind == "generate_brief"
        context["purpose"] = "brief" if is_brief else "extract"
        context["prompt_version"] = BRIEF_PROMPT_VERSION if is_brief else PROMPT_VERSION
    try:
        if job.kind == "send_alert":
            assert notifier is not None
            handle_send_alert(conn, notifier, default_chat_id, job)
        elif job.kind == "generate_brief":
            assert notifier is not None
            handle_generate_brief(conn, client, brief_model, notifier, default_chat_id, job)
        elif job.kind == "embed_review":
            assert embedder is not None
            handle_embed_review(conn, embedder, job)
        else:
            assert client is not None
            handle_extract_review(conn, client, model, job)
        finish_job(conn, job.id)
        conn.commit()
        return "done"
    except LlmRateLimited as exc:
        conn.rollback()
        postpone_job(conn, job, exc.retry_after)
        conn.commit()
        return "rate_limited"
    except (PermanentJobError, ExtractionInvalid) as exc:
        conn.rollback()
        retry_or_fail(conn, job, str(exc), 0.0, permanent=True)
        conn.commit()
        return "failed"
    except Exception as exc:
        logger.exception("job %s failed", job.id)
        conn.rollback()
        retry_or_fail(conn, job, str(exc) or type(exc).__name__, 30.0 * job.attempts)
        conn.commit()
        return "retry" if job.attempts < job.max_attempts else "failed"


INSERT_LLM_CALL = """
INSERT INTO llm_calls
    (review_id, purpose, model, prompt_version, attempt, outcome,
     latency_ms, prompt_tokens, completion_tokens, error)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
"""


def make_call_logger(
    conn: psycopg.Connection[Any], context: dict[str, Any]
) -> Callable[[CallRecord], None]:
    """Build an on_call callback that writes each LLM attempt to llm_calls and commits."""

    def log_call(record: CallRecord) -> None:
        try:
            review_id = UUID(str(context["review_id"])) if context.get("review_id") else None
        except ValueError:
            review_id = None
        conn.execute(
            INSERT_LLM_CALL,
            (
                review_id,
                context.get("purpose", "extract"),
                record.model,
                context.get("prompt_version", PROMPT_VERSION),
                record.attempt,
                record.outcome,
                record.latency_ms,
                record.prompt_tokens,
                record.completion_tokens,
                record.error[:1000] if record.error else None,
            ),
        )
        conn.commit()

    return log_call


def run_worker(
    conn: psycopg.Connection[Any],
    client: ChatClient | None,
    model: str,
    *,
    context: dict[str, Any] | None = None,
    notifier: Notifier | None = None,
    default_chat_id: str = "",
    embedder: Embedder | None = None,
    brief_model: str = "",
    poll_seconds: float = 2.0,
    rate_limit_pause_seconds: float = 300.0,
    stop_when_idle: bool = False,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Process jobs until stopped. With stop_when_idle, return once the queue is empty."""
    requeue_stale(conn)
    while True:
        result = process_one(
            conn, client, model, context, notifier, default_chat_id, embedder, brief_model
        )
        if result == "idle":
            if stop_when_idle:
                return
            requeue_stale(conn)
            enqueue_due_briefs(conn, datetime.now(UTC))
            sleep(poll_seconds)
        elif result == "rate_limited":
            logger.warning("LLM rate limit reached, pausing %.0fs", rate_limit_pause_seconds)
            waited = 0.0
            while waited < rate_limit_pause_seconds:
                if process_one(conn, None, model, context, notifier, default_chat_id) == "idle":
                    sleep(poll_seconds)
                    waited += poll_seconds


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the ReviewDesk job worker.")
    parser.add_argument("--once", action="store_true", help="process the queue, then exit")
    args = parser.parse_args(argv)
    settings = get_settings()
    logging.basicConfig(
        level=settings.log_level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    notifier: Notifier
    if settings.telegram_bot_token:
        notifier = TelegramNotifier(settings.telegram_bot_token)
    else:
        logger.warning("TELEGRAM_BOT_TOKEN is not set; alerts are only printed to the log")
        notifier = ConsoleNotifier()
    context: dict[str, Any] = {}
    with connect() as conn, connect() as log_conn:
        client: GroqClient | None = None
        if settings.groq_api_key and settings.groq_model_extract:
            client = GroqClient(settings.groq_api_key, on_call=make_call_logger(log_conn, context))
        else:
            logger.warning("GROQ_API_KEY or GROQ_MODEL_EXTRACT is not set; extraction is disabled")
        logger.info("worker started (model=%s)", settings.groq_model_extract or "none")
        try:
            run_worker(
                conn,
                client,
                settings.groq_model_extract,
                context=context,
                notifier=notifier,
                default_chat_id=settings.telegram_chat_id,
                embedder=load_embedder(settings.embedding_model),
                brief_model=settings.groq_model_brief,
                stop_when_idle=args.once,
            )
        except KeyboardInterrupt:
            logger.info("worker stopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
