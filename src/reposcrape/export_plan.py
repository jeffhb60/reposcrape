"""Bounded-memory context planning, estimated token budgets and manifests."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from io import StringIO
from pathlib import Path
from threading import Event
from typing import TextIO

from reposcrape.file_reader import read_entry
from reposcrape.output_writer import (
    _continued_header,
    _part1_header,
    format_file_block,
)
from reposcrape.tokenization import (
    BYTES_PER_ESTIMATED_TOKEN,
    MAX_MODEL_PART_BYTES,
    TokenCounter,
)
from reposcrape.tokenization import estimate_tokens as estimate_tokens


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


def _fitting_prefix(start: int, stop: int, fits: Callable[[int], bool]) -> int:
    """Probe short prefixes first, then refine; every accepted prefix was measured.

    Token lengths can be nonmonotone. This is conservative packing, not a
    guarantee of a globally maximal prefix. Exponential probes avoid encoding
    most of a large repository merely to find one small budget-sized part.
    """
    end = start
    step = 1
    while end < stop:
        candidate = min(stop, start + step)
        if not fits(candidate):
            low, high = end + 1, candidate - 1
            while low <= high:
                middle = (low + high) // 2
                if fits(middle):
                    end = middle
                    low = middle + 1
                else:
                    high = middle - 1
            break
        end = candidate
        step *= 2
    return end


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
    counter: TokenCounter | None = None,
    unchanged: Callable[[str, str], bool] | None = None,
) -> tuple[list[SpoolEntry], str]:
    """Screen the entire bounded file before optionally splitting its normalized text."""
    check_cancel(cancel)
    content, status = read_entry(root, path, max_file_bytes)
    if content is None:
        return [], status
    if unchanged is not None and unchanged(
        hashlib.sha256(content.encode("utf-8")).hexdigest(), status
    ):
        return [], "unchanged"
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

    def fits(candidate: bytes) -> bool:
        if counter is not None and counter.exact:
            return model_block_fits(candidate, max_tokens, output_format, counter)
        return len(candidate) <= capacity

    if fits(block):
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
        high = (
            len(content)
            if counter is not None and counter.exact
            else min(len(content), start + max(1, capacity))
        )

        def prefix_fits(middle: int, beginning: int = start) -> bool:
            check_cancel(cancel)
            candidate = _block(relative, content[beginning:middle], status, output_format, 50, 50)
            return fits(candidate)

        end = _fitting_prefix(start, high, prefix_fits)
        if end == start:
            raise ValueError(f"Token budget too small for a chunk of: {relative}")
        spans.append((start, end))
        start = end
    total = len(spans)
    result = []
    for n, (a, b) in enumerate(spans, 1):
        chunk = _block(relative, content[a:b], status, output_format, n, total)
        if not fits(chunk):
            raise ValueError(f"Final chunk exceeds the token budget: {relative}")
        result.append(save(chunk, n, total))
    return result, status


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
    delta: dict | None = None,
) -> list[list[SpoolEntry]]:
    """Partition by formatted UTF-8 bytes, including headers; never split a prepared block."""
    limit = max_tokens * BYTES_PER_ESTIMATED_TOKEN
    # 50 is the supported maximum; reserve its header width for all continuations.
    if output_format == "json":
        first_size = len(json_header(structure, 1, 50, delta).encode("utf-8")) + 3
        other_size = len(json_header(structure, 50, 50).encode("utf-8")) + 3
    else:
        first_size = len(_part1_header(structure, delta).encode("utf-8"))
        other_size = len(_continued_header(50, 50).encode("utf-8"))
    if first_size > limit:
        raise ValueError(
            "Repository structure exceeds the estimated token budget (including delta metadata)"
        )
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
    delta: dict | None = None,
) -> None:
    stream.write(
        _part1_header(structure, delta) if number == 1 else _continued_header(number, total)
    )
    for entry in group:
        check_cancel(cancel)
        with entry.spool.open(encoding="utf-8", newline="") as source:
            while chunk := source.read(65536):
                check_cancel(cancel)
                stream.write(chunk)


def json_header(structure: str, number: int, total: int, delta: dict | None = None) -> str:
    metadata = {"schema": "reposcrape-context-v1", "part": number, "parts": total}
    if number == 1:
        metadata["structure"] = structure
        if delta is not None:
            metadata["delta"] = delta
    return json.dumps(metadata, ensure_ascii=False, separators=(",", ":"))[:-1] + ',"files":['


def write_json_part(
    stream: TextIO,
    structure: str,
    group: Sequence[SpoolEntry],
    number: int,
    total: int,
    cancel: Event | None,
    delta: dict | None = None,
) -> None:
    """Each part is valid, independently parseable JSON."""
    stream.write(json_header(structure, number, total, delta))
    for i, entry in enumerate(group):
        check_cancel(cancel)
        if i:
            stream.write(",")
        with entry.spool.open(encoding="utf-8", newline="") as source:
            while chunk := source.read(65536):
                check_cancel(cancel)
                stream.write(chunk)
    stream.write("]}\n")


def part_size(
    group: Sequence[SpoolEntry],
    structure: str,
    number: int,
    total: int,
    output_format: str,
    delta: dict | None = None,
) -> int:
    """Exact serialized UTF-8 byte length using metadata, without reading the spool."""
    if output_format == "json":
        overhead = len(json_header(structure, number, total, delta).encode("utf-8")) + 3
        overhead += max(0, len(group) - 1)
    else:
        header = (
            _part1_header(structure, delta) if number == 1 else _continued_header(number, total)
        )
        overhead = len(header.encode("utf-8"))
    return overhead + sum(entry.block_bytes for entry in group)


def part_count(
    group: Sequence[SpoolEntry],
    structure: str,
    number: int,
    total: int,
    output_format: str,
    counter: TokenCounter,
    cancel: Event | None,
    delta: dict | None = None,
) -> tuple[int, int]:
    """Count the complete serialized payload, including boundaries, not summed BPE counts."""
    check_cancel(cancel)
    size = part_size(group, structure, number, total, output_format, delta)
    if not counter.exact:
        return size, estimate_tokens(size)
    if size > MAX_MODEL_PART_BYTES:
        raise ValueError("Model token counting exceeds the 32 MiB serialized-part limit")
    stream = StringIO()
    writer = write_json_part if output_format == "json" else write_text_part
    writer(stream, structure, group, number, total, cancel, delta)
    result = counter.count(stream.getvalue())
    check_cancel(cancel)
    return size, result


def model_block_fits(block: bytes, limit: int, output_format: str, counter: TokenCounter) -> bool:
    if output_format == "json":
        before, after = json_header("", 50, 50), "]}\n"
    else:
        before, after = _continued_header(50, 50), ""
    if len(block) + len(before.encode("utf-8")) + len(after) > MAX_MODEL_PART_BYTES:
        return False
    return counter.count(before + block.decode("utf-8") + after) <= limit


def model_budget_groups(
    entries: Sequence[SpoolEntry],
    structure: str,
    max_tokens: int,
    output_format: str,
    counter: TokenCounter,
    cancel: Event | None,
    delta: dict | None = None,
) -> list[list[SpoolEntry]]:
    """Greedily pack verified contiguous groups, using actual serialized token counts.

    Part-count metadata can change tokenization. Replan with the actual part
    count until stable; fail closed on a cycle rather than publish an overrun.
    """
    total_hint = 50
    seen = set()
    while total_hint not in seen:
        seen.add(total_hint)
        groups: list[list[SpoolEntry]] = []
        start = 0

        def fits(group: Sequence[SpoolEntry], number: int, total: int = total_hint) -> bool:
            if (
                part_size(group, structure, number, total, output_format, delta)
                > MAX_MODEL_PART_BYTES
            ):
                return False
            return (
                part_count(group, structure, number, total, output_format, counter, cancel, delta)[
                    1
                ]
                <= max_tokens
            )

        if not fits([], 1):
            raise ValueError(
                "Repository structure exceeds the model token budget (including delta metadata)"
            )
        while start < len(entries) or not groups:
            check_cancel(cancel)
            number = len(groups) + 1
            if number > 50:
                raise ValueError("Model token budget requires more than 50 parts")

            def prefix_fits(end: int, beginning: int = start, part_number: int = number) -> bool:
                return fits(entries[beginning:end], part_number)

            end = _fitting_prefix(start, len(entries), prefix_fits)
            if end == start and start < len(entries) and number != 1:
                raise ValueError(f"File exceeds the model token budget: {entries[start].path}")
            groups.append(list(entries[start:end]))
            start = end
        if len(groups) == total_hint:
            return groups
        total_hint = len(groups)
    raise ValueError("Model budget could not stabilize; increase the budget or select fewer files")


def write_manifest(
    stream: TextIO,
    records: list[dict],
    targets: Sequence[Path],
    *,
    tokenization: dict | None = None,
    part_counts: list[dict] | None = None,
    delta: dict | None = None,
) -> None:
    """Write metadata only; no source contents or absolute paths."""
    json.dump(
        {
            "schema": "reposcrape-manifest-v1",
            "outputs": [target.name for target in targets],
            "entries": records,
            **({"delta": delta} if delta is not None else {}),
            "token_estimator": (tokenization or {}).get("method", "ceil(utf8_bytes/4)"),
            **(
                {
                    "tokenization": tokenization,
                    "part_counts": part_counts,
                    "total_tokens": sum(part["tokens"] for part in part_counts or []),
                }
                if tokenization is not None
                else {}
            ),
        },
        stream,
        indent=2,
        ensure_ascii=False,
    )
    stream.write("\n")
