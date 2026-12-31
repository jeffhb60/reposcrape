"""Public UI-agnostic orchestration API for RepoScrape."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from reposcrape.discovery import discover
from reposcrape.file_reader import read_entry
from reposcrape.ignore_loader import IgnoreMatcher
from reposcrape.output_writer import output_exclusion, output_paths, validate_output, write_output
from reposcrape.safety import DEFAULT_MAX_FILE_BYTES
from reposcrape.structure_builder import render_structure


def scrape_repo(
    repo_root: str | Path,
    output_name: str | Path,
    parts: int = 1,
    progress: Callable[[str], None] | None = None,
    *,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
) -> list[str]:
    """Export a repository locally, excluding unsafe and oversized files."""

    def log(message: str) -> None:
        if progress:
            progress(message)

    if not isinstance(parts, int) or not 1 <= parts <= 50:
        raise ValueError("parts must be an integer between 1 and 50")
    if not isinstance(max_file_bytes, int) or max_file_bytes < 1:
        raise ValueError("max_file_bytes must be a positive integer")
    root = Path(repo_root).expanduser().resolve()
    if not root.is_dir():
        raise ValueError("Repository root is not a valid directory")
    if not str(output_name).strip():
        raise ValueError("Output filename is required")
    for target in output_paths(output_name, parts):
        validate_output(target)

    log("Loading ignore rules...")
    matcher = IgnoreMatcher(root)
    log("Discovering repository...")
    entries = []
    files = []

    def skipped(path: str, reason: str) -> None:
        log(f"Skipped {path}: {reason}")

    for path, is_dir in discover(
        root, matcher, excluded=output_exclusion(output_name), on_skip=skipped
    ):
        if is_dir:
            entries.append((path, True))
            continue
        relative = "/" + path.relative_to(root).as_posix()
        content, status = read_entry(root, path, max_file_bytes)
        if status != "included":
            skipped(relative, status)
        if content is not None:
            entries.append((path, False))
            files.append((relative, content))
    log(f"Collected {len(files)} file(s).")
    structure = render_structure(root, entries)
    log("Writing output...")
    written = write_output(structure, files, output_name, parts=parts)
    log(f"Done. Wrote {len(written)} file(s).")
    return written
