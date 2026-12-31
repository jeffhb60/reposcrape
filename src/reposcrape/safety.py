"""Local export safeguards; heuristic secret detection is not a security guarantee."""

from __future__ import annotations

import re
import stat
from pathlib import Path

DEFAULT_MAX_FILE_BYTES = 1024 * 1024
GENERATED_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "venv",
        "__pycache__",
        ".pytest_cache",
        ".ruff_cache",
        ".mypy_cache",
        "node_modules",
        ".idea",
        "build",
        "dist",
        ".reposcrape",
        "htmlcov",
    }
)
SENSITIVE_NAMES = frozenset(
    {
        "credentials",
        "credentials.json",
        "credentials.toml",
        "secrets.json",
        "secrets.toml",
        "secrets.yml",
        "secrets.yaml",
        "secrets.py",
        "id_rsa",
        "id_ed25519",
        "id_ecdsa",
        "id_dsa",
        ".netrc",
        ".npmrc",
        ".pypirc",
        ".git-credentials",
        ".aws",
        ".ssh",
        ".gnupg",
        ".kube",
        ".azure",
        ".envrc",
        "service-account.json",
    }
)
SENSITIVE_SUFFIXES = (".pem", ".key", ".pfx", ".p12", ".keystore")
_SECRET_PATTERNS = (
    re.compile(r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----"),
    re.compile(
        r"(?i)\b(?:https?|postgres(?:ql)?|mysql|redis|mongodb(?:\+srv)?)://"
        r"[^\s/:@]+:[^\s/@]+@"
    ),
    re.compile(r"(?i)\bbearer[ \t]+[A-Za-z0-9._~-]{20,}"),
    re.compile(
        r"(?i)[\"'](?:[\w.-]*[_-])?(?:api[_-]?key|access[_-]?token|"
        r"auth[_-]?token|client[_-]?secret|password|passwd|"
        r"secret[_-]?key|secret[_-]?access[_-]?key|token)"
        r"[\"']\s*:\s*[\"']([^\"'\r\n]{6,})[\"']"
    ),
    re.compile(
        r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
        r"sk-(?:proj-)?[A-Za-z0-9_-]{20,}|AKIA[A-Z0-9]{16}|"
        r"xox[baprs]-[A-Za-z0-9-]{15,})\b"
    ),
    re.compile(
        r"(?im)^\s*(?:export\s+)?[\"']?"
        r"(?:[\w.-]*[_-])?(?:api[_-]?key|access[_-]?token|auth[_-]?token|"
        r"client[_-]?secret|password|passwd|secret[_-]?key|token)"
        r"[\"']?\s*[:=]\s*[\"']([^\"'\r\n]{6,})[\"']"
    ),
    re.compile(
        r"(?im)^\s*(?:export\s+)?"
        r"(?:[\w.-]*[_-])?(?:api[_-]?key|access[_-]?token|auth[_-]?token|"
        r"client[_-]?secret|password|passwd|secret[_-]?key|token)"
        r"\s*=\s*([A-Za-z0-9_./+=@-]{12,})\s*$"
    ),
)


def contains_secret(text: str) -> bool:
    """Flag known credential shapes and likely literal assignments."""
    for pattern in _SECRET_PATTERNS:
        for match in pattern.finditer(text):
            if not match.groups():
                return True
            value = match.group(1).strip().lower()
            if not value.startswith(
                ("$", "<", "your_", "your-", "example", "placeholder")
            ) and value not in {"changeme", "change_me", "redacted", "password", "none"}:
                return True
    return False


def is_link(path: Path) -> bool:
    """Symlinks and Windows junctions/reparse points are not traversed."""
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    )


def safe_regular_file(root: Path, path: Path) -> bool:
    """Reject links, special files, and any resolved path outside root."""
    try:
        if not path.is_relative_to(root):
            return False
        for parent in (path, *path.parents):
            if parent == root:
                break
            if is_link(parent):
                return False
        return path.resolve().is_relative_to(root) and stat.S_ISREG(path.lstat().st_mode)
    except (OSError, RuntimeError):
        return False


def default_exclusion(path: Path, is_dir: bool) -> str | None:
    name = path.name.casefold()
    if name in GENERATED_DIRS or name.endswith(
        (".egg-info", ".reposcrape-profile.json", ".reposcrape-snapshot.json")
    ):
        return "default_exclusion"
    if name == ".env" or name.startswith(".env.") or name in SENSITIVE_NAMES:
        return "sensitive_path"
    if name.endswith(SENSITIVE_SUFFIXES):
        return "sensitive_path"
    if not is_dir and (name.endswith((".pyc", ".pyo")) or name.startswith(".coverage")):
        return "default_exclusion"
    return None
