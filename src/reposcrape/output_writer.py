"""Format file blocks, split evenly by character size, and write output files."""

from __future__ import annotations

from pathlib import Path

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


def write_output(
    structure: str,
    files: list[tuple[str, str]],
    output_name: str | Path,
    parts: int = 1,
) -> list[str]:
    """Write formatted repository contents to 1 or N files and return written paths."""
    if parts < 1:
        raise ValueError("parts must be >= 1")

    base_path = _normalize_output_path(output_name)
    base_path.parent.mkdir(parents=True, exist_ok=True)

    groups = split_files(files, parts)
    written: list[str] = []

    for part_idx, group in enumerate(groups, start=1):
        if parts == 1:
            target_path = base_path
        else:
            target_path = base_path.parent / f"{base_path.stem}_part{part_idx}{base_path.suffix}"

        header = _part1_header(structure) if part_idx == 1 else _continued_header(part_idx, parts)
        blocks = "".join(format_file_block(path, content) for path, content in group)
        target_path.write_text(header + blocks, encoding="utf-8")
        written.append(str(target_path))

    return written
