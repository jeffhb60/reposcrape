"""Selection state restricted to indexed candidate paths."""

from collections.abc import Iterable

from reposcrape.selection.models import FileMetadata, SelectionStats


class SelectionManager:
    def __init__(self, files: Iterable[FileMetadata], *, select_all: bool = True) -> None:
        self._files = {file.path: file for file in files}
        self._selected = set(self._files) if select_all else set()

    @property
    def selected_paths(self) -> tuple[str, ...]:
        return tuple(path for path in self._files if path in self._selected)

    def set_file(self, path: str, selected: bool) -> None:
        if path not in self._files:
            raise KeyError(path)
        if selected:
            self._selected.add(path)
        else:
            self._selected.discard(path)

    def _descendants(self, directory: str) -> set[str]:
        prefix = directory.rstrip("/") + "/"
        return {path for path in self._files if path.startswith(prefix)}

    def set_directory(self, directory: str, selected: bool) -> None:
        paths = self._descendants(directory)
        if selected:
            self._selected.update(paths)
        else:
            self._selected.difference_update(paths)

    def directory_state(self, directory: str) -> str:
        paths = self._descendants(directory)
        count = len(paths & self._selected)
        if not count:
            return "none"
        return "all" if count == len(paths) else "partial"

    def replace(self, paths: Iterable[str]) -> None:
        selected = set(paths)
        if not selected or not selected <= self._files.keys():
            raise ValueError("Recommendations are empty or no longer indexed; rescan first")
        self._selected = selected

    def select_all(self) -> None:
        self._selected = set(self._files)

    def clear(self) -> None:
        self._selected.clear()

    def stats(self) -> SelectionStats:
        selected = [self._files[path] for path in self._selected]
        return SelectionStats(
            len(self._files),
            len(selected),
            sum(file.size_bytes for file in self._files.values()),
            sum(file.size_bytes for file in selected),
            sum(file.estimated_tokens for file in selected),
        )
