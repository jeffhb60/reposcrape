"""Walk a repository and read all non-ignored files with binary safety."""

from __future__ import annotations

from pathlib import Path

from reposcrape.ignore_loader import IgnoreMatcher

BINARY_PLACEHOLDER = "[Binary file or unreadable content]"


def _read_text_safe(path: Path) -> str:
    """Read UTF-8 text from *path*, returning BINARY_PLACEHOLDER if unreadable/binary."""
    try:
        text = path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return BINARY_PLACEHOLDER

    if "\x00" in text:
        return BINARY_PLACEHOLDER
    return text


def collect_files(root: str | Path, matcher: IgnoreMatcher) -> list[tuple[str, str]]:
    """Collect (repo_relative_posix_path, content) pairs for all non-ignored files."""
    root_path = Path(root).expanduser().resolve()
    collected: list[tuple[str, str]] = []

    def _walk(directory: Path) -> None:
        try:
            children = list(directory.iterdir())
        except OSError:
            return

        visible = [entry for entry in children if not matcher.should_ignore(entry)]
        visible.sort(key=lambda p: (not p.is_dir(), p.name.lower(), p.name))

        for entry in visible:
            if entry.is_dir():
                _walk(entry)
            elif entry.is_file():
                rel_posix = "/" + entry.relative_to(root_path).as_posix()
                collected.append((rel_posix, _read_text_safe(entry)))

    _walk(root_path)
    return collected
