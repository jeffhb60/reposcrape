"""Format file blocks, split evenly by character size, and write output files."""

from __future__ import annotations

import os
import re
import tempfile
from collections.abc import Callable
from pathlib import Path

from reposcrape.safety import is_link

SEPARATOR = "-" * 43
_SECTION_RULE = "=" * 50


def format_file_block(path: str, content: str) -> str:
    """Format a single file entry with repo-rooted path and 43-dash separator."""
    body = content
    if body and not body.endswith("\n"):
        body += "\n"
    return f"{path}\n{SEPARATOR}\n{body}\n"


def _entry_size(entry: tuple[str, str]) -> int:
    path, content = entry
    return len(content) + len(path) + 60


def split_files(
    files: list[tuple[str, str]],
    parts: int,
) -> list[list[tuple[str, str]]]:
    """Partition *files* into exactly *parts* buckets by approximate character size."""
    if parts < 1:
        raise ValueError("parts must be >= 1")
    if parts == 1:
        return [list(files)]

    if len(files) <= parts:
        buckets: list[list[tuple[str, str]]] = [[item] for item in files]
        while len(buckets) < parts:
            buckets.append([])
        return buckets

    buckets = []
    remaining_size = sum(_entry_size(item) for item in files)
    idx = 0
    total_files = len(files)

    for part_idx in range(parts):
        remaining_parts = parts - part_idx
        if remaining_parts == 1:
            buckets.append(files[idx:])
            break

        target = remaining_size / remaining_parts
        current: list[tuple[str, str]] = []
        current_size = 0

        # Leave at least one file for each remaining bucket when possible
        while idx < total_files - (remaining_parts - 1):
            item = files[idx]
            size = _entry_size(item)
            if current and current_size + size > target:
                break
            current.append(item)
            current_size += size
            remaining_size -= size
            idx += 1

        buckets.append(current)

    return buckets


def _part1_header(structure: str) -> str:
    return (
        f"REPOSITORY STRUCTURE\n"
        f"{_SECTION_RULE}\n\n"
        f"{structure}\n\n"
        f"{_SECTION_RULE}\n\n"
        f"FILE CONTENTS\n"
        f"{_SECTION_RULE}\n\n"
    )


def _continued_header(part_num: int, total_parts: int) -> str:
    return (
        f"FILE CONTENTS (continued)\n"
        f"{_SECTION_RULE}\n"
        f"Part {part_num} of {total_parts}\n"
        f"{_SECTION_RULE}\n\n"
    )


def _normalize_output_path(output_name: str | Path) -> Path:
    out_path = Path(output_name).expanduser()
    if not out_path.suffix:
        out_path = out_path.with_suffix(".txt")
    return out_path


def output_paths(output_name: str | Path, parts: int) -> list[Path]:
    base = _normalize_output_path(output_name)
    if parts == 1:
        return [base]
    return [base.with_name(f"{base.stem}_part{idx}{base.suffix}") for idx in range(1, parts + 1)]


def output_exclusion(output_name: str | Path) -> Callable[[Path], bool]:
    """Exclude the base output and all its prior numbered parts."""
    base = _normalize_output_path(output_name).absolute()
    parent = base.parent.resolve()
    pattern = re.compile(
        re.escape(base.stem) + r"_part[0-9]+" + re.escape(base.suffix),
        re.IGNORECASE if os.name == "nt" else 0,
    )

    def excluded(path: Path) -> bool:
        return path.parent.resolve() == parent and (
            os.path.normcase(path.name) == os.path.normcase(base.name)
            or pattern.fullmatch(path.name) is not None
        )

    return excluded


def validate_output(target: Path) -> None:
    """Only replace previous RepoScrape exports, never arbitrary source files."""
    if target.is_symlink() or target.exists():
        if is_link(target) or not target.is_file():
            raise ValueError(f"Unsafe output destination: {target.name}")
        with target.open("rb") as stream:
            prefix = stream.read(256)
        valid = any(
            prefix.startswith((first + "\n" + _SECTION_RULE + "\n").encode())
            or prefix.startswith((first + "\r\n" + _SECTION_RULE + "\r\n").encode())
            for first in ("REPOSITORY STRUCTURE", "FILE CONTENTS (continued)")
        )
        if not valid:
            raise ValueError(f"Refusing to overwrite non-export file: {target.name}")


def write_output(
    structure: str,
    files: list[tuple[str, str]],
    output_name: str | Path,
    parts: int = 1,
) -> list[str]:
    """Write formatted repository contents to 1 or N files and return written paths."""
    if parts < 1:
        raise ValueError("parts must be >= 1")

    targets = output_paths(output_name, parts)
    for target in targets:
        validate_output(target)
    groups = split_files(files, parts)
    written: list[str] = []

    for part_idx, (target, group) in enumerate(zip(targets, groups, strict=True), start=1):
        target.parent.mkdir(parents=True, exist_ok=True)
        header = _part1_header(structure) if part_idx == 1 else _continued_header(part_idx, parts)
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", dir=target.parent, delete=False
        ) as stream:
            temp_path = Path(stream.name)
            try:
                stream.write(header)
                for path, content in group:
                    stream.write(format_file_block(path, content))
                stream.close()
                validate_output(target)
                os.replace(temp_path, target)
            finally:
                temp_path.unlink(missing_ok=True)
        written.append(str(target))

    return written
