from reviewdesk.clustering import Item, cluster_items


def item(text: str, vector: list[float], topic: str = "facilities", severity: int = 3) -> Item:
    return Item(topic=topic, severity=severity, content_hash=text, summary=text, vector=vector)


def test_similar_complaints_group_across_topics() -> None:
    clusters = cluster_items(
        [
            item("breakfast ended early", [0.0, 1.0], topic="food_beverage"),
            item("ac broken", [1.0, 0.0], severity=4),
            item("ac not cooling", [0.9, 0.1], topic="room_condition"),
        ]
    )
    assert [(c.count, c.max_severity) for c in clusters] == [(2, 4), (1, 3)]
    assert clusters[0].example in {"ac broken", "ac not cooling"}
    assert clusters[1].topic == "food_beverage"


def test_praise_is_ignored_and_identical_text_counts_once() -> None:
    same = item("ac broken", [1.0, 0.0])
    praise = item("great stay", [0.0, 1.0], severity=1)
    clusters = cluster_items([same, same, praise])
    assert [(c.count, c.example) for c in clusters] == [(1, "ac broken")]


def test_no_complaints_gives_no_clusters() -> None:
    assert cluster_items([]) == []
