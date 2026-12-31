"""Portable, strictly validated JSON context settings (no source or host paths)."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from tempfile import NamedTemporaryFile

from reposcrape.safety import DEFAULT_MAX_FILE_BYTES, is_link
from reposcrape.selection.scope import ExportSelection
from reposcrape.tokenization import ESTIMATE, validate_tokenizer

PROFILE_SCHEMA = "reposcrape-profile-v1"
PROFILE_SUFFIX = ".reposcrape-profile.json"
MAX_PROFILE_BYTES = 1024 * 1024


@dataclass(frozen=True)
class ContextProfile:
    """Reusable export settings. None for both selectors means explicit full scope."""

    include_files: tuple[str, ...] | None = None
    include_dirs: tuple[str, ...] | None = None
    parts: int = 1
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES
    max_tokens: int | None = None
    max_total_tokens: int | None = None
    manifest: bool = False
    output_format: str = "text"
    oversized: str = "error"
    tokenizer: str = ESTIMATE

    def __post_init__(self) -> None:
        if type(self.parts) is not int or not 1 <= self.parts <= 50:
            raise ValueError("parts must be an integer between 1 and 50")
        if type(self.max_file_bytes) is not int or self.max_file_bytes < 1:
            raise ValueError("max_file_bytes must be a positive integer")
        if self.max_tokens is not None and (
            type(self.max_tokens) is not int or self.max_tokens < 1 or self.parts != 1
        ):
            raise ValueError(
                "max_tokens must be positive and cannot be combined with multiple parts"
            )
        if self.max_total_tokens is not None and (
            type(self.max_total_tokens) is not int or self.max_total_tokens < 1
        ):
            raise ValueError("max_total_tokens must be a positive integer")
        if type(self.manifest) is not bool:
            raise ValueError("manifest must be a boolean")
        if self.output_format not in ("text", "json"):
            raise ValueError("output_format must be text or json")
        if self.oversized not in ("error", "skip", "split"):
            raise ValueError("oversized must be error, skip or split")
        if self.max_tokens is None and self.oversized != "error":
            raise ValueError("oversized skip or split requires max_tokens")
        validate_tokenizer(self.tokenizer)
        try:
            selection = ExportSelection.create(self.include_files, self.include_dirs)
        except TypeError as exc:
            raise ValueError("Selection paths must be collections of strings") from exc
        if selection is not None:
            object.__setattr__(self, "include_files", tuple(sorted(selection.files)))
            object.__setattr__(self, "include_dirs", tuple(sorted(selection.directories)))

    def export_kwargs(self) -> dict:
        """Pass to scrape_repo with a separately chosen repository and output."""
        return asdict(self)

    @property
    def selected(self) -> bool:
        return self.include_files is not None or self.include_dirs is not None


def _profile_path(path: str | Path) -> Path:
    result = Path(path).expanduser()
    if not result.name.casefold().endswith(PROFILE_SUFFIX):
        raise ValueError(f"Profile filename must end with {PROFILE_SUFFIX}")
    return result


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate profile field: {key}")
        result[key] = value
    return result


def load_profile(path: str | Path) -> ContextProfile:
    """Load settings only. Invalid or unknown schemas never fall back to defaults."""
    target = _profile_path(path)
    if is_link(target) or not target.is_file():
        raise ValueError("Profile must be a regular, non-linked file")
    with target.open("rb") as stream:
        raw = stream.read(MAX_PROFILE_BYTES + 1)
    if len(raw) > MAX_PROFILE_BYTES:
        raise ValueError("Profile exceeds the 1 MiB limit")
    try:
        doc = json.loads(raw, object_pairs_hook=_unique_object)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("Profile is not valid JSON") from exc
    expected = {"schema", *(field.name for field in fields(ContextProfile))}
    if not isinstance(doc, dict) or set(doc) != expected or doc["schema"] != PROFILE_SCHEMA:
        raise ValueError("Unsupported profile schema or fields")
    for key in ("include_files", "include_dirs"):
        if doc[key] is not None and not isinstance(doc[key], list):
            raise ValueError(f"{key} must be a JSON array or null")
    del doc["schema"]
    return ContextProfile(**doc)


def save_profile(path: str | Path, profile: ContextProfile, *, overwrite: bool = False) -> Path:
    """Atomically save validated settings without replacing arbitrary files."""
    target = _profile_path(path)
    payload = (
        json.dumps(
            {"schema": PROFILE_SCHEMA, **profile.export_kwargs()}, indent=2, ensure_ascii=False
        )
        + "\n"
    ).encode("utf-8")
    if len(payload) > MAX_PROFILE_BYTES:
        raise ValueError("Profile exceeds the 1 MiB limit")

    def validate_destination() -> None:
        if target.exists() or target.is_symlink():
            if not overwrite:
                raise ValueError("Profile already exists; explicitly authorize replacement")
            load_profile(target)  # Refuse linked, foreign, or malformed files.

    validate_destination()
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with NamedTemporaryFile("wb", dir=target.parent, delete=False) as stream:
            temp = Path(stream.name)
            stream.write(payload)
        validate_destination()
        os.replace(temp, target)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    return target
