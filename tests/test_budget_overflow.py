"""Explicit token-budget overflow policies and lossless JSON chunks."""

import json
from pathlib import Path

import pytest

from reposcrape.export_plan import estimate_tokens
from reposcrape.scraper import scrape_repo


@pytest.mark.parametrize("output_format", ["text", "json"])
def test_skip_reports_and_prunes_large_file(tmp_path, output_format):
    repo = tmp_path / "repo"
    (repo / "large_dir").mkdir(parents=True)
    (repo / "large_dir/huge.txt").write_text("x" * 5000)
    (repo / "small.txt").write_text("small")
    paths = scrape_repo(
        repo,
        tmp_path / "out",
        max_tokens=150,
        oversized="skip",
        output_format=output_format,
        manifest=True,
    )
    context = "".join(Path(path).read_text(encoding="utf-8") for path in paths)
    assert "large_dir" not in context
    assert "/small.txt" in context
    assert all(estimate_tokens(Path(p).stat().st_size) <= 150 for p in paths)
    records = json.loads((tmp_path / "out_manifest.json").read_text(encoding="utf-8"))["entries"]
    assert {"path": "/large_dir/huge.txt", "reason": "token_budget", "status": "skipped"} in records


def test_json_split_preserves_unicode_escaping_order_and_normalized_source(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    content = 'é😀"\\\n' * 300 + "last line without newline"
    (repo / "large.txt").write_bytes(content.replace("\n", "\r\n").encode())
    paths = scrape_repo(
        repo,
        tmp_path / "out",
        max_tokens=160,
        oversized="split",
        output_format="json",
        include_files=["large.txt"],
        manifest=True,
    )
    assert 1 < len(paths) <= 50
    docs = [json.loads(Path(path).read_bytes()) for path in paths]
    files = [file for doc in docs for file in doc["files"]]
    assert len(files) > 1
    assert [file["chunk"] for file in files] == list(range(1, len(files) + 1))
    assert all(file["path"] == "/large.txt" and file["chunks"] == len(files) for file in files)
    assert "".join(file["content"] for file in files) == content
    assert all(estimate_tokens(Path(p).stat().st_size) <= 160 for p in paths)
    records = json.loads((tmp_path / "out_manifest.json").read_bytes())["entries"]
    assert [record["chunk"] for record in records] == list(range(1, len(files) + 1))
    assert all(record["part"] in range(1, len(paths) + 1) for record in records)


def test_text_split_marks_chunks_and_respects_byte_budget(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    content = "😀" * 1000
    (repo / "large.txt").write_text(content, encoding="utf-8")
    paths = scrape_repo(repo, tmp_path / "out", max_tokens=160, oversized="split")
    combined = "".join(Path(path).read_text(encoding="utf-8") for path in paths)
    assert combined.count("😀") == 1000
    assert "[RepoScrape chunk 1/" in combined
    assert all(estimate_tokens(Path(p).stat().st_size) <= 160 for p in paths)


def test_split_never_bypasses_hard_file_size_or_secret_screening(tmp_path):
    (tmp_path / "huge.txt").write_text("a" * 5000)
    (tmp_path / "key.txt").write_text(
        "-----BEGIN PRIVATE KEY-----\n" + "a" * 1000 + "\n-----END PRIVATE KEY-----"
    )
    (tmp_path / "small.txt").write_text("small")
    paths = scrape_repo(
        tmp_path,
        tmp_path / "out.json",
        max_file_bytes=2000,
        max_tokens=150,
        oversized="split",
        output_format="json",
        manifest=True,
    )
    assert [file["path"] for file in json.loads(Path(paths[0]).read_bytes())["files"]] == [
        "/small.txt"
    ]
    reasons = {
        item["path"]: item.get("reason")
        for item in json.loads((tmp_path / "out_manifest.json").read_bytes())["entries"]
    }
    assert reasons["/huge.txt"] == "too_large"
    assert reasons["/key.txt"] == "sensitive_content"


@pytest.mark.parametrize("policy", ["skip", "split", "unknown"])
def test_policy_validation(tmp_path, policy):
    with pytest.raises(ValueError, match="oversized"):
        scrape_repo(tmp_path, tmp_path / "out", oversized=policy)


def test_split_fails_before_writing_if_over_50_parts(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "huge.txt").write_text("X" * 100_000)
    with pytest.raises(ValueError, match="more than 50"):
        scrape_repo(repo, tmp_path / "out", max_tokens=100, oversized="split")
    assert not list(tmp_path.glob("out*"))
