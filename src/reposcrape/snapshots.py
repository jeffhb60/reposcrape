"""Versioned, metadata-only export baselines and incremental context comparisons."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

from reposcrape.safety import is_link
from reposcrape.selection.scope import ExportSelection

SCHEMA = "reposcrape-snapshot-v1"
SUFFIX = ".reposcrape-snapshot.json"
MAX_SNAPSHOT_BYTES = 16 * 1024 * 1024
_STATUSES = {"included", "binary", "unreadable"}
_HEX = re.compile(r"[0-9a-f]{64}")


def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _json(data: object) -> str:
    return json.dumps(data, ensure_ascii=True, sort_keys=True, separators=(",", ":"))


def _unique(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate snapshot field")
        result[key] = value
    return result


def _identifier(value: object) -> bool:
    return isinstance(value, str) and _HEX.fullmatch(value) is not None


def _path(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        selection = ExportSelection.create([value], None)
        return selection is not None and value in selection.files
    except ValueError:
        return False


def scope_key(selection: ExportSelection | None) -> dict | None:
    if selection is None:
        return None
    return {"files": sorted(selection.files), "directories": sorted(selection.directories)}


def snapshot_path(value: str | Path) -> Path:
    path = Path(value).expanduser()
    if not path.name.casefold().endswith(SUFFIX):
        raise ValueError(f"Snapshot filename must end in {SUFFIX}")
    return path


def validate_new_snapshot(path: Path) -> None:
    if os.path.lexists(path):
        raise ValueError(f"Snapshot already exists: {path.name}; choose a new filename")


@dataclass(frozen=True)
class Snapshot:
    root_id: str
    scope: dict | None
    files: dict[str, dict[str, str]]
    outputs: tuple[str, ...]

    @classmethod
    def create(
        cls,
        root: Path,
        selection: ExportSelection | None,
        files: dict[str, dict[str, str]],
        outputs: set[str],
    ) -> Snapshot:
        result = cls(
            digest(os.path.normcase(str(root.resolve()))),
            scope_key(selection),
            files,
            tuple(sorted(outputs)),
        )
        result.validate()
        return result

    def payload(self) -> dict:
        return {
            "schema": SCHEMA,
            "root_id": self.root_id,
            "scope": self.scope,
            "files": self.files,
            "outputs": list(self.outputs),
        }

    @property
    def id(self) -> str:
        return digest(_json(self.payload()))

    def validate(self) -> None:
        if not _identifier(self.root_id):
            raise ValueError("Invalid snapshot repository identifier")
        selection = None
        if self.scope is not None:
            if (
                not isinstance(self.scope, dict)
                or set(self.scope) != {"files", "directories"}
                or not all(isinstance(value, list) for value in self.scope.values())
                or not all(isinstance(path, str) for paths in self.scope.values() for path in paths)
            ):
                raise ValueError("Invalid snapshot scope")
            selection = ExportSelection.create(self.scope["files"], self.scope["directories"])
            if scope_key(selection) != self.scope:
                raise ValueError("Noncanonical snapshot scope")
        if not isinstance(self.files, dict):
            raise ValueError("Invalid snapshot records")
        for path, record in self.files.items():
            if (
                not _path(path)
                or (selection is not None and not selection.matches(path))
                or not isinstance(record, dict)
                or set(record) != {"sha256", "status"}
                or not _identifier(record["sha256"])
                or not isinstance(record["status"], str)
                or record["status"] not in _STATUSES
            ):
                raise ValueError("Invalid snapshot file record")
        if (
            not all(_path(path) for path in self.outputs)
            or tuple(sorted(set(self.outputs))) != self.outputs
        ):
            raise ValueError("Invalid snapshot output history")

    def serialize(self) -> str:
        content = _json({**self.payload(), "snapshot_id": self.id}) + "\n"
        if len(content.encode("utf-8")) > MAX_SNAPSHOT_BYTES:
            raise ValueError("Snapshot exceeds the 16 MiB metadata limit")
        return content


def load_snapshot(path: Path, root: Path, selection: ExportSelection | None) -> Snapshot:
    if is_link(path) or not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError("Snapshot must be a regular file, not a link")
    with path.open("rb") as stream:
        raw = stream.read(MAX_SNAPSHOT_BYTES + 1)
    if len(raw) > MAX_SNAPSHOT_BYTES:
        raise ValueError("Snapshot exceeds the 16 MiB metadata limit")
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    except (UnicodeError, RecursionError, ValueError) as exc:
        raise ValueError("Invalid snapshot JSON") from exc
    if (
        not isinstance(data, dict)
        or set(data) != {"schema", "root_id", "scope", "files", "outputs", "snapshot_id"}
        or data["schema"] != SCHEMA
        or not isinstance(data["outputs"], list)
    ):
        raise ValueError("Unsupported or invalid snapshot schema")
    baseline = Snapshot(data["root_id"], data["scope"], data["files"], tuple(data["outputs"]))
    baseline.validate()
    if baseline.id != data["snapshot_id"]:
        raise ValueError("Snapshot integrity check failed")
    if baseline.root_id != digest(os.path.normcase(str(root.resolve()))):
        raise ValueError("Snapshot belongs to a different repository location")
    if baseline.scope != scope_key(selection):
        raise ValueError("Snapshot selection scope does not match; use the same selectors")
    return baseline


def write_snapshot(stream: TextIO, content: str) -> None:
    stream.write(content)


def delta_metadata(baseline: Snapshot, successor: Snapshot, records: list[dict]) -> dict:
    """Describe differences in exported state, not an authoritative Git diff."""
    skipped = {r["path"]: r["reason"] for r in records if r["status"] == "skipped"}
    removed = []
    unavailable = []
    for path in sorted(baseline.files.keys() - successor.files.keys()):
        candidate = path
        reason = None
        while candidate:
            reason = skipped.get(candidate)
            if reason is not None and reason != "not_found_or_excluded":
                break
            candidate = (candidate.rpartition("/")[0] or "/") if candidate != "/" else ""
        if reason is not None and reason != "not_found_or_excluded":
            unavailable.append({"path": path, "reason": reason})
        else:
            removed.append({"path": path, "reason": "not_discovered"})
    unchanged = sum(baseline.files.get(path) == record for path, record in successor.files.items())
    added = len(successor.files.keys() - baseline.files.keys())
    return {
        "schema": "reposcrape-delta-v1",
        "baseline_id": baseline.id,
        "snapshot_id": successor.id,
        "added": added,
        "modified": len(successor.files) - added - unchanged,
        "unchanged": unchanged,
        "removed": removed,
        "unavailable": unavailable,
    }
