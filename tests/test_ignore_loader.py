"""Unit tests for reposcrape.ignore_loader."""

from __future__ import annotations

from pathlib import Path

from reposcrape.ignore_loader import IgnoreMatcher


def test_merges_all_three_ignore_files(sample_repo: Path) -> None:
    matcher = IgnoreMatcher(sample_repo)
    assert matcher.should_ignore(sample_repo / "build")
    assert matcher.should_ignore(sample_repo / "build" / "out.o")
    assert matcher.should_ignore(sample_repo / "debug.log")
    assert matcher.should_ignore(sample_repo / "docs" / "draft.md")
    assert matcher.should_ignore(sample_repo / "scratch.tmp")
    assert not matcher.should_ignore(sample_repo / "main.py")
    assert not matcher.should_ignore(sample_repo / "docs" / "guide.md")


def test_negation_overrides_earlier_rule(sample_repo: Path) -> None:
    matcher = IgnoreMatcher(sample_repo)
    assert matcher.should_ignore(sample_repo / "debug.log")
    assert not matcher.should_ignore(sample_repo / "keep.log")


def test_cross_file_negation(tmp_path: Path) -> None:
    (tmp_path / ".gitignore").write_text("*.secret\n", encoding="utf-8")
    (tmp_path / ".repoignore").write_text("!public.secret\n", encoding="utf-8")
    (tmp_path / "a.secret").write_text("x", encoding="utf-8")
    (tmp_path / "public.secret").write_text("y", encoding="utf-8")

    matcher = IgnoreMatcher(tmp_path)
    assert matcher.should_ignore(tmp_path / "a.secret")
    assert not matcher.should_ignore(tmp_path / "public.secret")


def test_anchored_and_double_star_patterns(tmp_path: Path) -> None:
    (tmp_path / "sub" / "dir").mkdir(parents=True)
    (tmp_path / "dir").mkdir()
    (tmp_path / "a" / "b").mkdir(parents=True)

    (tmp_path / ".gitignore").write_text("/dir\n**/secret.txt\n", encoding="utf-8")
    (tmp_path / "dir" / "one.txt").write_text("1", encoding="utf-8")
    (tmp_path / "sub" / "dir" / "two.txt").write_text("2", encoding="utf-8")
    (tmp_path / "a" / "b" / "secret.txt").write_text("s", encoding="utf-8")

    matcher = IgnoreMatcher(tmp_path)
    assert matcher.should_ignore(tmp_path / "dir" / "one.txt")
    assert not matcher.should_ignore(tmp_path / "sub" / "dir" / "two.txt")
    assert matcher.should_ignore(tmp_path / "a" / "b" / "secret.txt")


def test_windows_backslash_normalization(windows_style_repo: Path) -> None:
    matcher = IgnoreMatcher(windows_style_repo)
    assert matcher.should_ignore(windows_style_repo / "dist")
    assert matcher.should_ignore(windows_style_repo / "dist" / "bundle.js")
    assert matcher.should_ignore(windows_style_repo / "src" / "cache" / "temp.bin")
    assert not matcher.should_ignore(windows_style_repo / "src" / "index.py")


def test_outside_repo_path_never_ignored(sample_repo: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside.log"
    outside.write_text("log", encoding="utf-8")
    matcher = IgnoreMatcher(sample_repo)
    assert not matcher.should_ignore(outside)


def test_ignore_files_not_auto_excluded(sample_repo: Path) -> None:
    matcher = IgnoreMatcher(sample_repo)
    assert not matcher.should_ignore(sample_repo / ".gitignore")
    assert not matcher.should_ignore(sample_repo / ".dockerignore")
    assert not matcher.should_ignore(sample_repo / ".repoignore")
