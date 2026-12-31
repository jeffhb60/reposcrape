"""Parse and match .gitignore, .dockerignore, and .repoignore rules."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

IGNORE_FILES: tuple[str, ...] = (".gitignore", ".dockerignore", ".repoignore")


@dataclass(frozen=True)
class _Rule:
    raw: str
    regex: re.Pattern[str]
    dir_only: bool
    negated: bool


def _glob_to_regex(pattern: str) -> str:
    """Convert a normalized POSIX glob pattern into a regex body."""
    out: list[str] = []
    i = 0
    n = len(pattern)
    while i < n:
        ch = pattern[i]
        if ch == "*":
            if i + 1 < n and pattern[i + 1] == "*":
                # Handle **/ , /** , and bare **
                if i + 2 < n and pattern[i + 2] == "/":
                    out.append("(?:.*/)?")
                    i += 3
                else:
                    out.append(".*")
                    i += 2
            else:
                out.append("[^/]*")
                i += 1
        elif ch == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(ch))
            i += 1
    return "".join(out)


def _compile_rule(line: str) -> _Rule | None:
    """Compile one ignore-file line into a _Rule, or None if blank/comment."""
    stripped = line.strip()
    if not stripped or stripped.startswith("#"):
        return None

    negated = False
    if stripped.startswith("!"):
        negated = True
        stripped = stripped[1:]
        if not stripped:
            return None

    # Normalize Windows backslashes to POSIX separators
    normalized = stripped.replace("\\", "/")

    dir_only = normalized.endswith("/")
    if dir_only:
        normalized = normalized.rstrip("/")
        if not normalized:
            return None

    anchored = normalized.startswith("/")
    if anchored:
        normalized = normalized.lstrip("/")
        if not normalized:
            return None

    # Patterns containing an internal slash (e.g. "a/b") are anchored to root,
    # unless they start with "**/" which already matches at any depth.
    if "/" in normalized and not normalized.startswith("**/"):
        anchored = True

    body = _glob_to_regex(normalized)
    prefix = "^" if anchored else "(?:^|/)"
    # Match either the path itself or anything nested beneath it
    full_pattern = f"{prefix}{body}(?:/.*)?$"

    return _Rule(
        raw=line,
        regex=re.compile(full_pattern),
        dir_only=dir_only,
        negated=negated,
    )


class IgnoreMatcher:
    """Loads .gitignore, .dockerignore, and .repoignore from a repository root."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).expanduser().resolve()
        self._rules: list[_Rule] = []
        self._load_all()

    def _load_all(self) -> None:
        for filename in IGNORE_FILES:
            ignore_path = self.root / filename
            if not ignore_path.is_file():
                continue
            try:
                text = ignore_path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for line in text.splitlines():
                rule = _compile_rule(line)
                if rule is not None:
                    self._rules.append(rule)

    def should_ignore(self, path: str | Path) -> bool:
        """Return True if *path* should be ignored according to loaded rules."""
        candidate = Path(path)
        if not candidate.is_absolute():
            candidate = self.root / candidate
        resolved = candidate.resolve()

        try:
            rel_path = resolved.relative_to(self.root)
        except ValueError:
            # Paths outside the repo root are never ignored
            return False

        rel_posix = rel_path.as_posix()
        if rel_posix in ("", "."):
            return False

        is_dir = resolved.is_dir()
        ignored = False

        for rule in self._rules:
            if not rule.regex.search(rel_posix):
                continue
            if rule.dir_only and not is_dir:
                # A dir-only rule like "dist/" matches files *inside* dist/
                # (i.e. dist/app.js), but NOT a plain file named "dist".
                if not self._matches_ancestor_dir(rel_posix, rule.regex):
                    continue
            ignored = not rule.negated

        return ignored

    @staticmethod
    def _matches_ancestor_dir(rel_posix: str, regex: re.Pattern[str]) -> bool:
        parts = rel_posix.split("/")
        for i in range(1, len(parts)):
            ancestor = "/".join(parts[:i])
            if regex.search(ancestor):
                return True
        return False
