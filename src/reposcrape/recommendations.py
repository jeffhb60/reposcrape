"""Local, explainable lexical recommendations; no source leaves the machine."""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from threading import Event

from reposcrape.discovery import discover
from reposcrape.export_plan import _block, check_cancel, json_header
from reposcrape.file_reader import read_entry
from reposcrape.ignore_loader import IgnoreMatcher
from reposcrape.output_writer import (
    _part1_header,
    is_export_prefix,
    normalize_output_path,
    output_exclusion,
)
from reposcrape.profiles import ContextProfile
from reposcrape.safety import DEFAULT_MAX_FILE_BYTES
from reposcrape.selection.scope import ExportSelection
from reposcrape.tokenization import BYTES_PER_ESTIMATED_TOKEN, estimate_tokens

MAX_QUERY_CHARS = 2048
MAX_QUERY_TERMS = 64
DEFAULT_RECOMMEND_BUDGET = 8000
_STOP_WORDS = frozenset(
    "a an and are as at be by can do for from how i in is it of on or should that "
    "the this to we what when where which why will with would you your "
    "please help need want".split()
)
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_WORD = re.compile(r"[^\W_]+")


def words(text: str) -> Iterator[str]:
    """Split words, snake_case and typical camelCase/PascalCase identifiers."""
    for match in _WORD.finditer(_CAMEL.sub(" ", text)):
        word = match.group().casefold()
        # A small English plural heuristic, not a linguistic stemmer.
        if len(word) > 4 and word.endswith("ies"):
            word = word[:-3] + "y"
        elif len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is", "es")):
            word = word[:-1]
        elif word.endswith(("ches", "shes", "xes", "zes", "sses")) and len(word) > 4:
            word = word[:-2]
        # Common -e nouns (files, modules, sources) retain the final e.
        elif len(word) > 4 and word.endswith("es"):
            word = word[:-1]
        yield word


def query_terms(query: str) -> tuple[str, ...]:
    if not isinstance(query, str) or len(query) > MAX_QUERY_CHARS:
        raise ValueError(f"Task must be text of at most {MAX_QUERY_CHARS} characters")
    terms = tuple(sorted(set(words(query)) - _STOP_WORDS))
    if not terms or len(terms) > MAX_QUERY_TERMS:
        raise ValueError(f"Task must contain 1–{MAX_QUERY_TERMS} meaningful terms")
    return terms


@dataclass(frozen=True, slots=True)
class Recommendation:
    path: str
    score: int
    filename_matches: tuple[str, ...]
    path_matches: tuple[str, ...]
    content_matches: tuple[str, ...]
    block_bytes: int
    exact_stem: bool = False
    selected: bool = False

    @property
    def block_tokens(self) -> int:
        return estimate_tokens(self.block_bytes)

    @property
    def reason(self) -> str:
        matches = (
            ("filename", self.filename_matches),
            ("path", self.path_matches),
            ("content", self.content_matches),
        )
        reason = "; ".join(f"{label}: {', '.join(terms)}" for label, terms in matches if terms)
        return reason + ("; exact filename stem" if self.exact_stem else "")


@dataclass(frozen=True, slots=True)
class RecommendationPlan:
    terms: tuple[str, ...]
    token_budget: int
    estimated_tokens: int
    output_format: str
    max_file_bytes: int
    candidates: tuple[Recommendation, ...]
    screened_files: int
    skipped: dict[str, int]

    @property
    def selected_paths(self) -> tuple[str, ...]:
        return tuple(item.path for item in self.candidates if item.selected)

    def to_profile(self, *, manifest: bool = False) -> ContextProfile:
        """Freeze an explicit, single-part estimated-budget selection."""
        if not self.selected_paths:
            raise ValueError("No recommendations fit the budget; no profile was saved")
        return ContextProfile(
            include_files=self.selected_paths,
            max_file_bytes=self.max_file_bytes,
            max_total_tokens=self.token_budget,
            output_format=self.output_format,
            manifest=manifest,
        )

    def report(self) -> dict:
        """Metadata only: no source snippets, absolute root, or raw task text."""
        return {
            "schema": "reposcrape-recommendations-v1",
            "method": "weighted-lexical-v1",
            "budget_method": "single-part ceil(utf8_bytes/4), conservative tree overhead",
            "terms": list(self.terms),
            "token_budget": self.token_budget,
            "estimated_tokens": self.estimated_tokens,
            "output_format": self.output_format,
            "screened_files": self.screened_files,
            "skipped": dict(sorted(self.skipped.items())),
            "selected_paths": list(self.selected_paths),
            "candidates": [
                {**asdict(item), "block_tokens": item.block_tokens, "reason": item.reason}
                for item in self.candidates
            ],
        }


