"""Unit tests for reposcrape.structure_builder."""

from __future__ import annotations

from pathlib import Path

from reposcrape.ignore_loader import IgnoreMatcher
from reposcrape.structure_builder import build_structure


def test_build_structure_renders_tree_and_skips_ignored(sample_repo: Path) -> None:
    matcher = IgnoreMatcher(sample_repo)
    tree = build_structure(sample_repo, matcher)

    lines = tree.splitlines()
    assert lines[0] == "sample_repo/"
    assert any("src/" in line for line in lines)
    assert any("app.py" in line for line in lines)
    assert any("main.py" in line for line in lines)
    assert "build/" not in tree
    assert "debug.log" not in tree
    assert "draft.md" not in tree
    assert "scratch.tmp" not in tree
    assert "keep.log" in tree


def test_build_structure_empty_repo(empty_repo: Path) -> None:
    matcher = IgnoreMatcher(empty_repo)
    tree = build_structure(empty_repo, matcher)
    assert tree == "empty_repo/"
