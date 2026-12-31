"""High-priority regressions for safe local exports."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from reposcrape.ignore_loader import IgnoreMatcher
from reposcrape.scraper import scrape_repo


def test_sensitive_and_large_files_are_excluded(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / ".git").mkdir()
    (repo / ".git" / "config").write_text("git config")
    (repo / ".env").write_text("private environment")
    (repo / ".env.local").write_text("private local environment")
    (repo / "id_ed25519").write_text("private key material")
    (repo / "config.py").write_text("api_" + 'key = "fake-secret-12345"')
    (repo / "token.txt").write_text("gh" + "p_" + "X" * 25)
    (repo / "big.txt").write_text("x" * 201)
    (repo / "small.py").write_text("print(1)")
    (repo / ".repoignore").write_text("!.env\n!.git/\n")
    out = tmp_path / "result.txt"
    logs = []
    scrape_repo(repo, out, progress=logs.append, max_file_bytes=200)
    text = out.read_text(encoding="utf-8")
    assert "/small.py" in text
    for name in (".env.local", "id_ed25519", "/config.py", "/token.txt", "big.txt", ".git/"):
        # Ignore rules themselves can name excluded items.
        assert name not in text.split("FILE CONTENTS")[0]
        if name.startswith("/"):
            assert name not in text
    assert "fake-secret-12345" not in text
    assert "sensitive_content" in " ".join(logs)
    assert "too_large" in " ".join(logs)


def test_external_links_and_cycles_are_not_followed(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "private.txt").write_text("outside content")
    (repo / "visible.py").write_text("x = 1")
    try:
        (repo / "escape").symlink_to(outside, target_is_directory=True)
        (repo / "cycle").symlink_to(repo, target_is_directory=True)
        (repo / "file_link").symlink_to(outside / "private.txt")
    except OSError:
        pytest.skip("Symlink creation unavailable")
    out = tmp_path / "result.txt"
    scrape_repo(repo, out)
    text = out.read_text(encoding="utf-8")
    assert "visible.py" in text
    assert all(x not in text for x in ("outside content", "escape", "cycle", "file_link"))


def test_linked_ignore_file_fails_closed(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    outside = tmp_path / "rules"
    outside.write_text("*.txt")
    (repo / "file.txt").write_text("hello")
    try:
        (repo / ".gitignore").symlink_to(outside)
    except OSError:
        pytest.skip("Symlink creation unavailable")
    with pytest.raises(ValueError, match="Unsafe ignore file"):
        scrape_repo(repo, tmp_path / "dump.txt")
    assert not (tmp_path / "dump.txt").exists()


def test_repeated_output_excludes_base_and_old_parts(tmp_path: Path) -> None:
    (tmp_path / "source.py").write_text("x = 1")
    out = tmp_path / "export.txt"
    scrape_repo(tmp_path, out, parts=3)
    scrape_repo(tmp_path, out)
    first = out.read_bytes()
    scrape_repo(tmp_path, out)
    assert out.read_bytes() == first
    assert b"export_part" not in first
    assert b"/export.txt" not in first


def test_refuses_source_overwrite(tmp_path: Path) -> None:
    source = tmp_path / "source.py"
    source.write_text("original")
    with pytest.raises(ValueError, match="Refusing to overwrite"):
        scrape_repo(tmp_path, source)
    assert source.read_text(encoding="utf-8") == "original"
    (tmp_path / "export_part2.txt").write_text("original part")
    with pytest.raises(ValueError, match="Refusing to overwrite"):
        scrape_repo(tmp_path, tmp_path / "export.txt", parts=2)
    assert not (tmp_path / "export_part1.txt").exists()


def test_nested_ignore_escaping_classes_and_pruning(tmp_path: Path) -> None:
    (tmp_path / "sub").mkdir()
    (tmp_path / "pruned").mkdir()
    (tmp_path / ".gitignore").write_text(r"\#local" + "\n*.py[cod]\npruned/\n!pruned/keep.txt")
    (tmp_path / "sub" / ".gitignore").write_text("*.txt\n!keep.txt\n")
    for name in ("#local", "foo.pyc", "sub/hide.txt", "sub/keep.txt", "pruned/keep.txt"):
        (tmp_path / name).write_text("content")
    matcher = IgnoreMatcher(tmp_path)
    assert matcher.should_ignore("#local")
    assert matcher.should_ignore("foo.pyc")
    assert matcher.should_ignore("sub/hide.txt")
    assert not matcher.should_ignore("sub/keep.txt")
    assert matcher.should_ignore("pruned/keep.txt")
    (tmp_path / ".repoignore").write_text("!pruned/\n!pruned/keep.txt\n")
    assert not IgnoreMatcher(tmp_path).should_ignore("pruned/keep.txt")


def test_cli_without_tkinter(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "file.py").write_text("pass")
    output = tmp_path / "output.txt"
    result = subprocess.run(
        [sys.executable, "-m", "reposcrape", "--repo", str(repo), "--out", str(output)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "/file.py" in output.read_text(encoding="utf-8")
    assert str(output) in result.stdout
    assert "Collected 1 file(s)" in result.stderr


def test_inline_json_credentials_and_oversized_ignore_file(tmp_path: Path) -> None:
    (tmp_path / "config.json").write_text('{"pass' + 'word":"fake-123456"}')
    target = tmp_path / "dump.txt"
    scrape_repo(tmp_path, target)
    assert "fake-123456" not in target.read_text(encoding="utf-8")
    (tmp_path / ".gitignore").write_text("#" * (1024 * 1024 + 1))
    with pytest.raises(ValueError, match="Ignore file exceeds"):
        scrape_repo(tmp_path, target)
