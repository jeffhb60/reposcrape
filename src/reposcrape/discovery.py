"""Shared deterministic, safe repository discovery."""

from __future__ import annotations

import stat
from collections.abc import Callable, Iterator
from pathlib import Path

from reposcrape.ignore_loader import IgnoreMatcher
from reposcrape.safety import default_exclusion, is_link

SkipReporter = Callable[[str, str], None]


def discover(
    root: Path,
    matcher: IgnoreMatcher,
    *,
    excluded: Callable[[Path], bool] | None = None,
    on_skip: SkipReporter | None = None,
    checkpoint: Callable[[], None] = lambda: None,
) -> Iterator[tuple[Path, bool]]:
    """Yield visible paths in directories-first order; never descend into links."""

    def skip(path: Path, reason: str) -> None:
        if on_skip:
            on_skip("/" + path.relative_to(root).as_posix(), reason)

    def walk(directory: Path) -> Iterator[tuple[Path, bool]]:
        checkpoint()
        try:
            children = list(directory.iterdir())
        except OSError:
            skip(directory, "unreadable_directory")
            return
        visible = []
        for entry in children:
            checkpoint()
            try:
                info = entry.lstat()
                if is_link(entry) or not entry.resolve().is_relative_to(root):
                    skip(entry, "link")
                    continue
                is_dir = stat.S_ISDIR(info.st_mode)
                if not is_dir and not stat.S_ISREG(info.st_mode):
                    skip(entry, "special_file")
                    continue
            except (OSError, RuntimeError):
                skip(entry, "unreadable_path")
                continue
            reason = default_exclusion(entry, is_dir)
            if reason:
                skip(entry, reason)
            elif excluded and excluded(entry):
                skip(entry, "output")
            elif matcher.should_ignore(entry):
                skip(entry, "ignore_rule")
            else:
                visible.append((entry, is_dir))
        visible.sort(key=lambda item: (not item[1], item[0].name.lower(), item[0].name))
        for entry, is_dir in visible:
            yield entry, is_dir
            if is_dir:
                yield from walk(entry)

    yield from walk(root)
