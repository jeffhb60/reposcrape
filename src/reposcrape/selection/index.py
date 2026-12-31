"""Build a metadata-only index using the existing safe traversal."""

from collections.abc import Callable
from pathlib import Path

from reposcrape.discovery import discover
from reposcrape.ignore_loader import IgnoreMatcher
from reposcrape.safety import DEFAULT_MAX_FILE_BYTES, safe_regular_file
from reposcrape.selection.models import FileMetadata


def build_index(
    root: str | Path,
    *,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    excluded: Callable[[Path], bool] | None = None,
    on_skip: Callable[[str, str], None] | None = None,
    checkpoint: Callable[[], None] = lambda: None,
) -> tuple[FileMetadata, ...]:
    """Catalog candidates; content safety must be checked again before export."""
    root = Path(root).expanduser().resolve()
    if not root.is_dir():
        raise ValueError("Repository root is not a valid directory")
    if max_file_bytes < 1:
        raise ValueError("max_file_bytes must be positive")
    files = []
    for path, is_dir in discover(
        root, IgnoreMatcher(root), excluded=excluded, on_skip=on_skip, checkpoint=checkpoint
    ):
        checkpoint()
        if is_dir:
            continue
        relative = "/" + path.relative_to(root).as_posix()
        reason = None
        try:
            if not safe_regular_file(root, path):
                reason = "unsafe_path"
            else:
                info = path.stat()
                if info.st_size > max_file_bytes:
                    reason = "too_large"
        except OSError:
            reason = "unreadable_path"
        if reason:
            if on_skip:
                on_skip(relative, reason)
            continue
        files.append(FileMetadata(relative, info.st_size, info.st_mtime_ns, path.suffix.lower()))
    return tuple(files)
