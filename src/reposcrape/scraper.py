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
    model_budget_groups,
    part_count,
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
from reposcrape.profiles import ContextProfile
from reposcrape.safety import DEFAULT_MAX_FILE_BYTES
from reposcrape.selection.scope import ExportSelection
from reposcrape.snapshots import (
    Snapshot,
    delta_metadata,
    load_snapshot,
    snapshot_path,
    validate_new_snapshot,
    write_snapshot,
)
from reposcrape.structure_builder import render_structure
from reposcrape.tokenization import resolve_counter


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
    tokenizer: str = "estimate",
    max_total_tokens: int | None = None,
    since: str | Path | None = None,
    snapshot: str | Path | None = None,
) -> list[str]:
    """Export local repository context using a bounded per-file read and disk spool."""

    def log(message: str) -> None:
        if progress:
            progress(message)

    profile = ContextProfile(
        include_files=include_files,
        include_dirs=include_dirs,
        parts=parts,
        max_file_bytes=max_file_bytes,
        max_tokens=max_tokens,
        max_total_tokens=max_total_tokens,
        manifest=manifest,
        output_format=output_format,
        oversized=oversized,
        tokenizer=tokenizer,
    )
    root = Path(repo_root).expanduser().resolve()
    if not root.is_dir():
        raise ValueError("Repository root is not a valid directory")
    if not str(output_name).strip():
        raise ValueError("Output filename is required")
    output_name = normalize_output_path(output_name, output_format)
    selection = ExportSelection.create(profile.include_files, profile.include_dirs)
    check_cancel(cancel_event)
    destination = snapshot_path(snapshot) if snapshot is not None else None
    if destination is not None:
        validate_new_snapshot(destination)
    baseline = load_snapshot(snapshot_path(since), root, selection) if since is not None else None
    tracking = baseline is not None or destination is not None
    fingerprints: dict[str, dict[str, str]] = {}
    history = set(baseline.outputs) if baseline is not None else set()
    if tracking and output_name.resolve().is_relative_to(root):
        history.add("/" + output_name.resolve().relative_to(root).as_posix())
    if baseline is not None:
        log(f"Incremental export from snapshot {baseline.id[:12]}")
    counter = resolve_counter(tokenizer)
    observed: set[str] = set()
    admitted_dirs: set[Path] = set()
    check_cancel(cancel_event)
    if selection is None:
        log("Export scope: entire repository")
    else:
        log(
            f"Export scope: {len(selection.files)} file(s), {len(selection.directories)} subtree(s)"
        )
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

    exclusions = [output_exclusion(output_name)]
    if baseline is not None:
        exclusions.extend(output_exclusion(root / path[1:]) for path in baseline.outputs)

    def excluded(path: Path) -> bool:
        return any(exclude(path) for exclude in exclusions)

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
            fingerprint: dict[str, str] = {}

            def unchanged(
                sha256: str, status: str, fingerprint=fingerprint, relative=relative
            ) -> bool:
                fingerprint.update(sha256=sha256, status=status)
                return baseline is not None and baseline.files.get(relative) == fingerprint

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
                counter=counter,
                unchanged=unchanged if tracking else None,
            )
            if status == "unchanged":
                fingerprints[relative] = fingerprint
                records.append({"path": relative, "status": "unchanged"})
                continue
            if not items:
                skipped(relative, status)
                continue
            if tracking:
                fingerprints[relative] = fingerprint
            entries.append((path, False))
            files.extend(items)
            if selection is not None or oversized == "skip" or baseline is not None:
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
            if not files and baseline is None:
                raise ValueError("No selected files are eligible for export")
        if selection is not None or oversized == "skip" or baseline is not None:
            entries = [
                (path, is_dir) for path, is_dir in entries if not is_dir or path in admitted_dirs
            ]
        log(f"Collected {sum(not is_dir for _, is_dir in entries)} file(s).")
        check_cancel(cancel_event)
        structure = render_structure(root, entries)
        successor = Snapshot.create(root, selection, fingerprints, history) if tracking else None
        snapshot_content = successor.serialize() if destination is not None else None
        delta = delta_metadata(baseline, successor, records) if baseline is not None else None
        if delta is not None:
            log(
                f"Delta: {delta['added']} added, {delta['modified']} modified, "
                f"{delta['unchanged']} unchanged, {len(delta['removed'])} not discovered, "
                f"{len(delta['unavailable'])} unavailable"
            )
        if max_tokens is not None:
            groups = (
                model_budget_groups(
                    files, structure, max_tokens, output_format, counter, cancel_event, delta
                )
                if counter.exact
                else budget_groups(files, structure, max_tokens, output_format, delta)
            )
        else:
            groups = fixed_groups(files, parts)
        targets = output_paths(output_name, len(groups))
        counts = []
        for number, (target, group) in enumerate(zip(targets, groups, strict=True), start=1):
            size, tokens = part_count(
                group, structure, number, len(groups), output_format, counter, cancel_event, delta
            )
            if max_tokens is not None and tokens > max_tokens:
                raise ValueError(f"Formatted part exceeds the token budget: {target.name}")
            counts.append({"path": target.name, "bytes": size, "tokens": tokens})
            log(f"{target.name}: {tokens:,} tokens ({counter.label})")
        total_tokens = sum(part["tokens"] for part in counts)
        log(f"Total context: {total_tokens:,} tokens ({counter.label})")
        if max_total_tokens is not None and total_tokens > max_total_tokens:
            raise ValueError(
                f"Total context exceeds max_total_tokens: {total_tokens} > {max_total_tokens}; "
                "select fewer files or increase the total budget"
            )
        outputs = []
        for number, (target, group) in enumerate(zip(targets, groups, strict=True), start=1):
            for item in group:
                record = {
                    "path": item.path,
                    "status": item.status,
                    "part": number,
                    "formatted_bytes": item.block_bytes,
                }
                if baseline is not None:
                    record["change"] = "modified" if item.path in baseline.files else "added"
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
                        **({"delta": delta} if delta is not None else {}),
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
                        tokenization=counter.description(),
                        part_counts=counts,
                        **({"delta": delta} if delta is not None else {}),
                    ),
                )
            )
        if destination is not None:
            outputs.append((destination, partial(write_snapshot, content=snapshot_content)))
        log("Writing output...")
        stage_outputs(
            outputs,
            partial(check_cancel, cancel_event),
            create_only=frozenset({destination}) if destination is not None else frozenset(),
        )
    if destination is not None:
        log(f"Snapshot: {destination.name} ({successor.id[:12]})")
    log(f"Done. Wrote {len(targets)} file(s).")
    if manifest:
        log(f"Manifest: {manifest_path(output_name).name}")
    # Preserve the existing API: list the context parts, not the optional manifest.
    return [str(target) for target in targets]


# TextIO-first adapters for functools.partial and the staged writer.
_write_part = write_text_part
_write_manifest = write_manifest
