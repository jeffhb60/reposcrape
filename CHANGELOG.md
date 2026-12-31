# Changelog

All notable changes to **RepoScrape** will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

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

[Unreleased]: https://github.com/jeffhb60/reposcrape/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/jeffhb60/reposcrape/releases/tag/v0.1.0