"""Task-driven local relevance planning, safety, and budget contracts."""

from __future__ import annotations

import json
from pathlib import Path
from threading import Event

import pytest

from reposcrape import recommendations
from reposcrape.__main__ import main
from reposcrape.export_plan import ScrapeCancelled
from reposcrape.profiles import load_profile
from reposcrape.recommendations import query_terms, recommend_context
from reposcrape.scraper import scrape_repo
from reposcrape.tokenization import estimate_tokens


def put(root: Path, name: str, content: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def test_rank_and_explain_task_without_source_leak(tmp_path):
    put(tmp_path, "src/auth/token_validator.py", "def validateToken(): pass")
    put(tmp_path, "tests/test_auth.py", "validateToken token auth")
    put(tmp_path, "docs/guide.md", "token " * 500 + "unique internal text")
    put(tmp_path, "music.py", "tokenizer unrelated")
    out = tmp_path / "context.txt"
    plan = recommend_context(tmp_path, out, "How do I validateToken in auth?", 2000)
    assert plan.terms == ("auth", "token", "validate")
    paths = [item.path for item in plan.candidates]
    assert paths[0] == "/src/auth/token_validator.py"
    assert paths[-1] == "/docs/guide.md"
    assert "/music.py" not in paths
    first = plan.candidates[0]
    assert first.filename_matches == ("token",)
    assert first.path_matches == ("auth",)
    assert first.content_matches == ("token", "validate")
    report = json.dumps(plan.report())
    assert "unique internal text" not in report
    assert str(tmp_path) not in report
    assert plan.report()["selected_paths"] == list(plan.selected_paths)
    assert not out.exists()


def test_packing_skips_large_match_and_never_fills_with_unrelated_files(tmp_path):
    put(tmp_path, "auth.py", "auth " * 2000)
    put(tmp_path, "small.py", "auth")
    put(tmp_path, "extra.py", "unrelated")
    plan = recommend_context(tmp_path, tmp_path / "out.txt", "auth", 160)
    assert [item.path for item in plan.candidates] == ["/auth.py", "/small.py"]
    assert plan.selected_paths == ("/small.py",)
    assert plan.estimated_tokens <= 160
    assert plan.candidates[0].selected is False
    assert plan.candidates[1].selected is True
    assert plan.skipped["no_match"] == 1


@pytest.mark.parametrize("output_format", ["text", "json"])
def test_recommended_single_part_bound_includes_unicode_tree_and_json_escaping(
    tmp_path, output_format
):
    root = tmp_path / "repo"
    for i in range(20):
        put(root, f"src/équipe/预测/模块{i}/codec.py", "codec\n" + 'a"\\\t雪' * (i + 1))
    out = tmp_path / ("out.json" if output_format == "json" else "out.txt")
    plan = recommend_context(root, out, "codec", 700, output_format=output_format)
    assert 0 < len(plan.selected_paths) < 20
    profile = plan.to_profile(manifest=True)
    assert profile.max_total_tokens == 700
    assert profile.parts == 1
    assert profile.include_files == tuple(sorted(plan.selected_paths))
    scrape_repo(root, out, **profile.export_kwargs())
    manifest = json.loads((tmp_path / "out_manifest.json").read_text(encoding="utf-8"))
    actual = estimate_tokens(len(out.read_bytes()))
    assert actual == manifest["total_tokens"] <= plan.estimated_tokens <= 700
    if output_format == "json":
        files = json.loads(out.read_text(encoding="utf-8"))["files"]
        assert {file["path"] for file in files} == set(plan.selected_paths)


def test_excludes_unsafe_binary_ignored_prior_outputs_and_metadata(tmp_path):
    root = tmp_path / "repo"
    put(root, "safe.py", "auth flow")
    put(root, ".env", "auth credential")
    put(root, "bad.py", 'password = "synthetic-password-123"\nauth')
    put(root, ".repoignore", "ignored/\n")
    put(root, "ignored/auth.py", "auth")
    put(root, "large.py", "auth " * 300)
    put(root, "binary.py", "auth").write_bytes(b"auth\x00")
    put(root, "old.reposcrape-profile.json", "auth")
    put(root, "old.reposcrape-snapshot.json", "auth")
    put(root, "other_output.txt", "REPOSITORY STRUCTURE\n" + "=" * 50 + "\nauth")
    put(root, "new_output_part2.txt", "auth")
    plan = recommend_context(root, root / "new_output.txt", "auth", 2000, max_file_bytes=500)
    assert plan.selected_paths == ("/safe.py",)
    assert plan.skipped["sensitive_content"] == 1
    assert plan.skipped["sensitive_path"] == 1
    assert plan.skipped["binary"] == 1
    assert plan.skipped["too_large"] == 1
    assert plan.skipped["prior_export"] == 1
    assert plan.skipped["output"] == 1
    assert plan.skipped["ignore_rule"] == 1
    assert plan.skipped["default_exclusion"] == 2
    assert not any("synthetic-password" in item.reason for item in plan.candidates)


def test_symlink_never_screened(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    outside = put(tmp_path, "private.py", "auth")
    try:
        (root / "auth.py").symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks unavailable")
    plan = recommend_context(root, tmp_path / "out.txt", "auth", 500)
    assert not plan.candidates
    assert plan.skipped["link"] == 1


def test_scope_and_deterministic_ties(tmp_path):
    put(tmp_path, "src/one.py", "auth")
    put(tmp_path, "src/two.py", "auth")
    put(tmp_path, "test/auth.py", "auth")
    out = tmp_path / "out.txt"
    a = recommend_context(tmp_path, out, "auth", 1000, include_dirs=["src"])
    b = recommend_context(tmp_path, out, "AUTH auth", 1000, include_dirs=["src"])
    assert a.report() == b.report()
    assert a.selected_paths == ("/src/one.py", "/src/two.py")
    assert a.skipped["not_selected"] == 1


@pytest.mark.parametrize("query", ["", "the and", "x" * 2049, " ".join(map(str, range(65)))])
def test_invalid_queries(query):
    with pytest.raises(ValueError, match="Task"):
        query_terms(query)


@pytest.mark.parametrize("budget", [0, -1, True, 1.5])
def test_invalid_budget(tmp_path, budget):
    with pytest.raises(ValueError, match="positive integer"):
        recommend_context(tmp_path, tmp_path / "out.txt", "auth", budget)


def test_no_match_no_profile_and_tiny_budget(tmp_path):
    put(tmp_path, "auth.py", "auth")
    out = tmp_path / "out.txt"
    for query, budget in [("unmatched", 100), ("auth", 1)]:
        plan = recommend_context(tmp_path, out, query, budget)
        assert not plan.selected_paths
        assert plan.estimated_tokens == 0
        with pytest.raises(ValueError, match="No recommendations"):
            plan.to_profile()
    assert not out.exists()


def test_cancel_between_file_reads(tmp_path, monkeypatch):
    put(tmp_path, "a.py", "auth")
    put(tmp_path, "b.py", "auth")
    original = recommendations.read_entry
    event = Event()

    def cancelled(*args):
        result = original(*args)
        event.set()
        return result

    monkeypatch.setattr(recommendations, "read_entry", cancelled)
    with pytest.raises(ScrapeCancelled):
        recommend_context(tmp_path, tmp_path / "out.txt", "auth", cancel_event=event)


def test_cli_report_and_reusable_profile(tmp_path, capsys):
    root = tmp_path / "repo"
    put(root, "auth.py", "auth")
    put(root, "other.py", "other")
    output = tmp_path / "context.json"
    profile = tmp_path / "task.reposcrape-profile.json"
    args = ["--repo", str(root), "--out", str(output), "--format", "json"]
    assert (
        main(
            [
                *args,
                "--recommend",
                "auth",
                "--recommend-budget",
                "500",
                "--save-profile",
                str(profile),
                "--manifest",
            ]
        )
        == 0
    )
    report = json.loads(capsys.readouterr().out)
    assert report["schema"] == "reposcrape-recommendations-v1"
    assert report["selected_paths"] == ["/auth.py"]
    assert not output.exists()
    saved = load_profile(profile)
    assert saved.max_total_tokens == 500 and saved.manifest
    assert saved.include_files == ("/auth.py",)
    assert main(["--repo", str(root), "--out", str(output), "--profile", str(profile)]) == 0
    assert {f["path"] for f in json.loads(output.read_text())["files"]} == {"/auth.py"}


def test_cli_no_match_no_profile_and_rejects_incompatible_options(tmp_path, capsys):
    put(tmp_path, "file.py", "other")
    out = tmp_path / "out.txt"
    profile = tmp_path / "task.reposcrape-profile.json"
    args = ["--repo", str(tmp_path), "--out", str(out)]
    assert (
        main(
            [
                *args,
                "--recommend",
                "auth",
                "--recommend-budget",
                "500",
                "--save-profile",
                str(profile),
            ]
        )
        == 1
    )
    assert not profile.exists() and not out.exists()
    assert json.loads(capsys.readouterr().out)["selected_paths"] == []
    for extra in (
        ["--snapshot", "baseline"],
        ["--max-tokens", "100"],
        ["--tokenizer", "estimate"],
        ["--profile", str(profile)],
    ):
        with pytest.raises(SystemExit) as exc:
            main([*args, "--recommend", "auth", "--recommend-budget", "500", *extra])
        assert exc.value.code == 2
    with pytest.raises(SystemExit):
        main([*args, "--recommend-budget", "500"])


def test_saved_budget_revalidates_later_source_growth(tmp_path):
    source = put(tmp_path, "auth.py", "auth")
    output = tmp_path / "out.txt"
    plan = recommend_context(tmp_path, output, "auth", 200)
    profile = plan.to_profile()
    source.write_text("auth " * 1000)
    with pytest.raises(ValueError, match="max_total_tokens"):
        scrape_repo(tmp_path, output, **profile.export_kwargs())
    assert not output.exists()


def test_singular_task_ranks_matching_plural_module_before_related_tests_and_docs(tmp_path):
    put(tmp_path, "src/snapshots.py", "snapshot delta baseline")
    put(tmp_path, "tests/test_snapshots.py", "snapshot delta baseline " * 10)
    put(tmp_path, "guide.md", "snapshot delta baseline " * 20)
    plan = recommend_context(tmp_path, tmp_path / "out.txt", "snapshot delta baseline", 1000)
    assert plan.candidates[0].path == "/src/snapshots.py"
    assert plan.candidates[0].exact_stem
    assert "exact filename stem" in plan.candidates[0].reason
    assert plan.candidates[1].path == "/tests/test_snapshots.py"
    assert plan.candidates[1].filename_matches == ("snapshot",)
