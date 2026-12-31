"""Shared pytest fixtures for RepoScrape."""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture
def sample_repo(tmp_path: Path) -> Path:
    """Create a small multi-directory repository with ignore files and a binary file."""
    repo = tmp_path / "sample_repo"
    (repo / "src").mkdir(parents=True)
    (repo / "build").mkdir(parents=True)
    (repo / "docs").mkdir(parents=True)

    (repo / ".gitignore").write_text(
        "# Build artifacts\nbuild/\n*.log\n!keep.log\n",
        encoding="utf-8",
    )
    (repo / ".dockerignore").write_text("docs/draft.md\n", encoding="utf-8")
    (repo / ".repoignore").write_text("*.tmp\n", encoding="utf-8")

    (repo / "main.py").write_text("print('hello')\n", encoding="utf-8")
    (repo / "src" / "app.py").write_text("def run():\n    return 42\n", encoding="utf-8")
    (repo / "src" / "utils.py").write_text("VALUE = 1\n", encoding="utf-8")
    (repo / "build" / "out.o").write_text("artifact\n", encoding="utf-8")
    (repo / "debug.log").write_text("ignored log\n", encoding="utf-8")
    (repo / "keep.log").write_text("kept log\n", encoding="utf-8")
    (repo / "docs" / "draft.md").write_text("draft\n", encoding="utf-8")
    (repo / "docs" / "guide.md").write_text("# Guide\n", encoding="utf-8")
    (repo / "scratch.tmp").write_text("temp\n", encoding="utf-8")
    (repo / "data.bin").write_bytes(b"\x80\x81\x00\xff\xfe")

    return repo


@pytest.fixture
def empty_repo(tmp_path: Path) -> Path:
    """Create an empty repository directory."""
    repo = tmp_path / "empty_repo"
    repo.mkdir()
    return repo


@pytest.fixture
def windows_style_repo(tmp_path: Path) -> Path:
    """Create a repo whose ignore files use Windows-style backslash paths."""
    repo = tmp_path / "win_repo"
    (repo / "dist").mkdir(parents=True)
    (repo / "src" / "cache").mkdir(parents=True)

    (repo / ".gitignore").write_text(
        "dist\\\nsrc\\cache\\*.bin\n",
        encoding="utf-8",
    )
    (repo / "dist" / "bundle.js").write_text("console.log(1);\n", encoding="utf-8")
    (repo / "src" / "cache" / "temp.bin").write_text("cached\n", encoding="utf-8")
    (repo / "src" / "index.py").write_text("x = 1\n", encoding="utf-8")

    return repo
