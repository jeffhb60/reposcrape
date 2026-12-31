"""Public UI-agnostic orchestration API for RepoScrape."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from reposcrape.file_reader import collect_files
from reposcrape.ignore_loader import IgnoreMatcher
from reposcrape.output_writer import write_output
from reposcrape.structure_builder import build_structure


def scrape_repo(
    repo_root: str | Path,
    output_name: str | Path,
    parts: int = 1,
    progress: Callable[[str], None] | None = None,
) -> list[str]:
    """Run the full RepoScrape pipeline and return the list of written file paths."""

    def _log(message: str) -> None:
        if progress is not None:
            progress(message)

    if parts < 1:
        raise ValueError("parts must be >= 1")

    root = Path(repo_root).expanduser().resolve()
    if not root.exists() or not root.is_dir():
        raise ValueError(f"Repository root is not a valid directory: {repo_root}")

    _log(f"Loading ignore rules from {root}...")
    matcher = IgnoreMatcher(root)

    _log("Building repository structure...")
    structure = build_structure(root, matcher)

    _log("Collecting and reading files...")
    files = collect_files(root, matcher)
    _log(f"Collected {len(files)} file(s).")

    _log(f"Writing output ({parts} part{'s' if parts != 1 else ''})...")
    written = write_output(structure, files, output_name, parts=parts)

    _log(f"Done. Wrote {len(written)} file(s).")
    return written
