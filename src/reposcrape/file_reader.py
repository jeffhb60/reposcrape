"""Read permitted UTF-8 source files with bounded reads."""

from __future__ import annotations

from pathlib import Path

from reposcrape.discovery import discover
from reposcrape.ignore_loader import IgnoreMatcher
from reposcrape.safety import DEFAULT_MAX_FILE_BYTES, contains_secret, safe_regular_file

BINARY_PLACEHOLDER = "[Binary file or unreadable content]"


def read_entry(root: Path, path: Path, max_file_bytes: int) -> tuple[str | None, str]:
    """Return content and a status; never read more than the configured limit + 1."""
    if not safe_regular_file(root, path):
        return None, "unsafe_path"
    try:
        if path.stat().st_size > max_file_bytes:
            return None, "too_large"
        with path.open("rb") as stream:
            data = stream.read(max_file_bytes + 1)
        if len(data) > max_file_bytes:
            return None, "too_large"
    except OSError:
        return BINARY_PLACEHOLDER, "unreadable"
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return BINARY_PLACEHOLDER, "binary"
    if "\x00" in text:
        return BINARY_PLACEHOLDER, "binary"
    if contains_secret(text):
        return None, "sensitive_content"
    return text.replace("\r\n", "\n").replace("\r", "\n"), "included"


def collect_files(
    root: str | Path, matcher: IgnoreMatcher, *, max_file_bytes: int = DEFAULT_MAX_FILE_BYTES
) -> list[tuple[str, str]]:
    """Compatibility API returning permitted files as in-memory pairs."""
    root_path = Path(root).expanduser().resolve()
    collected = []
    for path, is_dir in discover(root_path, matcher):
        if not is_dir:
            content, _ = read_entry(root_path, path, max_file_bytes)
            if content is not None:
                collected.append(("/" + path.relative_to(root_path).as_posix(), content))
    return collected
