"""Pure metadata filters; filtering never changes selection state."""

from collections.abc import Iterable

from reposcrape.selection.models import FileMetadata


def filter_files(
    files: Iterable[FileMetadata],
    *,
    query: str = "",
    extensions: Iterable[str] | None = None,
    min_bytes: int = 0,
    max_bytes: int | None = None,
) -> tuple[FileMetadata, ...]:
    if min_bytes < 0 or (max_bytes is not None and max_bytes < min_bytes):
        raise ValueError("Invalid size range")
    allowed = (
        {"." + ext.lstrip(".").casefold() if ext else "" for ext in extensions}
        if extensions is not None
        else None
    )
    query = query.casefold()
    return tuple(
        file
        for file in files
        if query in file.path.casefold()
        and (allowed is None or file.extension in allowed)
        and file.size_bytes >= min_bytes
        and (max_bytes is None or file.size_bytes <= max_bytes)
    )
