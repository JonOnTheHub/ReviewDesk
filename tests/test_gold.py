import json
from pathlib import Path
from typing import Any

import pytest

from evals.gold import load_gold


def rec(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": "g001",
        "split": "dev",
        "text": "Room was clean and staff were friendly.",
        "language": "en",
        "gloss_en": None,
        "topic": "staff_service",
        "severity": 1,
        "safety_flag": False,
        "safety_category": "none",
        "tags": [],
        "dup_group": None,
    }
    data.update(overrides)
    return data


def write(directory: Path, name: str, lines: list[str]) -> None:
    (directory / name).write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_valid_record_loads(tmp_path: Path) -> None:
    write(tmp_path, "gold.jsonl", [json.dumps(rec())])
    result = load_gold(tmp_path)
    assert len(result) == 1
    assert result[0].id == "g001"


def test_flag_category_mismatch_rejected(tmp_path: Path) -> None:
    write(tmp_path, "x.jsonl", [json.dumps(rec(safety_flag=True, safety_category="none"))])
    with pytest.raises(ValueError, match="x.jsonl:1"):
        load_gold(tmp_path)


def test_gloss_required_for_pidgin(tmp_path: Path) -> None:
    missing = tmp_path / "missing"
    missing.mkdir()
    write(missing, "gold.jsonl", [json.dumps(rec(language="pcm", gloss_en=None))])
    with pytest.raises(ValueError):
        load_gold(missing)

    present = tmp_path / "present"
    present.mkdir()
    write(
        present,
        "gold.jsonl",
        [json.dumps(rec(language="pcm", gloss_en="The room was clean."))],
    )
    result = load_gold(present)
    assert len(result) == 1


def test_duplicate_ids_rejected(tmp_path: Path) -> None:
    write(tmp_path, "gold.jsonl", [json.dumps(rec()), json.dumps(rec())])
    with pytest.raises(ValueError, match="duplicate gold id"):
        load_gold(tmp_path)


def test_dup_group_needs_two_members(tmp_path: Path) -> None:
    write(
        tmp_path,
        "gold.jsonl",
        [json.dumps(rec(tags=["near_duplicate"], dup_group="d1"))],
    )
    with pytest.raises(ValueError, match="single member"):
        load_gold(tmp_path)


def test_bad_json_reports_file_and_line(tmp_path: Path) -> None:
    write(tmp_path, "x.jsonl", [json.dumps(rec()), "{not json"])
    with pytest.raises(ValueError, match="x.jsonl:2"):
        load_gold(tmp_path)


def test_tag_rules(tmp_path: Path) -> None:
    hidden = tmp_path / "hidden"
    hidden.mkdir()
    write(
        hidden,
        "gold.jsonl",
        [json.dumps(rec(tags=["hidden_safety"], safety_flag=False))],
    )
    with pytest.raises(ValueError):
        load_gold(hidden)

    near_dup = tmp_path / "near_dup"
    near_dup.mkdir()
    write(
        near_dup,
        "gold.jsonl",
        [json.dumps(rec(tags=["near_duplicate"], dup_group=None))],
    )
    with pytest.raises(ValueError):
        load_gold(near_dup)
