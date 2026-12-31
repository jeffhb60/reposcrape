"""Opt-in model token counting; the default remains dependency-free."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from importlib import import_module, metadata

ESTIMATE = "estimate"
BYTES_PER_ESTIMATED_TOKEN = 4
# Model tokenizers need a complete serialized part in memory. Bound that mode
# independently of the input-file cap; the default estimator still streams.
MAX_MODEL_PART_BYTES = 32 * 1024 * 1024


def estimate_tokens(size_bytes: int) -> int:
    return (size_bytes + BYTES_PER_ESTIMATED_TOKEN - 1) // BYTES_PER_ESTIMATED_TOKEN


def validate_tokenizer(spec: str) -> None:
    if not isinstance(spec, str) or (
        spec != ESTIMATE and not re.fullmatch(r"(model|encoding):[A-Za-z0-9_.:-]{1,128}", spec)
    ):
        raise ValueError("tokenizer must be estimate, model:<name>, or encoding:<name>")


@dataclass(frozen=True)
class TokenCounter:
    spec: str = ESTIMATE
    encoding: str | None = None
    version: str | None = None
    count_model: Callable[[str], int] | None = None

    @property
    def exact(self) -> bool:
        return self.count_model is not None

    @property
    def label(self) -> str:
        return f"tiktoken:{self.encoding}" if self.exact else "ceil(utf8_bytes/4)"

    def count(self, text: str) -> int:
        if self.count_model is None:
            return estimate_tokens(len(text.encode("utf-8")))
        if len(text.encode("utf-8")) > MAX_MODEL_PART_BYTES:
            raise ValueError("Model token counting exceeds the 32 MiB serialized-part limit")
        return self.count_model(text)

    def description(self) -> dict:
        return {
            "requested": self.spec,
            "method": self.label,
            "encoding": self.encoding,
            "backend_version": self.version,
            "exact_serialized_text": self.exact,
        }


def resolve_counter(spec: str = ESTIMATE) -> TokenCounter:
    """Resolve explicitly requested local tiktoken encoding; never silently downgrade."""
    validate_tokenizer(spec)
    if spec == ESTIMATE:
        return TokenCounter()
    kind, name = spec.split(":", 1)
    try:
        backend = import_module("tiktoken")
    except ImportError as exc:
        raise ValueError(
            "Model token counting requires optional tiktoken; "
            "use uv run --locked --extra model-tokens reposcrape ..."
        ) from exc
    try:
        encoding = (
            backend.encoding_for_model(name) if kind == "model" else backend.get_encoding(name)
        )
    except Exception as exc:
        raise ValueError(f"Cannot load tokenizer {spec!r}: {exc}") from exc
    try:
        version = metadata.version("tiktoken")
    except metadata.PackageNotFoundError:
        version = None
    # Repository source may contain literal special-token strings. Count them
    # as ordinary text, not as control messages.
    return TokenCounter(
        spec, encoding.name, version, lambda text: len(encoding.encode_ordinary(text))
    )
