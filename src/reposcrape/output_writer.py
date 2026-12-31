"""Format file blocks, split evenly by character size, and write output files."""

from __future__ import annotations

import json
import os
import re
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import TextIO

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


def _part1_header(structure: str, delta: dict | None = None) -> str:
    delta_header = ""
    if delta is not None:
        delta_header = (
            "CONTEXT DELTA\n"
            "Replace or add file blocks by path (assemble all chunks); preserve unchanged "
            "files and discard paths listed as removed or unavailable. "
            "Removed means not discovered, not necessarily deleted on disk.\n"
            + json.dumps(delta, ensure_ascii=False, separators=(",", ":"))
            + "\n\n"
        )
    return (
        f"REPOSITORY STRUCTURE\n"
        f"{_SECTION_RULE}\n\n"
        f"{structure}\n\n"
        f"{_SECTION_RULE}\n\n"
        f"{delta_header}"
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


def normalize_output_path(output_name: str | Path, output_format: str = "text") -> Path:
    """Resolve the extension consistently for browsing, exclusions and writing."""
    out_path = Path(output_name).expanduser()
    if output_format not in {"text", "json"}:
        raise ValueError("output_format must be text or json")
    if not out_path.suffix:
        out_path = out_path.with_suffix(".json" if output_format == "json" else ".txt")
    elif output_format == "json" and out_path.suffix.lower() != ".json":
        raise ValueError("JSON output requires a .json filename")
    if out_path.name.casefold().endswith((".reposcrape-snapshot.json", ".reposcrape-profile.json")):
        raise ValueError("Context output cannot use a reserved metadata filename")
    return out_path


def output_paths(output_name: str | Path, parts: int) -> list[Path]:
    base = normalize_output_path(output_name)
    if parts == 1:
        return [base]
    return [base.with_name(f"{base.stem}_part{idx}{base.suffix}") for idx in range(1, parts + 1)]


def output_exclusion(output_name: str | Path) -> Callable[[Path], bool]:
    """Exclude the base output and all its prior numbered parts."""
    base = normalize_output_path(output_name).absolute()
    parent = base.parent.resolve()
    pattern = re.compile(
        re.escape(base.stem) + r"_part[0-9]+" + re.escape(base.suffix),
        re.IGNORECASE if os.name == "nt" else 0,
    )

    def excluded(path: Path) -> bool:
        if path.parent.resolve() != parent:
            return False
        if (
            os.path.normcase(path.name) == os.path.normcase(base.name)
            or pattern.fullmatch(path.name) is not None
            or os.path.normcase(path.name) == os.path.normcase(manifest_path(base).name)
        ):
            return True
        # Recognize previous exports after switching between TXT and JSON, without
        # excluding ordinary source files sharing the same stem.
        if (
            path.suffix.lower() in {".txt", ".json"}
            and re.fullmatch(
                re.escape(base.stem) + r"(?:_part[0-9]+)?",
                path.stem,
                re.IGNORECASE if os.name == "nt" else 0,
            )
            and path.is_file()
        ):
            try:
                validate_output(path)
            except (OSError, ValueError):
                return False
            return True
        return False

    return excluded


def manifest_path(output_name: str | Path) -> Path:
    base = normalize_output_path(output_name)
    return base.with_name(f"{base.stem}_manifest.json")


def is_export_prefix(prefix: bytes) -> bool:
    """Identify the known headers of RepoScrape context parts and manifests."""
    return any(
        prefix.startswith((first + "\n" + _SECTION_RULE + "\n").encode())
        or prefix.startswith((first + "\r\n" + _SECTION_RULE + "\r\n").encode())
        for first in ("REPOSITORY STRUCTURE", "FILE CONTENTS (continued)")
    ) or prefix.startswith(
        (
            b'{\n  "schema": "reposcrape-manifest-v1",',
            b'{"schema":"reposcrape-context-v1",',
        )
    )


def validate_output(target: Path) -> None:
    """Only replace previous RepoScrape exports, never arbitrary source files."""
    if target.is_symlink() or target.exists():
        if is_link(target) or not target.is_file():
            raise ValueError(f"Unsafe output destination: {target.name}")
        with target.open("rb") as stream:
            prefix = stream.read(256)
        if not is_export_prefix(prefix):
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
    groups = split_files(files, parts)

    def writer(group: list[tuple[str, str]], number: int) -> Callable[[TextIO], None]:
        def write(stream: TextIO) -> None:
            stream.write(
                _part1_header(structure) if number == 1 else _continued_header(number, parts)
            )
            for path, content in group:
                stream.write(format_file_block(path, content))

        return write

    stage_outputs(
        [
            (target, writer(group, i))
            for i, (target, group) in enumerate(zip(targets, groups, strict=True), start=1)
        ]
    )
    return [str(target) for target in targets]


def stage_outputs(
    outputs: list[tuple[Path, Callable[[TextIO], None]]],
    check_cancel: Callable[[], None] = lambda: None,
    *,
    create_only: frozenset[Path] = frozenset(),
) -> None:
    """Stage every output before publishing; cancellation leaves existing outputs intact.

    Each final replacement is atomic, but a multi-file publication is not a filesystem
    transaction. An OS error during replacement can leave a subset published.
    """
    staged: list[tuple[Path, Path]] = []
    if len({target.resolve() for target, _ in outputs}) != len(outputs):
        raise ValueError("Output destinations collide")

    def validate(target: Path) -> None:
        if target in create_only:
            if os.path.lexists(target):
                raise ValueError(f"Snapshot already exists: {target.name}")
        else:
            validate_output(target)

    try:
        for target, writer in outputs:
            check_cancel()
            validate(target)
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", newline="\n", dir=target.parent, delete=False
            ) as stream:
                temp_path = Path(stream.name)
                staged.append((temp_path, target))
                writer(stream)
        for _, target in staged:
            validate(target)
        check_cancel()
        # Once publication starts, finish it rather than interrupting between parts.
        for temp_path, target in staged:
            if target in create_only:
                # Atomic no-clobber publication, even if another writer creates it
                # after validation. The snapshot is published after context parts.
                os.link(temp_path, target)
            else:
                os.replace(temp_path, target)
    finally:
        for temp_path, _ in staged:
            temp_path.unlink(missing_ok=True)
