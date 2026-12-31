"""Unit tests for reposcrape.scraper."""

from __future__ import annotations

from pathlib import Path

import pytest

from reposcrape.scraper import scrape_repo


def test_scrape_repo_end_to_end_and_progress(sample_repo: Path, tmp_path: Path) -> None:
    logs: list[str] = []
    out = tmp_path / "result.txt"

    written = scrape_repo(sample_repo, out, parts=2, progress=logs.append)
    assert len(written) == 2
    assert all(Path(p).is_file() for p in written)
    assert len(logs) >= 4


def test_scrape_repo_invalid_root_raises(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="not a valid directory"):
        scrape_repo(tmp_path / "does_not_exist", tmp_path / "out.txt")


def test_scrape_repo_invalid_parts_raises(sample_repo: Path, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="parts"):
        scrape_repo(sample_repo, tmp_path / "out.txt", parts=0)
