"""Bounded-memory context planning, estimated token budgets and manifests."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from threading import Event
from typing import TextIO

from reposcrape.file_reader import read_entry
from reposcrape.output_writer import (
    _continued_header,
    _part1_header,
    format_file_block,
)

BYTES_PER_ESTIMATED_TOKEN = 4


class ScrapeCancelled(Exception):
    """Raised when a scrape is cancelled before publication."""


def check_cancel(event: Event | None) -> None:
    if event is not None and event.is_set():
        raise ScrapeCancelled("Scrape cancelled")


@dataclass(frozen=True)
class SpoolEntry:
    path: str
    spool: Path
    block_bytes: int
    status: str
    chunk: int | None = None
    chunks: int | None = None


def spool_entry(
    root: Path,
    path: Path,
    directory: Path,
    index: int,
    max_file_bytes: int,
    output_format: str = "text",
) -> tuple[SpoolEntry | None, str]:
    """Read one bounded file; store only permitted, formatted text on disk."""
    entries, status = spool_entries(root, path, directory, index, max_file_bytes, output_format)
    return (entries[0] if entries else None), status


def _block(
    relative: str,
    content: str,
    status: str,
    output_format: str,
    chunk: int | None = None,
    chunks: int | None = None,
) -> bytes:
    if output_format == "json":
        record = {"path": relative, "content": content, "status": status}
        if chunk is not None:
            record.update(chunk=chunk, chunks=chunks)
        return json.dumps(record, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if chunk is not None:
        content = f"[RepoScrape chunk {chunk}/{chunks}]\n{content}"
    return format_file_block(relative, content).encode("utf-8")


def continuation_capacity(max_tokens: int, output_format: str) -> int:
    """Conservative payload capacity, including JSON delimiter and closing bytes."""
    if output_format == "json":
        overhead = len(json_header("", 50, 50).encode("utf-8")) + 4
    else:
        overhead = len(_continued_header(50, 50).encode("utf-8"))
    return max_tokens * BYTES_PER_ESTIMATED_TOKEN - overhead


def spool_entries(
    root: Path,
    path: Path,
    directory: Path,
    index: int,
    max_file_bytes: int,
    output_format: str = "text",
    *,
    max_tokens: int | None = None,
    oversized: str = "error",
    cancel: Event | None = None,
) -> tuple[list[SpoolEntry], str]:
    """Screen the entire bounded file before optionally splitting its normalized text."""
    check_cancel(cancel)
    content, status = read_entry(root, path, max_file_bytes)
    if content is None:
        return [], status
    relative = "/" + path.relative_to(root).as_posix()

    def save(block: bytes, chunk: int | None = None, chunks: int | None = None) -> SpoolEntry:
        check_cancel(cancel)
        spool_path = directory / f"{index}-{chunk or 0}.block"
        spool_path.write_bytes(block)
        return SpoolEntry(relative, spool_path, len(block), status, chunk, chunks)

    block = _block(relative, content, status, output_format)
    if max_tokens is None or oversized == "error":
        return [save(block)], status
    capacity = continuation_capacity(max_tokens, output_format)
    if len(block) <= capacity:
        return [save(block)], status
    if oversized == "skip":
        return [], "token_budget"
    # A placeholder is not source content and should never be fragmented.
    if status != "included" or not content:
        raise ValueError(f"File exceeds the estimated token budget: {relative}")

    # Reserve the maximum chunk-number width (at most 50 parts). Search on
    # Unicode code-point boundaries and measure actual serialized UTF-8 bytes,
    # including escaping in JSON. Retain only offsets, not all formatted chunks.
    spans = []
    start = 0
    while start < len(content):
        check_cancel(cancel)
        if len(spans) == 50:
            raise ValueError(f"File requires more than 50 chunks: {relative}")
        low, high = start + 1, min(len(content), start + max(1, capacity))
        end = start
        while low <= high:
            check_cancel(cancel)
            middle = (low + high) // 2
            candidate = _block(relative, content[start:middle], status, output_format, 50, 50)
            if len(candidate) <= capacity:
                end = middle
                low = middle + 1
            else:
                high = middle - 1
        if end == start:
            raise ValueError(f"Token budget too small for a chunk of: {relative}")
        spans.append((start, end))
        start = end
    total = len(spans)
    return [
        save(_block(relative, content[a:b], status, output_format, n, total), n, total)
        for n, (a, b) in enumerate(spans, 1)
    ], status


def estimate_tokens(size_bytes: int) -> int:
    """Model-neutral approximation, not a tokenizer or a model's hard limit."""
    return (size_bytes + BYTES_PER_ESTIMATED_TOKEN - 1) // BYTES_PER_ESTIMATED_TOKEN