def _score(path: str, content: str, terms: set[str], output_format: str) -> Recommendation | None:
    name = path.rsplit("/", 1)[-1]
    filename = terms.intersection(words(name))
    stem_words = set(words(Path(name).stem))
    exact_stem = bool(stem_words and stem_words <= terms)
    directories = terms.intersection(words(path.rpartition("/")[0]))
    counts: Counter[str] = Counter()
    for word in words(content):
        if word in terms and counts[word] < 3:
            counts[word] += 1
    matched = filename | directories | counts.keys()
    if not matched:
        return None
    # Distinct matches matter more than repetition; filenames outweigh prose.
    score = (
        12 * len(filename)
        + 6 * len(directories)
        + 4 * len(matched)
        + sum(counts.values())
        + 8 * exact_stem
    )
    return Recommendation(
        path,
        score,
        tuple(sorted(filename)),
        tuple(sorted(directories)),
        tuple(sorted(counts)),
        len(_block(path, content, "included", output_format)),
        exact_stem=exact_stem,
    )


def _serialized_tree_bytes(text: str, output_format: str) -> int:
    if output_format == "json":
        return len(json.dumps(text, ensure_ascii=False).encode()) - 2
    return len(text.encode())


def _tree_additions(path: str, existing: set[str], output_format: str) -> dict[str, int]:
    """Conservative tree width: every ancestor uses the longer Unicode guide."""
    parts = path[1:].split("/")
    result = {}
    for index, name in enumerate(parts):
        prefix = "/" + "/".join(parts[: index + 1])
        if prefix not in existing:
            line = "\n" + "│   " * index + "├── " + name
            if index < len(parts) - 1:
                line += "/"
            result[prefix] = _serialized_tree_bytes(line, output_format)
    return result


def _pack(
    root: Path,
    candidates: list[Recommendation],
    budget: int,
    output_format: str,
    checkpoint: Callable[[], None],
) -> tuple[tuple[Recommendation, ...], int]:
    """Greedy rank-first selection, with a conservative single-part byte bound."""
    structure = root.name + "/"
    if output_format == "json":
        used = len((json_header(structure, 1, 1) + "]}\n").encode())
    else:
        used = len(_part1_header(structure).encode())
    limit = budget * BYTES_PER_ESTIMATED_TOKEN
    tree: set[str] = set()
    ranked = []
    for item in sorted(
        candidates, key=lambda row: (-row.score, row.block_bytes, row.path.casefold(), row.path)
    ):
        checkpoint()
        additions = _tree_additions(item.path, tree, output_format)
        size = item.block_bytes + sum(additions.values())
        if output_format == "json":
            size += 1  # Reserve a comma even for the first block.
        if used + size <= limit:
            used += size
            tree.update(additions)
            item = replace(item, selected=True)
        ranked.append(item)
    return tuple(ranked), estimate_tokens(used) if tree else 0


def recommend_context(
    repo_root: str | Path,
    output_name: str | Path,
    query: str,
    token_budget: int = DEFAULT_RECOMMEND_BUDGET,
    *,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    output_format: str = "text",
    include_files: Iterable[str] | None = None,
    include_dirs: Iterable[str] | None = None,
    cancel_event: Event | None = None,
    progress: Callable[[str], None] | None = None,
) -> RecommendationPlan:
    """Read each eligible file once, retaining only scores and metadata.

    Does not write any repository files or invoke a model. An empty result is
    meaningful, never a request to fall back to a full repository export.
    """
    terms = query_terms(query)
    if type(token_budget) is not int or token_budget < 1:
        raise ValueError("Recommendation budget must be a positive integer")
    settings = ContextProfile(
        max_file_bytes=max_file_bytes,
        output_format=output_format,
        include_files=include_files,
        include_dirs=include_dirs,
    )
    scope = ExportSelection.create(settings.include_files, settings.include_dirs)
    root = Path(repo_root).expanduser().resolve()
    if not root.is_dir():
        raise ValueError("Repository root is not a valid directory")
    if not str(output_name).strip():
        raise ValueError("Output filename is required for exclusions")
    output = normalize_output_path(output_name, output_format)
    skipped: Counter[str] = Counter()
    candidates: list[Recommendation] = []
    screened = 0
    term_set = set(terms)

    def checkpoint() -> None:
        check_cancel(cancel_event)

    def skip(_path: str, reason: str) -> None:
        skipped[reason] += 1

    checkpoint()
    for path, is_dir in discover(
        root,
        IgnoreMatcher(root),
        excluded=output_exclusion(output),
        on_skip=skip,
        checkpoint=checkpoint,
    ):
        if is_dir:
            continue
        checkpoint()
        relative = "/" + path.relative_to(root).as_posix()
        if scope is not None and not scope.matches(relative):
            skip(relative, "not_selected")
            continue
        try:
            # Recommendation paths must be reusable as exact export selectors.
            ExportSelection.create([relative], None)
        except ValueError:
            skip(relative, "unsupported_path")
            continue
        content, status = read_entry(root, path, max_file_bytes)
        screened += 1
        if screened % 100 == 0 and progress:
            progress(f"Screened {screened:,} files")
        if status != "included" or content is None:
            skip(relative, status)
            continue
        if is_export_prefix(content[:256].encode()):
            skip(relative, "prior_export")
            continue
        candidate = _score(relative, content, term_set, output_format)
        if candidate is not None:
            candidates.append(candidate)
        else:
            skip(relative, "no_match")
    ranked, estimated = _pack(root, candidates, token_budget, output_format, checkpoint)
    checkpoint()
    return RecommendationPlan(
        terms,
        token_budget,
        estimated,
        output_format,
        max_file_bytes,
        ranked,
        screened,
        dict(skipped),
    )
