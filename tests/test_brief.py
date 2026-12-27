import json

from reviewdesk.brief import Stats, build_lines, issue_line
from reviewdesk.clustering import Cluster
from reviewdesk.llm.client import LlmError
from tests.test_worker_integration import FakeClient

CLUSTERS = [Cluster(topic="room_condition", count=2, max_severity=3, example="The AC failed.")]
TEMPLATE = "Top issue (2x): The AC failed."


def reply(line: str) -> str:
    return json.dumps({"line": line})


def test_without_a_model_every_line_comes_from_code() -> None:
    stats = Stats(total=5, analysed=4, complaints=3, safety=1, previous_complaints=2)
    assert build_lines(None, "m", stats, CLUSTERS) == [
        "Reviews: 5. Complaints: 3 (week before: 2). Analysed so far: 4.",
        "Safety flags: 1.",
        TEMPLATE,
    ]
    assert issue_line(None, "m", []) == "No complaint groups yet."


def test_a_grounded_model_line_is_used() -> None:
    client = FakeClient([reply("2 guests said the AC failed.")])
    assert issue_line(client, "m", CLUSTERS) == "2 guests said the AC failed."


def test_invented_numbers_fall_back_to_the_template() -> None:
    for line in ("7 guests said the AC failed.", "Five guests said the AC failed."):
        assert issue_line(FakeClient([reply(line)]), "m", CLUSTERS) == TEMPLATE


def test_model_failures_fall_back_to_the_template() -> None:
    for outcome in (LlmError("down"), "not json", reply("")):
        assert issue_line(FakeClient([outcome]), "m", CLUSTERS) == TEMPLATE
