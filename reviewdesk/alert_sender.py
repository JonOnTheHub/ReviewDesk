from datetime import datetime
from typing import Any
from uuid import UUID

import psycopg

from reviewdesk.notify import Notifier, NotifyError

CATEGORY_LABELS = {
    "hygiene": "Hygiene / pests",
    "food_safety": "Food safety",
    "fire_electrical": "Fire / electrical / gas",
    "security_theft": "Security / theft",
    "health": "Health",
    "structural": "Structural / physical hazard",
}
REASON_LABELS = {"llm": "AI", "lexicon": "keywords", "both": "AI + keywords"}
EXCERPT_CHARS = 300

LOAD_ALERT = """
SELECT a.status, a.category, a.reason, h.name AS hotel_name, h.telegram_chat_id,
       r.body, r.reviewed_at, r.source, e.severity, e.summary_en
FROM alerts a
JOIN hotels h ON h.id = a.hotel_id
JOIN reviews r ON r.id = a.review_id
LEFT JOIN extractions e ON e.id = a.extraction_id
WHERE a.id = %s
"""


class AlertNotFound(Exception):
    """The alert a send job points at does not exist."""


def build_alert_message(
    *,
    hotel_name: str,
    category: str,
    reason: str,
    body: str,
    reviewed_at: datetime,
    source: str,
    severity: int | None,
    summary: str | None,
) -> str:
    excerpt = " ".join(body.split())
    if len(excerpt) > EXCERPT_CHARS:
        excerpt = excerpt[:EXCERPT_CHARS].rstrip() + "..."
    lines = [
        f"SAFETY ALERT: {hotel_name}",
        f"Type: {CATEGORY_LABELS.get(category, category)}",
    ]
    if severity is not None:
        lines.append(f"Severity: {severity}/5")
    lines.append(f"Review ({source}, {reviewed_at:%Y-%m-%d}):")
    lines.append(f'"{excerpt}"')
    if summary:
        lines.append(f"Summary: {summary}")
    lines.append(f"Detected by: {REASON_LABELS.get(reason, reason)}")
    return "\n".join(lines)


def send_alert(
    conn: psycopg.Connection[Any],
    notifier: Notifier,
    default_chat_id: str,
    alert_id: UUID,
    final_attempt: bool,
) -> None:
    """Deliver one pending alert and record the outcome. Raises NotifyError on failure."""
    row = conn.execute(LOAD_ALERT, (alert_id,)).fetchone()
    if row is None:
        raise AlertNotFound("alert not found")
    if row["status"] != "pending":
        return
    text = build_alert_message(
        hotel_name=row["hotel_name"],
        category=row["category"],
        reason=row["reason"],
        body=row["body"],
        reviewed_at=row["reviewed_at"],
        source=row["source"],
        severity=row["severity"],
        summary=row["summary_en"],
    )
    try:
        notifier.send(row["telegram_chat_id"] or default_chat_id, text)
    except NotifyError as exc:
        conn.execute(
            "UPDATE alerts SET attempts = attempts + 1, last_error = %s, "
            "status = CASE WHEN %s THEN 'failed' ELSE status END WHERE id = %s",
            (str(exc)[:500], final_attempt, alert_id),
        )
        conn.commit()
        raise
    conn.execute(
        "UPDATE alerts SET status = 'sent', sent_at = now(), attempts = attempts + 1, "
        "last_error = NULL WHERE id = %s",
        (alert_id,),
    )
