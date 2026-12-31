"""Portable profile schema, explicit scope and GUI/CLI/API integration."""

import json
from pathlib import Path

import pytest

from reposcrape import __main__ as cli
from reposcrape.profiles import (
    MAX_PROFILE_BYTES,
    ContextProfile,
    load_profile,
    save_profile,
)
from reposcrape.scraper import scrape_repo


def test_profile_roundtrip_canonical_and_portable(tmp_path):
    profile = ContextProfile(
        include_files=["z.py", r"src\a.py", "/z.py"],
        include_dirs=["docs/"],
        max_tokens=1000,
        max_total_tokens=2000,
        oversized="split",
        output_format="json",
        manifest=True,
        tokenizer="model:gpt-4o",
    )
    path = save_profile(tmp_path / "focus.reposcrape-profile.json", profile)
    assert load_profile(path) == profile
    raw = json.loads(path.read_bytes())
    assert raw["include_files"] == ["/src/a.py", "/z.py"]
    assert raw["include_dirs"] == ["/docs"]
    assert raw["schema"] == "reposcrape-profile-v1"
    assert str(tmp_path) not in path.read_text()
    assert "repo_root" not in raw and "output_name" not in raw
    assert (
        load_profile(
            save_profile(tmp_path / "full.reposcrape-profile.json", ContextProfile())
        ).selected
        is False
    )


def test_profiles_are_excluded_and_safety_revalidated(tmp_path):
    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    (root / "src/a.py").write_text("alpha")
    (root / "src/b.py").write_text("bravo")
    (root / ".env").write_text("PRIVATE")
    (root / "unrelated.py").write_text("unrelated")
    path = save_profile(
        root / "focus.reposcrape-profile.json",
        ContextProfile(
            include_dirs=["src"], include_files=[".env"], output_format="json", manifest=True
        ),
    )
    (root / "src/new.py").write_text("new")
    (root / ".repoignore").write_text("src/b.py\n")
    out = tmp_path / "out.json"
    scrape_repo(root, out, **load_profile(path).export_kwargs())
    doc = json.loads(out.read_bytes())
    assert [f["path"] for f in doc["files"]] == ["/src/a.py", "/src/new.py"]
    records = {
        r["path"]: r for r in json.loads((tmp_path / "out_manifest.json").read_bytes())["entries"]
    }
    assert records["/.env"]["reason"] == "sensitive_path"
    assert records["/focus.reposcrape-profile.json"]["reason"] == "default_exclusion"
    # Even a full-root scan cannot export a profile file.
    full = Path(scrape_repo(root, tmp_path / "full.json", output_format="json")[0])
    assert "focus.reposcrape-profile.json" not in full.read_text()


def test_exact_file_snapshot_does_not_expand_and_missing_fails(tmp_path):
    (tmp_path / "a.py").write_text("a")
    path = save_profile(
        tmp_path / "snapshot.reposcrape-profile.json",
        ContextProfile(include_files=["a.py"], output_format="json"),
    )
    (tmp_path / "new.py").write_text("new")
    output = tmp_path / "context.json"
    scrape_repo(tmp_path, output, **load_profile(path).export_kwargs())
    before = output.read_bytes()
    assert [f["path"] for f in json.loads(before)["files"]] == ["/a.py"]
    (tmp_path / "a.py").unlink()
    with pytest.raises(ValueError, match="No selected files"):
        scrape_repo(tmp_path, output, **load_profile(path).export_kwargs())
    assert output.read_bytes() == before


@pytest.mark.parametrize(
    "mutation",
    [
        {"schema": "foreign"},
        {"extra": "not a setting"},
        {"include_files": []},
        {"include_files": "../private"},
        {"include_files": ["../private"]},
        {"include_dirs": ["C:/private"]},
        {"parts": True},
        {"manifest": "false"},
        {"max_tokens": -1},
        {"max_total_tokens": 0},
        {"tokenizer": "unknown"},
        {"oversized": "split"},
    ],
)
def test_invalid_profile_rejected_without_fallback(tmp_path, mutation):
    path = save_profile(tmp_path / "p.reposcrape-profile.json", ContextProfile())
    raw = json.loads(path.read_bytes())
    raw.update(mutation)
    path.write_text(json.dumps(raw))
    with pytest.raises(ValueError):
        load_profile(path)


def test_missing_fields_duplicate_fields_and_size_limit(tmp_path):
    path = save_profile(tmp_path / "p.reposcrape-profile.json", ContextProfile())
    raw = json.loads(path.read_bytes())
    raw.pop("include_files")
    path.write_text(json.dumps(raw))
    with pytest.raises(ValueError, match="schema or fields"):
        load_profile(path)
    path.write_text('{"schema":"a","schema":"b"}')
    with pytest.raises(ValueError, match="Duplicate"):
        load_profile(path)
    path.write_bytes(b" " * (MAX_PROFILE_BYTES + 1))
    with pytest.raises(ValueError, match="1 MiB"):
        load_profile(path)


def test_save_requires_explicit_overwrite_and_refuses_foreign_file(tmp_path):
    path = save_profile(tmp_path / "p.reposcrape-profile.json", ContextProfile())
    original = path.read_bytes()
    updated = ContextProfile(include_files=["src/a.py"])
    with pytest.raises(ValueError, match="already exists"):
        save_profile(path, updated)
    assert path.read_bytes() == original
    save_profile(path, updated, overwrite=True)
    assert load_profile(path) == updated
    path.write_text("arbitrary file")
    with pytest.raises(ValueError):
        save_profile(path, updated, overwrite=True)
    assert path.read_text() == "arbitrary file"
    with pytest.raises(ValueError, match="filename"):
        save_profile(tmp_path / "source.json", updated)


def test_profile_link_refused(tmp_path):
    target = save_profile(tmp_path / "real.reposcrape-profile.json", ContextProfile())
    link = tmp_path / "link.reposcrape-profile.json"
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("Cannot create symlinks on this platform")
    with pytest.raises(ValueError, match="non-linked"):
        load_profile(link)
    with pytest.raises(ValueError):
        save_profile(link, ContextProfile(), overwrite=True)
    assert load_profile(target) == ContextProfile()


def test_cli_save_then_export_and_conflicting_options(tmp_path, capsys):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "keep.py").write_text("keep")
    (root / "drop.py").write_text("drop")
    profile = tmp_path / "p.reposcrape-profile.json"
    assert (
        cli.main(
            [
                "--save-profile",
                str(profile),
                "--include-file",
                "keep.py",
                "--format",
                "json",
                "--max-total-tokens",
                "500",
                "--manifest",
            ]
        )
        == 0
    )
    assert profile.exists()
    output = tmp_path / "context.json"
    args = ["--repo", str(root), "--out", str(output), "--profile", str(profile)]
    assert cli.main(args) == 0
    assert [f["path"] for f in json.loads(output.read_bytes())["files"]] == ["/keep.py"]
    assert "Total context:" in capsys.readouterr().err
    with pytest.raises(SystemExit) as exc:
        cli.main([*args, "--include-file", "drop.py"])
    assert exc.value.code == 2
    with pytest.raises(SystemExit):
        cli.main(["--save-profile", str(profile), "--repo", str(root)])
    with pytest.raises(SystemExit):
        cli.main([*args, "--overwrite-profile"])
