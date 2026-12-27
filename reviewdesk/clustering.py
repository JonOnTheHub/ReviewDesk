import json
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

import numpy as np
import psycopg
from sklearn.cluster import AgglomerativeClustering

DISTANCE_THRESHOLD = 0.4  # cosine distance; lower means stricter grouping
MIN_SEVERITY = 2  # severity 1 is praise

LOAD_ITEMS = """
SELECT DISTINCT ON (r.id)
    e.topic, e.severity, r.content_hash, e.summary_en, m.embedding::text AS embedding
FROM reviews r
JOIN extractions e ON e.review_id = r.id
JOIN embeddings m ON m.review_id = r.id
WHERE r.hotel_id = %s AND r.reviewed_at >= %s AND r.reviewed_at < %s
ORDER BY r.id, e.created_at DESC
"""


@dataclass(frozen=True)
class Item:
    topic: str
    severity: int
    content_hash: str
    summary: str
    vector: list[float]


@dataclass(frozen=True)
class Cluster:
    topic: str
    count: int
    max_severity: int
    example: str


def load_items(
    conn: psycopg.Connection[Any], hotel_id: UUID, start: datetime, end: datetime
) -> list[Item]:
    """Load extracted, embedded reviews with start <= reviewed_at < end."""
    rows = conn.execute(LOAD_ITEMS, (hotel_id, start, end)).fetchall()
    return [
        Item(
            topic=row["topic"],
            severity=row["severity"],
            content_hash=row["content_hash"],
            summary=row["summary_en"],
            vector=json.loads(row["embedding"]),
        )
        for row in rows
    ]


def cluster_items(items: list[Item], threshold: float = DISTANCE_THRESHOLD) -> list[Cluster]:
    """Group similar complaints, biggest and most severe first. Identical texts count once."""
    unique: dict[str, Item] = {}
    for item in sorted(items, key=lambda i: (i.content_hash, i.summary)):
        if item.severity >= MIN_SEVERITY:
            unique.setdefault(item.content_hash, item)
    complaints = list(unique.values())
    if not complaints:
        return []
    vectors = np.array([item.vector for item in complaints])
    if len(complaints) == 1:
        labels = [0]
    else:
        model = AgglomerativeClustering(
            n_clusters=None, metric="cosine", linkage="average", distance_threshold=threshold
        )
        labels = model.fit_predict(vectors).tolist()
    clusters = []
    for label in sorted(set(labels)):
        indexes = [i for i, value in enumerate(labels) if value == label]
        members = [complaints[i] for i in indexes]
        centroid = vectors[indexes].mean(axis=0)
        central = int(np.argmax(vectors[indexes] @ centroid))
        clusters.append(
            Cluster(
                topic=Counter(m.topic for m in members).most_common(1)[0][0],
                count=len(members),
                max_severity=max(m.severity for m in members),
                example=members[central].summary,
            )
        )
    return sorted(clusters, key=lambda c: (-c.count, -c.max_severity, c.example))
