"""Token-budget, cancellation, manifest, and streaming contract tests."""

from __future__ import annotations

import json
from pathlib import Path
from threading import Event

import pytest

from reposcrape.export_plan import ScrapeCancelled, estimate_tokens
from reposcrape.scraper import scrape_repo


def test_budget_includes_headers_and_utf8_bytes(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    for i in range(5):
        (repo / f"file{i}.txt").write_text("é" * 200, encoding="utf-8")
    written = scrape_repo(repo, tmp_path / "dump", max_tokens=210)
    assert len(written) > 1
    outputs = [Path(path).read_bytes() for path in written]
    assert all(estimate_tokens(len(part)) <= 210 for part in outputs)
    for i in range(5):
        header = f"/file{i}.txt\n".encode()
        assert sum(part.count(header) for part in outputs) == 1
    assert b"REPOSITORY STRUCTURE" in outputs[0]
    assert all(b"REPOSITORY STRUCTURE" not in p for p in outputs[1:])


def test_oversize_budget_errors_without_export(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "large.txt").write_text("x" * 5000)
    with pytest.raises(ValueError, match="File exceeds"):
        scrape_repo(repo, tmp_path / "dump.txt", max_tokens=150)
    assert not list(tmp_path.glob("dump*.txt"))


def test_manifest_includes_status_and_avoids_self_inclusion(tmp_path: Path) -> None:
    (tmp_path / "useful.py").write_text("print(1)")
    (tmp_path / "binary.bin").write_bytes(b"\x00")
    (tmp_path / ".env").write_text("private")
    (tmp_path / "large.txt").write_text("X" * 100)
    out = tmp_path / "dump.txt"
    for _ in range(2):
        assert scrape_repo(tmp_path, out, max_file_bytes=50, manifest=True) == [str(out)]
    result = json.loads((tmp_path / "dump_manifest.json").read_text(encoding="utf-8"))
    entries = {item["path"]: item for item in result["entries"]}
    assert entries["/useful.py"]["status"] == "included"
    assert entries["/binary.bin"]["status"] == "binary"
    assert entries["/.env"]["reason"] == "sensitive_path"
    assert entries["/large.txt"]["reason"] == "too_large"
    assert entries["/dump_manifest.json"]["reason"] == "output"
    assert "/dump_manifest.json" not in out.read_text(encoding="utf-8")
    assert str(tmp_path) not in json.dumps(result)


def test_cancel_before_publication_preserves_existing_export(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "file.txt").write_text("original")
    out = tmp_path / "dump.txt"
    scrape_repo(repo, out)
    original = out.read_bytes()
    (repo / "file.txt").write_text("modified")
    event = Event()

    def progress(message: str) -> None:
        if message == "Writing output...":
            event.set()

    with pytest.raises(ScrapeCancelled):
        scrape_repo(repo, out, progress=progress, manifest=True, cancel_event=event)
    assert out.read_bytes() == original
    assert not (tmp_path / "dump_manifest.json").exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["dump.txt", "repo"]


def test_cancelled_during_staged_write_removes_temporary_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from reposcrape import scraper

    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "file.txt").write_text("text")
    event = Event()
    original = scraper._write_part

    def interrupted(*args, **kwargs):
        original(*args, **kwargs)
        event.set()

    monkeypatch.setattr(scraper, "_write_part", interrupted)
    with pytest.raises(ScrapeCancelled):
        scrape_repo(repo, tmp_path / "dump.txt", parts=2, cancel_event=event)
    assert list(tmp_path.iterdir()) == [repo]


def test_large_repository_is_spooled_one_file_at_a_time(tmp_path: Path) -> None:
    import tracemalloc

    repo = tmp_path / "repo"
    repo.mkdir()
    # ~16 MiB of content; the default read limit permits each file.
    for i in range(32):
        (repo / f"file{i:02}.txt").write_text("A" * (512 * 1024), encoding="utf-8")
    tracemalloc.start()
    try:
        result = scrape_repo(repo, tmp_path / "dump.txt", parts=3)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert sum(Path(p).stat().st_size for p in result) > 16 * 1024 * 1024
    assert peak < 8 * 1024 * 1024


def test_invalid_budget_and_part_limit(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="max_tokens"):
        scrape_repo(tmp_path, tmp_path / "out", parts=2, max_tokens=10)
    with pytest.raises(ValueError, match="parts"):
        scrape_repo(tmp_path, tmp_path / "out", parts=51)
