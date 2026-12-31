"""Build a Unicode box-drawing tree representation of a repository."""

from __future__ import annotations

from pathlib import Path

from reposcrape.ignore_loader import IgnoreMatcher


def _sorted_entries(directory: Path, matcher: IgnoreMatcher) -> list[Path]:
    """Return non-ignored child entries, directories first, then alphabetically."""
    try:
        children = list(directory.iterdir())
    except OSError:
        return []

    visible = [entry for entry in children if not matcher.should_ignore(entry)]
    visible.sort(key=lambda p: (not p.is_dir(), p.name.lower(), p.name))
    return visible


def build_structure(root: str | Path, matcher: IgnoreMatcher) -> str:
    """Walk *root* (skipping ignored entries) and render a Unicode tree string."""
    root_path = Path(root).expanduser().resolve()
    lines: list[str] = [f"{root_path.name}/"]

    def _walk(directory: Path, prefix: str) -> None:
        entries = _sorted_entries(directory, matcher)
        last_index = len(entries) - 1

        for idx, entry in enumerate(entries):
            is_last = idx == last_index
            connector = "└── " if is_last else "├── "
            display_name = f"{entry.name}/" if entry.is_dir() else entry.name
            lines.append(f"{prefix}{connector}{display_name}")

            if entry.is_dir():
                extension = "    " if is_last else "│   "
                _walk(entry, prefix + extension)

    _walk(root_path, "")
    return "\n".join(lines)
