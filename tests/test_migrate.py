from pathlib import Path

import pytest

from reviewdesk.migrate import discover


def test_discover_sorted(tmp_path: Path) -> None:
    (tmp_path / "002_b.sql").write_text("SELECT 2;", encoding="utf-8")
    (tmp_path / "001_a.sql").write_text("SELECT 1;", encoding="utf-8")
    assert discover(tmp_path) == [("001_a", "SELECT 1;"), ("002_b", "SELECT 2;")]


def test_discover_rejects_bad_filename(tmp_path: Path) -> None:
    (tmp_path / "1_x.sql").write_text("SELECT 1;", encoding="utf-8")
    with pytest.raises(ValueError, match="bad migration filename"):
        discover(tmp_path)


def test_discover_rejects_duplicate_prefix(tmp_path: Path) -> None:
    (tmp_path / "001_a.sql").write_text("SELECT 1;", encoding="utf-8")
    (tmp_path / "001_b.sql").write_text("SELECT 2;", encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate migration number"):
        discover(tmp_path)


def test_real_migrations_dir_valid() -> None:
    result = discover()
    assert result
    assert result[0][0] == "001_extensions"
