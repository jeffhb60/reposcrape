"""Incremental exports compare the context actually represented by a baseline."""

import hashlib
import json
import os
from pathlib import Path
from threading import Event

import pytest

from reposcrape import export_plan
from reposcrape.__main__ import main
from reposcrape.export_plan import ScrapeCancelled
from reposcrape.scraper import scrape_repo
from reposcrape.snapshots import SUFFIX
from reposcrape.tokenization import resolve_counter


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def baseline(tmp_path, **kwargs):
    root = tmp_path / "repo"
    root.mkdir()
    for name in ("old.py", "same.py", "edit.py"):
        (root / name).write_bytes(f"original {name}\n".encode())
    snap = root / ("first" + SUFFIX)
    scrape_repo(root, root / "first.json", output_format="json", snapshot=snap, **kwargs)
    return root, snap


def test_delta_and_successor_chain(tmp_path):
    root, first = baseline(tmp_path)
    original = first.read_bytes()
    (root / "old.py").unlink()
    (root / "edit.py").write_text("CHANGED", encoding="utf-8")
    (root / "new.py").write_text("new content", encoding="utf-8")
    second = root / ("second" + SUFFIX)
    out = root / "delta.json"
    scrape_repo(root, out, since=first, snapshot=second, output_format="json", manifest=True)
    context = read(out)
    assert {file["path"] for file in context["files"]} == {"/edit.py", "/new.py"}
    delta = context["delta"]
    assert (delta["added"], delta["modified"], delta["unchanged"]) == (1, 1, 1)
    assert delta["removed"] == [{"path": "/old.py", "reason": "not_discovered"}]
    assert delta["unavailable"] == []
    assert delta["baseline_id"] == read(first)["snapshot_id"]
    assert delta["snapshot_id"] == read(second)["snapshot_id"]
    assert "same.py" not in context["structure"]
    assert first.read_bytes() == original
    assert "original same.py" not in second.read_text()
    assert str(root) not in second.read_text()
    assert set(read(second)["files"]) == {"/same.py", "/new.py", "/edit.py"}
    manifest = read(root / "delta_manifest.json")
    assert manifest["delta"] == delta
    assert {r["change"] for r in manifest["entries"] if "change" in r} == {"added", "modified"}
    third_out = root / "third.json"
    scrape_repo(root, third_out, output_format="json", since=second)
    assert read(third_out)["files"] == []
    assert read(third_out)["delta"]["unchanged"] == 3


def test_hash_not_mtime_and_normalized_newlines(tmp_path, monkeypatch):
    root, first = baseline(tmp_path)
    file = root / "edit.py"
    st = file.stat()
    file.write_bytes(b"modified edit.py\n")
    assert file.stat().st_size == st.st_size
    os.utime(file, ns=(st.st_atime_ns, st.st_mtime_ns))
    (root / "same.py").write_bytes(b"original same.py\r\n")
    original_block = export_plan._block
    formatted = []

    def block(path, *args, **kwargs):
        formatted.append(path)
        return original_block(path, *args, **kwargs)

    monkeypatch.setattr(export_plan, "_block", block)
    out = tmp_path / "delta.json"
    scrape_repo(root, out, output_format="json", since=first)
    assert formatted == ["/edit.py"]
    assert read(out)["delta"]["unchanged"] == 2
    assert (
        read(first)["files"]["/same.py"]["sha256"]
        == hashlib.sha256(b"original same.py\n").hexdigest()
    )


def test_selection_removal_and_scope_validation(tmp_path):
    root, first = baseline(tmp_path, include_files=["old.py"])
    (root / "old.py").unlink()
    out = tmp_path / "delta.json"
    scrape_repo(root, out, output_format="json", since=first, include_files=["old.py"])
    assert read(out)["files"] == []
    assert read(out)["delta"]["removed"][0]["path"] == "/old.py"
    with pytest.raises(ValueError, match="scope"):
        scrape_repo(root, out, since=first, output_format="json")
    other = tmp_path / "other"
    other.mkdir()
    with pytest.raises(ValueError, match="different repository"):
        scrape_repo(other, out, since=first, include_files=["old.py"])


