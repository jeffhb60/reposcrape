"""Immutable metadata for repository selection."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class FileMetadata:
    path: str
    size_bytes: int
    modified_ns: int
    extension: str

    @property
    def estimated_tokens(self) -> int:
        return (self.size_bytes + 3) // 4


@dataclass(frozen=True, slots=True)
class SelectionStats:
    total_files: int
    selected_files: int
    total_bytes: int
    selected_bytes: int
    estimated_tokens: int

    @property
    def reduction(self) -> float:
        return 1 - self.selected_bytes / self.total_bytes if self.total_bytes else 0.0
