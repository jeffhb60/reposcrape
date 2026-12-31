"""Versioned JSON export contracts."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from reposcrape.export_plan import estimate_tokens
from reposcrape.scraper import scrape_repo


def test_json_parts_are_independently_parseable(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    contents = {"a.py": 'print("hello")', "b.txt": "é\n", "c.txt": 'backslash \\ and quote "'}
    for name, content in contents.items():
        (repo / name).write_text(content, encoding="utf-8")
    out = tmp_path / "context"
    paths = scrape_repo(repo, out, parts=2, output_format="json", manifest=True)
    docs = [json.loads(Path(path).read_text(encoding="utf-8")) for path in paths]
    assert [Path(path).name for path in paths] == ["context_part1.json", "context_part2.json"]
    assert [doc["part"] for doc in docs] == [1, 2]
    assert "structure" in docs[0] and "structure" not in docs[1]
    assert all(doc["schema"] == "reposcrape-context-v1" and doc["parts"] == 2 for doc in docs)
    assert {item["path"]: item["content"] for doc in docs for item in doc["files"]} == {
        "/" + name: content for name, content in contents.items()
    }
    assert (tmp_path / "context_manifest.json").exists()


def test_json_budget_and_repeat(tmp_path: Path) -> None:
    for i in range(6):
        (tmp_path / f"file{i}.txt").write_text('é"\\' * 100, encoding="utf-8")
    out = tmp_path / "dump.json"
    paths = scrape_repo(tmp_path, out, max_tokens=240, output_format="json", manifest=True)
    assert len(paths) > 1
    assert all(estimate_tokens(Path(p).stat().st_size) <= 240 for p in paths)
    expected = [Path(p).read_bytes() for p in paths]
    repeated = scrape_repo(tmp_path, out, max_tokens=240, output_format="json", manifest=True)
    assert expected == [Path(p).read_bytes() for p in repeated]
    assert sum(len(json.loads(p)["files"]) for p in expected) == 6


def test_json_rejects_non_export_collision(tmp_path: Path) -> None:
    target = tmp_path / "source.json"
    target.write_text("{}")
    with pytest.raises(ValueError, match="Refusing to overwrite"):
        scrape_repo(tmp_path, target, output_format="json")
    assert target.read_text(encoding="utf-8") == "{}"


def test_json_rejects_misleading_extension(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="requires a .json"):
        scrape_repo(tmp_path, tmp_path / "dump.txt", output_format="json")


def test_format_switch_does_not_collect_old_exports(tmp_path: Path) -> None:
    (tmp_path / "main.py").write_text("pass")
    (tmp_path / "context.json").write_text('{"ordinary_source":true}')
    paths = scrape_repo(tmp_path, tmp_path / "context.txt", parts=2)
    assert any("/context.json" in Path(path).read_text(encoding="utf-8") for path in paths)
    (tmp_path / "context.json").unlink()
    paths = scrape_repo(tmp_path, tmp_path / "context.json", output_format="json")
    doc = json.loads(Path(paths[0]).read_text(encoding="utf-8"))
    assert [item["path"] for item in doc["files"]] == ["/main.py"]