def test_excluded_and_budget_skipped_files_are_not_represented(tmp_path):
    root, first = baseline(tmp_path)
    (root / "old.py").write_text("x" * 2000)
    (root / ".repoignore").write_text("same.py\n")
    (root / "edit.py").write_text("x" * 4000)
    second = tmp_path / ("next" + SUFFIX)
    out = tmp_path / "delta.json"
    scrape_repo(
        root,
        out,
        since=first,
        snapshot=second,
        output_format="json",
        max_file_bytes=3000,
        max_tokens=400,
        oversized="skip",
    )
    result = read(out)
    assert result["delta"]["removed"] == []
    assert {r["path"]: r["reason"] for r in result["delta"]["unavailable"]} == {
        "/old.py": "token_budget",
        "/edit.py": "too_large",
        "/same.py": "ignore_rule",
    }
    assert set(read(second)["files"]) == {"/.repoignore"}
    assert result["delta"]["unchanged"] == 0
    (root / "old.py").write_text("now small")
    scrape_repo(root, tmp_path / "return.json", since=second, output_format="json")
    assert read(tmp_path / "return.json")["delta"]["added"] >= 1


def test_ignored_ancestor_and_secret_content(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "nested").mkdir()
    file = root / "nested" / "source.py"
    file.write_text("valid")
    secret = root / "config.py"
    secret.write_text("setting = 1")
    first = tmp_path / ("first" + SUFFIX)
    selectors = ["nested/source.py", "config.py"]
    scrape_repo(root, tmp_path / "first.txt", snapshot=first, include_files=selectors)
    (root / ".repoignore").write_text("nested/\n")
    secret.write_text('password = "synthetic-password-123"')
    out = tmp_path / "delta.json"
    scrape_repo(root, out, since=first, output_format="json", include_files=selectors)
    assert {r["path"]: r["reason"] for r in read(out)["delta"]["unavailable"]} == {
        "/nested/source.py": "ignore_rule",
        "/config.py": "sensitive_content",
    }
    assert "synthetic-password-123" not in out.read_text()


@pytest.mark.parametrize("output_format", ["text", "json"])
@pytest.mark.parametrize("tokenizer", ["estimate", "encoding:o200k_base"])
def test_budget_counts_delta_metadata(tmp_path, output_format, tokenizer):
    if tokenizer != "estimate":
        pytest.importorskip("tiktoken")
    root, first = baseline(tmp_path)
    (root / "old.py").unlink()
    (root / "edit.py").write_text("change " * 900)
    path = tmp_path / ("context.txt" if output_format == "text" else "context.json")
    targets = scrape_repo(
        root,
        path,
        since=first,
        output_format=output_format,
        tokenizer=tokenizer,
        max_tokens=400,
        oversized="split",
        manifest=True,
    )
    counter = resolve_counter(tokenizer)
    manifest = read(tmp_path / "context_manifest.json")
    assert len(targets) > 1
    for target, count in zip(targets, manifest["part_counts"], strict=True):
        payload = Path(target).read_bytes()
        assert count["bytes"] == len(payload)
        assert count["tokens"] == counter.count(payload.decode()) <= 400
    assert manifest["delta"]["modified"] == 1
    assert "/old.py" in Path(targets[0]).read_text()


def test_budget_failure_cancel_and_existing_snapshot(tmp_path):
    root, first = baseline(tmp_path)
    (root / "edit.py").write_text("updated")
    out = root / "first.json"
    original = out.read_bytes()
    new = tmp_path / ("next" + SUFFIX)
    with pytest.raises(ValueError, match="already exists"):
        scrape_repo(root, out, since=first, snapshot=first, output_format="json")
    with pytest.raises(ValueError, match="budget"):
        scrape_repo(root, out, since=first, snapshot=new, max_tokens=2, output_format="json")
    event = Event()

    def stop(message):
        if message == "Writing output...":
            event.set()

    with pytest.raises(ScrapeCancelled):
        scrape_repo(
            root,
            out,
            since=first,
            snapshot=new,
            output_format="json",
            cancel_event=event,
            progress=stop,
        )
    assert out.read_bytes() == original
    assert not new.exists()


