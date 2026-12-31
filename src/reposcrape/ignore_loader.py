"""Git-style root/nested rules plus RepoScrape-specific root overrides.

Git rules use POSIX patterns and escaped syntax. Legacy Windows separator
patterns are accepted when they have a trailing backslash or a backslash
before an ordinary character. Docker and RepoScrape rules are interpreted
using the same matcher, not Docker's exact matching semantics.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from reposcrape.safety import DEFAULT_MAX_FILE_BYTES, safe_regular_file

IGNORE_FILES = (".gitignore", ".dockerignore", ".repoignore")


@dataclass(frozen=True)
class _Rule:
    regex: re.Pattern[str]
    dir_only: bool
    negated: bool


def _glob_to_regex(pattern: str) -> str:
    out = []
    i = 0
    while i < len(pattern):
        ch = pattern[i]
        if ch == "\\" and i + 1 < len(pattern):
            i += 1
            out.append(re.escape(pattern[i]))
        elif ch == "*":
            if pattern[i : i + 2] == "**":
                if pattern[i + 2 : i + 3] == "/":
                    out.append("(?:.*/)?")
                    i += 2
                else:
                    out.append(".*")
                    i += 1
            else:
                out.append("[^/]*")
        elif ch == "?":
            out.append("[^/]")
        elif ch == "[":
            end = pattern.find("]", i + 1)
            if end > i + 1:
                chars = pattern[i + 1 : end]
                if chars.startswith("!"):
                    chars = "^" + chars[1:]
                elif chars.startswith("^"):
                    chars = "\\" + chars
                candidate = "(?!/)[" + chars + "]"
                try:
                    re.compile(candidate)
                except re.error:
                    out.append(re.escape(ch))
                else:
                    out.append(candidate)
                    i = end
            else:
                out.append(re.escape(ch))
        else:
            out.append(re.escape(ch))
        i += 1
    return "".join(out)


def _compile_rule(line: str) -> _Rule | None:
    # A backslash before a trailing space makes that space significant.
    line = re.sub(r"(?<!\\) +$", "", line)
    if not line or line.startswith("#"):
        return None
    negated = line.startswith("!")
    if negated:
        line = line[1:]
    # Preserve the original documented Windows-style paths while supporting
    # escaped leading !/# and escaped glob characters in POSIX-style rules.
    if line.endswith("\\") or re.search(r"\\[A-Za-z0-9_.]", line):
        line = line.replace("\\", "/")
    dir_only = line.endswith("/")
    line = line.rstrip("/")
    anchored = line.startswith("/")
    line = line.lstrip("/")
    if not line:
        return None
    anchored = anchored or ("/" in line and not line.startswith("**/"))
    prefix = "^" if anchored else "(?:^|/)"
    return _Rule(re.compile(prefix + _glob_to_regex(line) + "$"), dir_only, negated)


class IgnoreMatcher:
    """Nested .gitignore rules, then root .dockerignore and .repoignore overrides."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).expanduser().resolve()
        self._git_cache: dict[Path, list[_Rule]] = {}
        self._overrides = [
            rule for filename in IGNORE_FILES[1:] for rule in self._load(self.root / filename)
        ]

    def _load(self, path: Path) -> list[_Rule]:
        if not path.exists() and not path.is_symlink():
            return []
        if not safe_regular_file(self.root, path):
            raise ValueError(f"Unsafe ignore file: {path.relative_to(self.root).as_posix()}")
        try:
            with path.open("rb") as stream:
                raw = stream.read(DEFAULT_MAX_FILE_BYTES + 1)
            if len(raw) > DEFAULT_MAX_FILE_BYTES:
                raise ValueError(
                    f"Ignore file exceeds 1 MiB: {path.relative_to(self.root).as_posix()}"
                )
            return [
                rule
                for line in raw.decode("utf-8-sig").splitlines()
                if (rule := _compile_rule(line)) is not None
            ]
        except (OSError, UnicodeError) as exc:
            raise ValueError(
                f"Cannot read ignore file: {path.relative_to(self.root).as_posix()}"
            ) from exc

    def _git_rules(self, directory: Path) -> list[_Rule]:
        if directory not in self._git_cache:
            self._git_cache[directory] = self._load(directory / ".gitignore")
        return self._git_cache[directory]

    def should_ignore(self, path: str | Path) -> bool:
        candidate = Path(path)
        if not candidate.is_absolute():
            candidate = self.root / candidate
        try:
            relative = candidate.relative_to(self.root)
        except ValueError:
            return False
        if not relative.parts or ".." in relative.parts:
            return False
        # Evaluate each ancestor first. As in Git, a pruned directory cannot
        # have descendants restored unless the directory itself is restored.
        for depth in range(1, len(relative.parts) + 1):
            part = Path(*relative.parts[:depth])
            is_dir = depth < len(relative.parts) or candidate.is_dir()
            ignored = False
            for level in range(depth):
                directory = self.root.joinpath(*relative.parts[:level])
                scoped = Path(*relative.parts[level:depth]).as_posix()
                for rule in self._git_rules(directory):
                    if (not rule.dir_only or is_dir) and rule.regex.search(scoped):
                        ignored = not rule.negated
            for rule in self._overrides:
                if (not rule.dir_only or is_dir) and rule.regex.search(part.as_posix()):
                    ignored = not rule.negated
            if ignored:
                return True
        return False
