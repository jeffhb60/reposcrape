"""End-to-end selection contracts shared by GUI, CLI and API."""

import json
from pathlib import Path
from threading import Event

import pytest

from reposcrape import __main__ as cli
from reposcrape import export_plan
from reposcrape.export_plan import ScrapeCancelled
from reposcrape.scraper import scrape_repo
from reposcrape.selection import SelectionManager, build_index


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    for path, content in {
        "src/a.py": "alpha",
        "src/nested/b.py": "bravo",
        "src_extra/c.py": "charlie",
        "README.md": "readme",
        "unselected/hidden.py": "never export me",
        "empty/.gitignore": "*",
    }.items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    return root


def load_json(paths):
    return [json.loads(Path(path).read_text(encoding="utf-8")) for path in paths]


def test_allowlist_filters_before_reading_and_prunes_tree(repo, tmp_path, monkeypatch):
    original = export_plan.read_entry
    read_paths = []

    def record(root, path, limit):
        read_paths.append(path.relative_to(root).as_posix())
        return original(root, path, limit)

    monkeypatch.setattr(export_plan, "read_entry", record)
    out = tmp_path / "context.json"
    docs = load_json(
        scrape_repo(
            repo,
            out,
            include_files=["/src/a.py", "README.md", "src/a.py"],
            output_format="json",
            manifest=True,
        )
    )
    assert read_paths == ["src/a.py", "README.md"]
    assert [file["path"] for file in docs[0]["files"]] == ["/src/a.py", "/README.md"]
    assert all(name not in docs[0]["structure"] for name in ("nested", "unselected", "src_extra"))
    assert "never export me" not in out.read_text(encoding="utf-8")
    manifest = load_json([tmp_path / "context_manifest.json"])[0]
    records = {item["path"]: item for item in manifest["entries"]}
    assert records["/src/nested/b.py"]["reason"] == "not_selected"


def test_directory_selection_is_recursive_deduplicated_and_component_scoped(repo, tmp_path):
    docs = load_json(
        scrape_repo(
            repo,
            tmp_path / "out",
            include_dirs=["src/", "/src/nested"],
            include_files=[r"src\a.py", "/README.md"],
            output_format="json",
            parts=2,
        )
    )
    assert {item["path"] for doc in docs for item in doc["files"]} == {
        "/src/a.py",
        "/src/nested/b.py",
        "/README.md",
    }
    assert sum(len(doc["files"]) for doc in docs) == 3


def test_snapshot_never_expands_when_new_file_appears(repo, tmp_path):
    manager = SelectionManager(build_index(repo), select_all=False)
    manager.set_directory("/src", True)
    snapshot = manager.selected_paths
    (repo / "src/new.py").write_text("new")
    (repo / "src/nested/b.py").unlink()
    out = tmp_path / "out"
    docs = load_json(
        scrape_repo(
            repo,
            out,
            include_files=snapshot,
            output_format="json",
            manifest=True,
        )
    )
    assert [item["path"] for item in docs[0]["files"]] == ["/src/a.py"]
    records = {i["path"]: i for i in load_json([tmp_path / "out_manifest.json"])[0]["entries"]}
    assert records["/src/nested/b.py"]["reason"] == "not_found_or_excluded"
    assert records["/src/new.py"]["reason"] == "not_selected"


@pytest.mark.parametrize(
    "selectors",
    [
        {"include_files": []},
        {"include_dirs": []},
        {"include_files": ["/unavailable"]},
        {"include_dirs": ["absent"]},
        {"include_files": ["src"]},
        {"include_dirs": ["README.md"]},
    ],
)
def test_no_eligible_selection_fails_closed(repo, tmp_path, selectors):
    out = tmp_path / "out.txt"
    scrape_repo(repo, out)
    previous = out.read_bytes()
    with pytest.raises(ValueError, match="selected"):
        scrape_repo(repo, out, **selectors, manifest=True)
    assert out.read_bytes() == previous
    assert not (tmp_path / "out_manifest.json").exists()


