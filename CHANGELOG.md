# Changelog

All notable changes to **RepoScrape** will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.5.0]

### Added
- Deterministic, dependency-free task relevance recommendations using filename,
  directory and screened content matches, with explainable ranking.
- Greedy whole-file selection with a conservative single-part estimated token
  budget including serialized blocks and tree/header overhead.
- Desktop review dialog, recommendation-only CLI JSON report, optional reusable
  profile and Python recommendation API.
- Regression coverage for ranking, safety, empty results, cancellation, profile
  handoff and estimated text/JSON export bounds.

### Changed
- Keep recommendations separate from export: no automatic context publication
  or selection changes without explicit user action.
- Reuse existing export-header recognition to exclude prior context and manifests
  from recommendation candidates, even after changing the destination.

## [0.4.0]

### Added
- Immutable, versioned metadata-only context snapshots across the GUI, CLI
  and Python API (`--snapshot`), with repository and selection binding.
- Incremental exports (`--since`) using normalized content hashes, with changed
  file blocks, unchanged counts, missing/unavailable paths and optional successors.
- Delta metadata in text/JSON context and manifests, covered by per-part and
  cumulative token budgets. No-change and removal-only deltas are supported.
- Regression tests for chained baselines, no-clobber publication, secret/ignore
  revalidation, changed output destinations, and both token counting modes.

### Changed
- Exclude snapshot metadata and previous output families recorded in a baseline
  from context collection; unchanged source is not spooled or emitted.
- Publish new snapshots only after context and optional manifest are published.

## [0.3.0]

### Added
- Portable versioned context profiles for the GUI, CLI and Python API; store
  selections and settings without source contents or host locations.
- Optional locked tiktoken extra for model- or encoding-specific token counts;
  the default estimator requires no third-party runtime dependencies.
- A cumulative token limit, exact serialized-part counting in model mode,
  per-part byte/token counts and total token attribution in manifests and logs.
- Optional tokenizer tests in the Windows/Linux CI matrix.

### Fixed
- Reject malformed, linked, oversized and foreign profile files; require explicit
  replacement of existing valid profiles and exclude profile files from context.
- Revalidate loaded selectors and fail before publishing outputs that exceed
  per-part or cumulative token limits.

## [0.2.0]

### Added
- Metadata-only repository index, file and directory selection, path search,
  extension filtering, safe previews and estimated selection reduction.
- Explicit selected-file export in the desktop GUI, repeatable CLI include
  selectors, and API allowlists with selected-only context trees.
- Opt-in skip and split policies for oversized token-budget blocks, with
  numbered text/JSON chunks and manifest records.

### Changed
- Revalidate selection against the current ignore, output, size and secret
  rules at export time. Empty or wholly ineligible selections fail closed.
- Retain full-repository export as a separate explicit action. Changing
  repository or export eligibility settings invalidates applied selections.
- Coalesce pending preview requests to one worker per browser.
- Preserve existing fixed-part exports, default budget errors and schemas.

## [0.1.1] - 2026-12-31

### Added
- Headless argparse CLI, configurable input file byte limit, and safe default exclusions.
- Estimated-token splitting, metadata-only manifest, structured JSON exports,
  and cooperative cancellation in the desktop GUI and Python API.
- Python 3.12 Windows/Linux CI with tests, lint, formatting, and packaging checks.

### Fixed
- Skip symlinks, junctions, outside-root paths and unsafe file types. Screen
  likely secrets and sensitive paths before export.
- Prevent output self-inclusion and reject overwriting arbitrary existing files.
- Support nested Git-style ignore rules, character classes and escaping with
  documented precedence and compatibility boundaries.
- Use a shared discovery inventory, bounded per-file reads, disk spooling and
  staged output publication rather than retaining the entire repository in memory.
- Repair standalone launcher and align supported Python version to 3.12+.

### Changed
- Keep the original plain-text contracts and full-export API; use formatted UTF-8
  byte sizes to balance parts. Token counts are estimates, not exact model counts.
- Move architecture/test details into developer documentation.

## [0.1.0] - 2026-12-31

### Added
- **Ignore engine (`src/reposcrape/ignore_loader.py`)**: `IgnoreMatcher` supporting `.gitignore`, `.dockerignore`, and `.repoignore` with ordered merging, `*`/`**`/`?` globs, root anchoring (`/`), directory-only rules (`/`), cross-file `!` negation, and Windows backslash normalization.
- **Repository tree builder (`src/reposcrape/structure_builder.py`)**: `build_structure()` to render a Unicode box-drawing directory tree of non-ignored entries.
- **Binary-safe file reader (`src/reposcrape/file_reader.py`)**: `collect_files()` returning repo-rooted POSIX paths and substituting `[Binary file or unreadable content]` for unreadable or binary files.
- **Formatter, splitter & writer (`src/reposcrape/output_writer.py`)**: 43-dash file block separator, character-size partitioning across 1–50 parts (`<stem>_partN.txt`), automatic `.txt` extension handling, and part-1-only tree headers.
- **UI-agnostic orchestrator (`src/reposcrape/scraper.py`)**: `scrape_repo()` public API with root/parts validation and progress callback support.
- **Threaded desktop GUI (`src/reposcrape/gui.py`)**: `RepoScrapeGUI` built with standard-library `tkinter`, background worker thread, live progress log pane, and status bar.
- **Packaging & tooling**: `src/reposcrape/` layout configured with `pyproject.toml` (Hatchling, `pytest`, `pytest-cov`, `ruff`), `uv.lock`, and script entry points (`reposcrape`, `reposcrape-gui`, `python -m reposcrape`).
- **Test suite (`tests/`)**: 27 unit and locked regression contract tests (`test_regression.py`) with shared fixtures (`sample_repo`, `empty_repo`, `windows_style_repo`).
- **Documentation & repo hygiene**: Detailed `README.md` with Mermaid architecture and threading diagrams, example `.repoignore`, `.gitignore`, and MIT `LICENSE`.

[Unreleased]: https://github.com/jeffhb60/reposcrape/compare/v0.3.0...HEAD
[0.1.1]: https://github.com/jeffhb60/reposcrape/releases/tag/v0.1.1
[0.1.0]: https://github.com/jeffhb60/reposcrape/releases/tag/v0.1.0
[0.2.0]: https://github.com/jeffhb60/reposcrape/compare/v0.1.1...v0.2.0
[0.3.0]: https://github.com/jeffhb60/reposcrape/compare/v0.2.0...v0.3.0