def fixed_groups(entries: Sequence[SpoolEntry], parts: int) -> list[list[SpoolEntry]]:
    """Partition whole blocks in order, leaving space for remaining parts."""
    groups: list[list[SpoolEntry]] = []
    remaining = sum(item.block_bytes for item in entries)
    pos = 0
    for i in range(parts):
        left = parts - i
        if left == 1:
            groups.append(list(entries[pos:]))
            break
        group: list[SpoolEntry] = []
        size = 0
        target = remaining / left
        while pos < len(entries) and (not group or pos < len(entries) - (left - 1)):
            entry = entries[pos]
            if group and size + entry.block_bytes > target:
                break
            group.append(entry)
            size += entry.block_bytes
            pos += 1
        remaining -= size
        groups.append(group)
    return groups


def budget_groups(
    entries: Sequence[SpoolEntry],
    structure: str,
    max_tokens: int,
    output_format: str = "text",
) -> list[list[SpoolEntry]]:
    """Partition by formatted UTF-8 bytes, including headers; never split a prepared block."""
    limit = max_tokens * BYTES_PER_ESTIMATED_TOKEN
    # 50 is the supported maximum; reserve its header width for all continuations.
    if output_format == "json":
        first_size = len(json_header(structure, 1, 50).encode("utf-8")) + 3
        other_size = len(json_header(structure, 50, 50).encode("utf-8")) + 3
    else:
        first_size = len(_part1_header(structure).encode("utf-8"))
        other_size = len(_continued_header(50, 50).encode("utf-8"))
    if first_size > limit:
        raise ValueError("Repository structure exceeds the estimated token budget")
    groups: list[list[SpoolEntry]] = [[]]
    used = first_size
    for entry in entries:
        size = entry.block_bytes + (1 if output_format == "json" else 0)
        if used + size > limit:
            if size + other_size > limit:
                raise ValueError(f"File exceeds the estimated token budget: {entry.path}")
            if len(groups) >= 50:
                raise ValueError("Estimated token budget requires more than 50 parts")
            groups.append([])
            used = other_size
        groups[-1].append(entry)
        used += size
    return groups


def write_text_part(
    stream: TextIO,
    structure: str,
    group: Sequence[SpoolEntry],
    number: int,
    total: int,
    cancel: Event | None,
) -> None:
    stream.write(_part1_header(structure) if number == 1 else _continued_header(number, total))
    for entry in group:
        check_cancel(cancel)
        with entry.spool.open(encoding="utf-8", newline="") as source:
            while chunk := source.read(65536):
                check_cancel(cancel)
                stream.write(chunk)


def json_header(structure: str, number: int, total: int) -> str:
    metadata = {"schema": "reposcrape-context-v1", "part": number, "parts": total}
    if number == 1:
        metadata["structure"] = structure
    return json.dumps(metadata, ensure_ascii=False, separators=(",", ":"))[:-1] + ',"files":['


def write_json_part(
    stream: TextIO,
    structure: str,
    group: Sequence[SpoolEntry],
    number: int,
    total: int,
    cancel: Event | None,
) -> None:
    """Each part is valid, independently parseable JSON."""
    stream.write(json_header(structure, number, total))
    for i, entry in enumerate(group):
        check_cancel(cancel)
        if i:
            stream.write(",")
        with entry.spool.open(encoding="utf-8", newline="") as source:
            while chunk := source.read(65536):
                check_cancel(cancel)
                stream.write(chunk)
    stream.write("]}\n")


def write_manifest(stream: TextIO, records: list[dict], targets: Sequence[Path]) -> None:
    """Write metadata only; no source contents or absolute paths."""
    json.dump(
        {
            "schema": "reposcrape-manifest-v1",
            "outputs": [target.name for target in targets],
            "entries": records,
            "token_estimator": "ceil(utf8_bytes/4)",
        },
        stream,
        indent=2,
        ensure_ascii=False,
    )
    stream.write("\n")
