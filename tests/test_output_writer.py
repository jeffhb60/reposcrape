"""Unit tests for reposcrape.output_writer."""

from __future__ import annotations

from pathlib import Path

import pytest

from reposcrape.output_writer import SEPARATOR, format_file_block, split_files, write_output


def test_format_file_block_contract() -> None:
    block = format_file_block("/src/app.py", "x = 1\n")
    lines = block.splitlines()
    assert lines[0] == "/src/app.py"
    assert lines[1] == SEPARATOR
    assert len(lines[1]) == 43
    assert lines[2] == "x = 1"


def test_split_files_preserves_all_entries_and_count() -> None:
    files = [(f"/f{i}.txt", "a" * (i + 1) * 100) for i in range(6)]
    groups = split_files(files, parts=3)
    assert len(groups) == 3
    flattened = [item for group in groups for item in group]
    assert flattened == files


def test_split_files_fewer_files_than_parts() -> None:
    files = [("/only.py", "pass\n")]
    groups = split_files(files, parts=4)
    assert len(groups) == 4
    assert groups[0] == [("/only.py", "pass\n")]
    assert groups[1:] == [[], [], []]


def test_split_files_invalid_parts_raises() -> None:
    with pytest.raises(ValueError):
        split_files([], parts=0)


def test_write_output_appends_txt_suffix(tmp_path: Path) -> None:
    written = write_output("repo/", [("/a.py", "x = 1\n")], tmp_path / "dump", parts=1)
    assert len(written) == 1
    assert written[0].endswith("dump.txt")
    text = Path(written[0]).read_text(encoding="utf-8")
    assert "REPOSITORY STRUCTURE" in text
    assert "FILE CONTENTS" in text
    assert "/a.py" in text


def test_write_output_multipart_naming_and_headers(tmp_path: Path) -> None:
    files = [("/a.py", "a" * 50), ("/b.py", "b" * 50), ("/c.py", "c" * 50)]
    written = write_output("repo/", files, tmp_path / "out.txt", parts=3)
    assert [Path(p).name for p in written] == [
        "out_part1.txt",
        "out_part2.txt",
        "out_part3.txt",
    ]
    part1 = Path(written[0]).read_text(encoding="utf-8")
    part2 = Path(written[1]).read_text(encoding="utf-8")
    assert "REPOSITORY STRUCTURE" in part1
    assert "REPOSITORY STRUCTURE" not in part2
    assert "FILE CONTENTS (continued)" in part2
    assert "Part 2 of 3" in part2
