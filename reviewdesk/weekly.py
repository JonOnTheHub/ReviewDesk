import logging
from dataclasses import asdict
from datetime import date, datetime, time, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import psycopg
from psycopg.types.json import Jsonb

from reviewdesk.brief import build_lines, compute_stats
from reviewdesk.clustering import cluster_items, load_items
from reviewdesk.extraction.extract import ChatClient
from reviewdesk.notify import Notifier

logger = logging.getLogger(__name__)

SEND_FROM = time(8, 0)  # Monday, hotel local time

INSERT_BRIEF_JOB = """
INSERT INTO jobs (hotel_id, kind, payload, dedupe_key, max_attempts)
VALUES (%s, 'generate_brief', %s, %s, 10)
ON CONFLICT (kind, dedupe_key) WHERE dedupe_key IS NOT NULL DO NOTHING
RETURNING id
"""


def hotel_zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (KeyError, ValueError):
        logger.warning("unknown timezone %r, using UTC", name)
        return ZoneInfo("UTC")


def week_bounds(week_start: date, zone: ZoneInfo) -> tuple[datetime, datetime]:
    start = datetime.combine(week_start, time.min, zone)
    end = datetime.combine(week_start + timedelta(days=7), time.min, zone)
    return start, end


def enqueue_due_briefs(conn: psycopg.Connection[Any], now: datetime) -> int:
    """Queue last week's brief for each hotel that is due one. Safe to call repeatedly."""
    queued = 0
    for hotel in conn.execute("SELECT id, timezone FROM hotels").fetchall():
        zone = hotel_zone(hotel["timezone"])
        local = now.astimezone(zone)
        monday = local.date() - timedelta(days=local.weekday())
        if local < datetime.combine(monday, SEND_FROM, zone):
            continue
        week_start = monday - timedelta(days=7)
        start, end = week_bounds(week_start, zone)
        has_reviews = conn.execute(
            "SELECT 1 FROM reviews WHERE hotel_id = %s AND reviewed_at >= %s "
            "AND reviewed_at < %s LIMIT 1",
            (hotel["id"], start, end),
        ).fetchone()
        if has_reviews is None:
            continue
        row = conn.execute(
            INSERT_BRIEF_JOB,
            (
                hotel["id"],
                Jsonb({"week_start": week_start.isoformat()}),
                f"{hotel['id']}:{week_start.isoformat()}",
            ),
        ).fetchone()
        queued += row is not None
    conn.commit()
    return queued


def deliver_brief(
    conn: psycopg.Connection[Any],
    client: ChatClient | None,
    model: str,
    notifier: Notifier,
    default_chat_id: str,
    hotel_id: UUID,
    week_start: date,
) -> None:
    """Build the brief once, save it, then send it. A retry resends the saved lines."""
    hotel = conn.execute(
        "SELECT name, timezone, telegram_chat_id FROM hotels WHERE id = %s", (hotel_id,)
    ).fetchone()
    select = "SELECT lines, delivered_at FROM briefs WHERE hotel_id = %s AND week_start = %s"
    brief = conn.execute(select, (hotel_id, week_start)).fetchone()
    if brief is None:
        start, end = week_bounds(week_start, hotel_zone(hotel["timezone"]))
        stats = compute_stats(conn, hotel_id, start, end)
        clusters = cluster_items(load_items(conn, hotel_id, start, end))
        lines = build_lines(client, model, stats, clusters)
        conn.execute(
            "INSERT INTO briefs (hotel_id, week_start, lines, stats) VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (hotel_id, week_start) DO NOTHING",
            (hotel_id, week_start, Jsonb(lines), Jsonb(asdict(stats))),
        )
        conn.commit()
        brief = conn.execute(select, (hotel_id, week_start)).fetchone()
    if brief["delivered_at"] is not None:
        return
    header = [f"WEEKLY BRIEF: {hotel['name']}", f"Week of {week_start.isoformat()}"]
    notifier.send(hotel["telegram_chat_id"] or default_chat_id, "\n".join(header + brief["lines"]))
    conn.execute(
        "UPDATE briefs SET delivered_at = now() WHERE hotel_id = %s AND week_start = %s",
        (hotel_id, week_start),
    )
