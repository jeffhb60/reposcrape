"""Unit tests for reposcrape.file_reader."""

from __future__ import annotations

from pathlib import Path

from reposcrape.file_reader import BINARY_PLACEHOLDER, collect_files
from reposcrape.ignore_loader import IgnoreMatcher


def test_collect_files_returns_repo_rooted_posix_paths(sample_repo: Path) -> None:
    matcher = IgnoreMatcher(sample_repo)
    files = dict(collect_files(sample_repo, matcher))

    assert "/main.py" in files
    assert "/src/app.py" in files
    assert "/keep.log" in files
    assert "/docs/guide.md" in files

    # Ignored entries must not appear
    assert "/build/out.o" not in files
    assert "/debug.log" not in files
    assert "/docs/draft.md" not in files
    assert "/scratch.tmp" not in files

    # Binary file gets placeholder
    assert files["/data.bin"] == BINARY_PLACEHOLDER


def test_collect_files_empty_repo(empty_repo: Path) -> None:
    matcher = IgnoreMatcher(empty_repo)
    assert collect_files(empty_repo, matcher) == []
