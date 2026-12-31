"""Public UI-agnostic orchestration API for RepoScrape."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event

from reposcrape.discovery import discover
from reposcrape.export_plan import (
    budget_groups,
    check_cancel,
    fixed_groups,
    spool_entries,
    write_json_part,
    write_manifest,
    write_text_part,
)
from reposcrape.ignore_loader import IgnoreMatcher
from reposcrape.output_writer import (
    manifest_path,
    normalize_output_path,
    output_exclusion,
    output_paths,
    stage_outputs,
)
from reposcrape.safety import DEFAULT_MAX_FILE_BYTES
from reposcrape.selection.scope import ExportSelection
from reposcrape.structure_builder import render_structure


def scrape_repo(
    repo_root: str | Path,
    output_name: str | Path,
    parts: int = 1,
    progress: Callable[[str], None] | None = None,
    *,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    max_tokens: int | None = None,
    manifest: bool = False,
    cancel_event: Event | None = None,
    output_format: str = "text",
    include_files: Iterable[str] | None = None,
    include_dirs: Iterable[str] | None = None,
    oversized: str = "error",
) -> list[str]:
    """Export local repository context using a bounded per-file read and disk spool."""

    def log(message: str) -> None:
        if progress:
            progress(message)

    if not isinstance(parts, int) or not 1 <= parts <= 50:
        raise ValueError("parts must be an integer between 1 and 50")
    if not isinstance(max_file_bytes, int) or max_file_bytes < 1:
        raise ValueError("max_file_bytes must be a positive integer")
    if max_tokens is not None and (not isinstance(max_tokens, int) or max_tokens < 1 or parts != 1):
        raise ValueError("max_tokens must be positive and cannot be combined with multiple parts")
    root = Path(repo_root).expanduser().resolve()
    if not root.is_dir():
        raise ValueError("Repository root is not a valid directory")
    if not str(output_name).strip():
        raise ValueError("Output filename is required")
    output_name = normalize_output_path(output_name, output_format)
    if oversized not in {"error", "skip", "split"}:
        raise ValueError("oversized must be error, skip or split")
    if max_tokens is None and oversized != "error":
        raise ValueError("oversized skip or split requires max_tokens")
    selection = ExportSelection.create(include_files, include_dirs)
    observed: set[str] = set()
    admitted_dirs: set[Path] = set()
    check_cancel(cancel_event)
    log("Loading ignore rules...")
    matcher = IgnoreMatcher(root)
    log("Discovering repository...")
    entries = []
    files = []
    records: list[dict] = []

    def skipped(path: str, reason: str) -> None:
        check_cancel(cancel_event)
        if selection is not None and (path in selection.files or path in selection.directories):
            observed.add(path)
        records.append({"path": path, "status": "skipped", "reason": reason})
        log(f"Skipped {path}: {reason}")

    excluded = output_exclusion(output_name)
    with TemporaryDirectory(prefix="reposcrape-") as directory:
        spool = Path(directory).resolve()
        for path, is_dir in discover(
            root,
            matcher,
            excluded=lambda p: p == spool or excluded(p),
            on_skip=skipped,
            checkpoint=partial(check_cancel, cancel_event),
        ):
            check_cancel(cancel_event)
            if is_dir:
                entries.append((path, True))
                continue
            relative = "/" + path.relative_to(root).as_posix()
            if selection is not None:
                matched = selection.matches(relative)
                if not matched:
                    skipped(relative, "not_selected")
                    continue
                observed.update(matched)
            items, status = spool_entries(
                root,
                path,
                spool,
                len(files),
                max_file_bytes,
                output_format,
                max_tokens=max_tokens,
                oversized=oversized,
                cancel=cancel_event,
            )
            if not items:
                skipped(relative, status)
                continue
            entries.append((path, False))
            files.extend(items)
            if selection is not None or oversized == "skip":
                admitted_dirs.update(
                    parent for parent in path.parents if parent.is_relative_to(root)
                )
            if len(items) > 1:
                log(f"Split {relative} into {len(items)} chunks.")
            if status != "included":
                log(f"Placeholder {relative}: {status}")
        if selection is not None:
            for missing in sorted((selection.files | selection.directories) - observed):
                skipped(missing, "not_found_or_excluded")
            if not files:
                raise ValueError("No selected files are eligible for export")
        if selection is not None or oversized == "skip":
            entries = [
                (path, is_dir) for path, is_dir in entries if not is_dir or path in admitted_dirs
            ]
        log(f"Collected {sum(not is_dir for _, is_dir in entries)} file(s).")
        check_cancel(cancel_event)
        structure = render_structure(root, entries)
        if max_tokens is not None:
            groups = budget_groups(files, structure, max_tokens, output_format)
        else:
            groups = fixed_groups(files, parts)
        targets = output_paths(output_name, len(groups))
        outputs = []
        for number, (target, group) in enumerate(zip(targets, groups, strict=True), start=1):
            for item in group:
                record = {
                    "path": item.path,
                    "status": item.status,
                    "part": number,
                    "formatted_bytes": item.block_bytes,
                }
                if item.chunk is not None:
                    record.update(chunk=item.chunk, chunks=item.chunks)
                records.append(record)
            outputs.append(
                (
                    target,
                    partial(
                        _write_part if output_format == "text" else write_json_part,
                        structure=structure,
                        group=group,
                        number=number,
                        total=len(groups),
                        cancel=cancel_event,
                    ),
                )
            )
        if manifest:
            outputs.append(
                (
                    manifest_path(output_name),
                    partial(
                        _write_manifest,
                        records=records,
                        targets=targets,
                    ),
                )
            )
        log("Writing output...")
        stage_outputs(outputs, partial(check_cancel, cancel_event))
    log(f"Done. Wrote {len(targets)} file(s).")
    if manifest:
        log(f"Manifest: {manifest_path(output_name).name}")
    # Preserve the existing API: list the context parts, not the optional manifest.
    return [str(target) for target in targets]


# TextIO-first adapters for functools.partial and the staged writer.
_write_part = write_text_part
_write_manifest = write_manifest