def test_invalid_snapshot_and_reserved_output(tmp_path, monkeypatch):
    root, first = baseline(tmp_path)
    out = tmp_path / "delta.txt"
    broken = tmp_path / ("broken" + SUFFIX)
    data = read(first)
    data["files"]["/old.py"]["sha256"] = "0" * 64
    broken.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="integrity"):
        scrape_repo(root, out, since=broken)
    broken.write_text('{"schema":1,"schema":2}')
    with pytest.raises(ValueError, match="Invalid snapshot JSON"):
        scrape_repo(root, out, since=broken)
    monkeypatch.setattr("reposcrape.snapshots.MAX_SNAPSHOT_BYTES", 10)
    with pytest.raises(ValueError, match="metadata limit"):
        scrape_repo(root, out, since=first)
    with pytest.raises(ValueError, match="reserved"):
        scrape_repo(root, first)
    assert not out.exists()


def test_cli_with_profile_and_snapshot(tmp_path, capsys):
    root, first = baseline(tmp_path, include_dirs=["."])
    profile = tmp_path / "focused.reposcrape-profile.json"
    assert main(["--save-profile", str(profile), "--include-dir", "."]) == 0
    out = tmp_path / "delta.txt"
    assert (
        main(
            [
                "--repo",
                str(root),
                "--out",
                str(out),
                "--profile",
                str(profile),
                "--since",
                str(first),
            ]
        )
        == 0
    )
    assert "CONTEXT DELTA" in out.read_text()
    assert str(out) in capsys.readouterr().out
    with pytest.raises(SystemExit):
        main(["--save-profile", str(profile), "--snapshot", str(first)])


def test_link_snapshot_and_linked_source(tmp_path):
    root, first = baseline(tmp_path)
    link = tmp_path / ("link" + SUFFIX)
    source = root / "old.py"
    try:
        link.symlink_to(first)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks unavailable")
    with pytest.raises(ValueError, match="not a link"):
        scrape_repo(root, tmp_path / "delta.txt", since=link)
    source.unlink()
    source.symlink_to(root / "same.py")
    out = tmp_path / "delta.json"
    scrape_repo(root, out, since=first, output_format="json")
    assert read(out)["delta"]["unavailable"] == [{"path": "/old.py", "reason": "link"}]


def test_snapshot_publish_is_no_clobber(tmp_path, monkeypatch):
    root, first = baseline(tmp_path)
    out = tmp_path / "delta.txt"
    destination = tmp_path / ("racing" + SUFFIX)
    original_link = os.link

    def racing_link(source, target):
        destination.write_text("concurrent writer")
        original_link(source, target)

    monkeypatch.setattr(os, "link", racing_link)
    with pytest.raises(FileExistsError):
        scrape_repo(root, out, since=first, snapshot=destination)
    assert destination.read_text() == "concurrent writer"
    assert out.is_file()  # Individual publication, not a multi-file transaction.


def test_placeholders_track_exported_representation(tmp_path):
    root, first = baseline(tmp_path)
    (root / "old.py").write_bytes(b"\x00")
    new = tmp_path / ("next" + SUFFIX)
    out = tmp_path / "delta.json"
    scrape_repo(root, out, since=first, snapshot=new, output_format="json")
    assert read(out)["files"][0]["status"] == "binary"
    assert read(out)["delta"]["modified"] == 1
    assert read(new)["files"]["/old.py"]["status"] == "binary"
    (root / "old.py").write_bytes(b"\x00different binary bytes")
    scrape_repo(root, out, since=new, output_format="json")
    assert read(out)["files"] == []  # Still the same exported placeholder.
