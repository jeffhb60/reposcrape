"""Token counting covers complete serialized context, not independent file estimates."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from reposcrape import scraper, tokenization
from reposcrape.export_plan import estimate_tokens
from reposcrape.tokenization import TokenCounter, resolve_counter


class FakeEncoding:
    name = "test_encoding"

    def encode_ordinary(self, text):
        # Deterministic stand-in with a boundary-sensitive merge.
        return list(text.replace("ab", "X"))


@pytest.fixture
def model_counter(monkeypatch):
    encoding = FakeEncoding()
    backend = SimpleNamespace(
        encoding_for_model=lambda _: encoding,
        get_encoding=lambda _: encoding,
    )
    monkeypatch.setattr(tokenization, "import_module", lambda _: backend)
    return resolve_counter("model:test-model")


@pytest.mark.parametrize("output_format", ["text", "json"])
def test_estimator_manifest_counts_serialized_parts(tmp_path, output_format):
    repo = tmp_path / "repo"
    repo.mkdir()
    for i in range(4):
        (repo / f"{i}.py").write_text('é"\\' * 140, encoding="utf-8")
    paths = scraper.scrape_repo(
        repo,
        tmp_path / "context",
        parts=3,
        output_format=output_format,
        manifest=True,
    )
    manifest = json.loads((tmp_path / "context_manifest.json").read_bytes())
    expected = [estimate_tokens(Path(p).stat().st_size) for p in paths]
    assert [p["tokens"] for p in manifest["part_counts"]] == expected
    assert [p["bytes"] for p in manifest["part_counts"]] == [Path(p).stat().st_size for p in paths]
    assert manifest["total_tokens"] == sum(expected)
    assert not manifest["tokenization"]["exact_serialized_text"]


@pytest.mark.parametrize("output_format", ["text", "json"])
def test_model_parts_counted_exactly_and_budget_enforced(tmp_path, model_counter, output_format):
    repo = tmp_path / "repo"
    repo.mkdir()
    for i in range(5):
        (repo / f"{i}.txt").write_text("abé😀" * 60, encoding="utf-8")
    paths = scraper.scrape_repo(
        repo,
        tmp_path / "context",
        output_format=output_format,
        manifest=True,
        max_tokens=430,
        tokenizer="model:test-model",
    )
    expected = [model_counter.count(Path(p).read_bytes().decode()) for p in paths]
    assert len(paths) > 1 and all(n <= 430 for n in expected)
    manifest = json.loads((tmp_path / "context_manifest.json").read_bytes())
    assert [item["tokens"] for item in manifest["part_counts"]] == expected
    assert manifest["tokenization"]["encoding"] == "test_encoding"
    assert manifest["tokenization"]["exact_serialized_text"]
    assert manifest["total_tokens"] == sum(expected)


def test_model_split_json_preserves_all_content(tmp_path, model_counter):
    repo = tmp_path / "repo"
    repo.mkdir()
    source = '😀éab"\\\n<|endoftext|>' * 180
    (repo / "large.txt").write_text(source, encoding="utf-8")
    paths = scraper.scrape_repo(
        repo,
        tmp_path / "out.json",
        output_format="json",
        max_tokens=400,
        tokenizer="model:test-model",
        oversized="split",
        manifest=True,
    )
    chunks = [record for p in paths for record in json.loads(Path(p).read_bytes())["files"]]
    assert "".join(chunk["content"] for chunk in chunks) == source
    assert len(chunks) > 1
    assert [c["chunk"] for c in chunks] == list(range(1, len(chunks) + 1))
    assert all(model_counter.count(Path(p).read_bytes().decode()) <= 400 for p in paths)


def test_model_skip_and_secret_protection(tmp_path, model_counter):
    (tmp_path / "large.txt").write_text("x" * 1000)
    (tmp_path / "small.txt").write_text("small")
    (tmp_path / "key.txt").write_text("-----BEGIN PRIVATE KEY-----\nsecret")
    out = tmp_path / "out.json"
    scraper.scrape_repo(
        tmp_path,
        out,
        output_format="json",
        max_tokens=350,
        oversized="skip",
        tokenizer="model:test-model",
        manifest=True,
    )
    assert [f["path"] for f in json.loads(out.read_bytes())["files"]] == ["/small.txt"]
    records = {
        r["path"]: r for r in json.loads((tmp_path / "out_manifest.json").read_bytes())["entries"]
    }
    assert records["/large.txt"]["reason"] == "token_budget"
    assert records["/key.txt"]["reason"] == "sensitive_content"


@pytest.mark.parametrize("tokenizer_spec", ["estimate", "model:test-model"])
def test_total_guard_preserves_previous_exports(tmp_path, model_counter, tokenizer_spec):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.py").write_text("ab" * 500)
    (repo / "b.py").write_text("ab" * 500)
    out = tmp_path / "out.txt"
    paths = scraper.scrape_repo(repo, out, parts=2, tokenizer=tokenizer_spec, manifest=True)
    previous = {Path(p): Path(p).read_bytes() for p in paths}
    manifest = tmp_path / "out_manifest.json"
    previous[manifest] = manifest.read_bytes()
    total = json.loads(manifest.read_bytes())["total_tokens"]
    with pytest.raises(ValueError, match="Total context exceeds max_total_tokens"):
        scraper.scrape_repo(
            repo,
            out,
            parts=2,
            tokenizer=tokenizer_spec,
            manifest=True,
            max_total_tokens=total - 1,
        )
    assert all(path.read_bytes() == content for path, content in previous.items())
    scraper.scrape_repo(repo, out, parts=2, tokenizer=tokenizer_spec, max_total_tokens=total)


def test_default_never_imports_optional_backend(monkeypatch):
    def fail(_):
        raise AssertionError("Optional backend imported in default mode")

    monkeypatch.setattr(tokenization, "import_module", fail)
    assert resolve_counter().count("é") == 1


def test_missing_or_unrecognized_backend_fails_explicitly(tmp_path, monkeypatch):
    def missing(_):
        raise ImportError("not installed")

    monkeypatch.setattr(tokenization, "import_module", missing)
    (tmp_path / "a.py").write_text("pass")
    with pytest.raises(ValueError, match="optional tiktoken"):
        scraper.scrape_repo(tmp_path, tmp_path / "out", tokenizer="model:gpt-4o")
    assert not (tmp_path / "out.txt").exists()

    def unknown(_):
        raise KeyError("unknown model")

    monkeypatch.setattr(
        tokenization, "import_module", lambda _: SimpleNamespace(encoding_for_model=unknown)
    )
    with pytest.raises(ValueError, match="Cannot load tokenizer"):
        resolve_counter("model:unknown")


def test_model_memory_cap_before_publication(tmp_path, monkeypatch, model_counter):
    monkeypatch.setattr("reposcrape.export_plan.MAX_MODEL_PART_BYTES", 500)
    (tmp_path / "a.py").write_text("a" * 1000)
    with pytest.raises(ValueError, match="32 MiB"):
        scraper.scrape_repo(tmp_path, tmp_path / "out", tokenizer="model:test-model")
    assert not (tmp_path / "out.txt").exists()


def test_real_optional_backend_with_local_bpe(monkeypatch, tmp_path):
    """Real tiktoken encoder, no vocabulary download or network during tests."""
    backend = pytest.importorskip("tiktoken")
    ranks = {bytes([value]): value for value in range(256)}
    ranks[b"ab"] = 256
    encoding = backend.Encoding(
        name="reposcrape_test_bpe", pat_str=r"(?s).+", mergeable_ranks=ranks, special_tokens={}
    )
    monkeypatch.setattr(backend, "get_encoding", lambda _: encoding)
    (tmp_path / "a.py").write_text("ab" * 500)
    output = tmp_path / "out.json"
    paths = scraper.scrape_repo(
        tmp_path,
        output,
        output_format="json",
        tokenizer="encoding:reposcrape_test_bpe",
        max_tokens=400,
        oversized="split",
        manifest=True,
    )
    for path in paths:
        text = Path(path).read_bytes().decode()
        assert len(encoding.encode_ordinary(text)) <= 400


def test_model_default_overflow_does_not_publish(tmp_path, model_counter):
    (tmp_path / "large.txt").write_text("a" * 1500)
    with pytest.raises(ValueError, match="File exceeds the model token budget"):
        scraper.scrape_repo(
            tmp_path,
            tmp_path / "out.json",
            output_format="json",
            tokenizer="model:test-model",
            max_tokens=250,
        )
    assert not (tmp_path / "out.json").exists()


def test_model_header_budget_and_part_limit_fail_closed(tmp_path, model_counter):
    (tmp_path / "large.txt").write_text("a" * 30000)
    with pytest.raises(ValueError, match="structure exceeds"):
        scraper.scrape_repo(
            tmp_path,
            tmp_path / "out.txt",
            tokenizer="model:test-model",
            max_tokens=1,
        )
    with pytest.raises(ValueError, match="more than 50"):
        scraper.scrape_repo(
            tmp_path,
            tmp_path / "out.txt",
            tokenizer="model:test-model",
            max_tokens=250,
            oversized="split",
        )
    assert not list(tmp_path.glob("out*"))


def test_cancel_during_model_serialization_leaves_previous_output(tmp_path, monkeypatch):
    from threading import Event

    from reposcrape.export_plan import ScrapeCancelled

    (tmp_path / "a.py").write_text("hello")
    out = tmp_path / "out.txt"
    scraper.scrape_repo(tmp_path, out)
    before = out.read_bytes()
    cancel = Event()

    def count(text):
        cancel.set()
        return len(text)

    monkeypatch.setattr(
        scraper,
        "resolve_counter",
        lambda _: TokenCounter(
            "encoding:custom",
            "custom",
            count_model=count,
        ),
    )
    with pytest.raises(ScrapeCancelled):
        scraper.scrape_repo(
            tmp_path,
            out,
            tokenizer="encoding:custom",
            cancel_event=cancel,
        )
    assert out.read_bytes() == before