@pytest.mark.parametrize(
    "path",
    [
        "../outside",
        "/src/../README.md",
        "C:/x",
        r"\\server\x",
        "//server/x",
        "src//a.py",
        "",
        "src/./a.py",
    ],
)
def test_invalid_selectors_cannot_publish(repo, tmp_path, path):
    out = tmp_path / "out.txt"
    with pytest.raises(ValueError, match="Selection paths|Invalid selection"):
        scrape_repo(repo, out, include_files=[path])
    assert not out.exists()


def test_selection_never_overrides_current_safety_rules(repo, tmp_path):
    (repo / ".env").write_text("SECRET=secret")
    (repo / "src/secret.py").write_text(
        "-----BEGIN PRIVATE KEY-----\nsecret\n-----END PRIVATE KEY-----"
    )
    (repo / "src/large.py").write_text("X" * 5000)
    (repo / ".repoignore").write_text("src/nested/\n")
    out = repo / "dump.json"
    scrape_repo(repo, out, output_format="json")
    snapshot = [
        "/README.md",
        "/.env",
        "/src/secret.py",
        "/src/large.py",
        "/src/nested/b.py",
        "/dump.json",
    ]
    docs = load_json(
        scrape_repo(
            repo,
            out,
            include_files=snapshot,
            max_file_bytes=1000,
            output_format="json",
            manifest=True,
            max_tokens=200,
            oversized="split",
        )
    )
    assert [item["path"] for item in docs[0]["files"]] == ["/README.md"]
    reasons = {
        item["path"]: item.get("reason")
        for item in load_json([repo / "dump_manifest.json"])[0]["entries"]
    }
    assert reasons["/.env"] == "sensitive_path"
    assert reasons["/src/secret.py"] == "sensitive_content"
    assert reasons["/src/large.py"] == "too_large"
    assert reasons["/src/nested/b.py"] == "not_found_or_excluded"
    assert reasons["/dump.json"] == "output"


def test_stale_selection_replaced_with_symlink_is_not_exported(repo, tmp_path):
    outside = tmp_path / "private.txt"
    outside.write_text("outside secret")
    path = repo / "src/a.py"
    path.unlink()
    try:
        path.symlink_to(outside)
    except OSError:
        pytest.skip("Cannot create symlinks on this platform")
    docs = load_json(
        scrape_repo(
            repo,
            tmp_path / "out",
            include_files=["src/a.py", "README.md"],
            output_format="json",
        )
    )
    assert [item["path"] for item in docs[0]["files"]] == ["/README.md"]


def test_selection_cli(repo, tmp_path, capsys):
    out = tmp_path / "out.json"
    assert (
        cli.main(
            [
                "--repo",
                str(repo),
                "--out",
                str(out),
                "--format",
                "json",
                "--include-file",
                "README.md",
                "--include-dir",
                "src",
                "--max-tokens",
                "250",
                "--oversized",
                "skip",
                "--manifest",
            ]
        )
        == 0
    )
    assert len(load_json([out])[0]["files"]) == 3
    assert str(out) in capsys.readouterr().out
    assert cli.main(["--repo", str(repo), "--out", str(out), "--include-file", "missing"]) == 1


def test_cancelled_selected_export_preserves_output(repo, tmp_path):
    out = tmp_path / "out.txt"
    scrape_repo(repo, out)
    before = out.read_bytes()
    event = Event()

    def log(message):
        if message == "Writing output...":
            event.set()

    with pytest.raises(ScrapeCancelled):
        scrape_repo(repo, out, include_files=["README.md"], progress=log, cancel_event=event)
    assert out.read_bytes() == before


def test_root_directory_scope_is_explicit(repo, tmp_path):
    docs = load_json(
        scrape_repo(
            repo,
            tmp_path / "out",
            include_dirs=["."],
            output_format="json",
        )
    )
    assert {item["path"] for item in docs[0]["files"]} == {
        "/src/a.py",
        "/src/nested/b.py",
        "/src_extra/c.py",
        "/README.md",
        "/unselected/hidden.py",
    }
