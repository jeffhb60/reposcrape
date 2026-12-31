"""Render a Unicode tree from the shared discovery inventory."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path

from reposcrape.discovery import discover
from reposcrape.ignore_loader import IgnoreMatcher


def render_structure(root: Path, entries: Iterable[tuple[Path, bool]]) -> str:
    children: dict[Path, list[tuple[Path, bool]]] = defaultdict(list)
    for path, is_dir in entries:
        children[path.parent].append((path, is_dir))
    lines = [f"{root.name}/"]

    def walk(directory: Path, prefix: str) -> None:
        items = children[directory]
        for idx, (path, is_dir) in enumerate(items):
            last = idx == len(items) - 1
            lines.append(
                prefix + ("└── " if last else "├── ") + path.name + ("/" if is_dir else "")
            )
            if is_dir:
                walk(path, prefix + ("    " if last else "│   "))

    walk(root, "")
    return "\n".join(lines)


def build_structure(root: str | Path, matcher: IgnoreMatcher) -> str:
    root_path = Path(root).expanduser().resolve()
    return render_structure(root_path, discover(root_path, matcher))
