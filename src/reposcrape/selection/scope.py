"""Explicit repo-relative allowlists for API, CLI and desktop exports."""

from collections.abc import Iterable
from dataclasses import dataclass


def _canonical(path: str, *, directory: bool) -> str:
    """Accept display IDs (/src/a.py) and relative CLI paths (src\\a.py)."""
    if not isinstance(path, str) or not path or "\x00" in path:
        raise ValueError("Selection paths must be nonempty strings")
    # A leading slash is the repository display namespace, never a host path.
    # Do not reinterpret a literal backslash inside an already canonical ID.
    if path.startswith("\\") or (path.startswith("/") and "\\" in path):
        raise ValueError(f"Invalid selection path: {path!r}")
    path = path.replace("\\", "/")
    if directory and path in {".", "/"}:
        return "/"
    if path.startswith("//") or ":" in path:
        raise ValueError(f"Invalid selection path: {path!r}")
    path = path.removeprefix("/")
    if directory:
        path = path.removesuffix("/")
    if any(part in {"", ".", ".."} for part in path.split("/")):
        raise ValueError(f"Invalid selection path: {path!r}")
    return "/" + path


@dataclass(frozen=True)
class ExportSelection:
    files: frozenset[str]
    directories: frozenset[str]

    @classmethod
    def create(
        cls, files: Iterable[str] | None, directories: Iterable[str] | None
    ) -> "ExportSelection | None":
        if files is None and directories is None:
            return None
        if isinstance(files, (str, bytes)) or isinstance(directories, (str, bytes)):
            raise ValueError("Selection must be a collection of paths, not a single string")
        result = cls(
            frozenset(_canonical(path, directory=False) for path in files or ()),
            frozenset(_canonical(path, directory=True) for path in directories or ()),
        )
        if not result.files and not result.directories:
            raise ValueError("No files or directories selected")
        return result

    def matches(self, path: str) -> set[str]:
        """Return matching selectors for a discovered file (not a host filesystem path)."""
        matched = {path} if path in self.files else set()
        parent = path.rpartition("/")[0] or "/"
        while True:
            if parent in self.directories:
                matched.add(parent)
            if parent == "/":
                break
            parent = parent.rpartition("/")[0] or "/"
        return matched
