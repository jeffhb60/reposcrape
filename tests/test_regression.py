"""Locked output contracts — do not delete or loosen without updating the spec."""

from __future__ import annotations

import re
from pathlib import Path

from reposcrape.file_reader import BINARY_PLACEHOLDER
from reposcrape.output_writer import SEPARATOR
from reposcrape.scraper import scrape_repo


def _extract_file_headers(text: str) -> list[str]:
    pattern = re.compile(rf"^(/[^\n]+)\n{re.escape(SEPARATOR)}$", re.MULTILINE)
    return pattern.findall(text)


def test_separator_is_exactly_43_dashes() -> None:
    assert SEPARATOR == "-" * 43
    assert len(SEPARATOR) == 43


def test_headers_are_repo_rooted_without_absolute_path(sample_repo: Path, tmp_path: Path) -> None:
    written = scrape_repo(sample_repo, tmp_path / "out.txt", parts=1)
    content = Path(written[0]).read_text(encoding="utf-8")
    headers = _extract_file_headers(content)

    assert headers
    assert all(h.startswith("/") for h in headers)
    assert str(sample_repo.resolve()) not in content


def test_negation_and_all_three_ignore_files(sample_repo: Path, tmp_path: Path) -> None:
    written = scrape_repo(sample_repo, tmp_path / "out.txt", parts=1)
    headers = set(_extract_file_headers(Path(written[0]).read_text(encoding="utf-8")))

    assert "/keep.log" in headers
    assert "/debug.log" not in headers
    assert "/build/out.o" not in headers
    assert "/docs/draft.md" not in headers
    assert "/scratch.tmp" not in headers


def test_multipart_count_no_duplication_no_loss_and_tree_only_in_part1(
    sample_repo: Path, tmp_path: Path
) -> None:
    single = scrape_repo(sample_repo, tmp_path / "single.txt", parts=1)
    expected_headers = _extract_file_headers(Path(single[0]).read_text(encoding="utf-8"))

    written = scrape_repo(sample_repo, tmp_path / "split.txt", parts=4)
    assert len(written) == 4

    seen: list[str] = []
    for idx, path in enumerate(written, start=1):
        text = Path(path).read_text(encoding="utf-8")
        if idx == 1:
            assert "REPOSITORY STRUCTURE" in text
        else:
            assert "REPOSITORY STRUCTURE" not in text
            assert f"Part {idx} of 4" in text
        seen.extend(_extract_file_headers(text))

    assert len(seen) == len(set(seen))
    assert sorted(seen) == sorted(expected_headers)


def test_backslash_patterns_match_on_posix(windows_style_repo: Path, tmp_path: Path) -> None:
    written = scrape_repo(windows_style_repo, tmp_path / "win.txt", parts=1)
    headers = set(_extract_file_headers(Path(written[0]).read_text(encoding="utf-8")))

    assert "/src/index.py" in headers
    assert "/dist/bundle.js" not in headers
    assert "/src/cache/temp.bin" not in headers


def test_binary_files_do_not_crash(sample_repo: Path, tmp_path: Path) -> None:
    written = scrape_repo(sample_repo, tmp_path / "bin.txt", parts=1)
    content = Path(written[0]).read_text(encoding="utf-8")
    assert "/data.bin" in content
    assert BINARY_PLACEHOLDER in content


def test_empty_repo_produces_valid_output(empty_repo: Path, tmp_path: Path) -> None:
    written = scrape_repo(empty_repo, tmp_path / "empty.txt", parts=2)
    assert len(written) == 2
    part1 = Path(written[0]).read_text(encoding="utf-8")
    part2 = Path(written[1]).read_text(encoding="utf-8")
    assert "REPOSITORY STRUCTURE" in part1
    assert "empty_repo/" in part1
    assert "FILE CONTENTS (continued)" in part2
