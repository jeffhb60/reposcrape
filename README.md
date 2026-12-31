# RepoScrape

**Version:** `0.1.0`\
**License:** MIT\
**Python:** 3.12+ (3.12 tested)\
**Runtime Dependencies:** None (Python standard library + `tkinter` only)

---

## Purpose

**RepoScrape** is a lightweight, zero-dependency Python GUI tool that reads every non-ignored file in a repository and exports the directory tree along with each file's repo-relative path and contents into one or more evenly-split `.txt` files.

It is designed for:

* **LLM context preparation** — packaging a codebase into clean, size-balanced text chunks without leaking local filesystem paths or build artifacts.
* **Codebase snapshots & audits** — generating portable, human-readable text archives of a repository.
* **Onboarding & documentation** — giving contributors a single-file or multi-part overview of a project's structure and source code.

RepoScrape respects `.gitignore`, `.dockerignore`, and an optional `.repoignore` file, handles binary files gracefully without crashing, and keeps its core scraping pipeline completely decoupled from the `tkinter` GUI.

---

## Requirements

### Runtime Requirements

* **Python 3.12 or higher**
* **`tkinter`** (included with standard Python installers on Windows and macOS; on some Linux distributions, install via `sudo apt install python3-tk` or equivalent)
* **No third-party runtime packages** — RepoScrape uses only the Python standard library (`pathlib`, `re`, `threading`, `dataclasses`, `tkinter`).
* **Platforms:** Windows and Linux (cross-platform path handling via `pathlib`).

### Development Requirements

* **`uv`** — environment management and lockfile (`uv.lock`)
* **`pytest`** & **`pytest-cov`** — unit/regression testing and coverage reporting
* **`ruff`** — linting and code formatting

---

## Installation & Quick Start

Clone the repository and sync the development environment with `uv`:

```bash
git clone https://github.com/jeffhb60/reposcrape.git
cd reposcrape
uv sync
```

> **Note on `src/` layout:** Because the package lives under `src/reposcrape/`, always launch commands via `uv run` (or with `.venv` activated) so Python resolves the editable installation cleanly.

### Launching the GUI

You can start the desktop application in any of three ways:

```bash
# 1. Standalone launcher
uv run python main.py

# 2. As a Python module
uv run python -m reposcrape

# 3. Via the installed console/GUI script entry point
uv run reposcrape
```

### Using the GUI

1. **Repository Root:** Click **Browse...** to select the root directory of the repository you want to scrape.
2. **Output File:** Click **Save As...** (or type a filename). If no file extension is provided, `.txt` is appended automatically.
3. **Split Parts (1–50):** Choose `1` for a single output file, or `2`–`50` to partition the output evenly by character size into `<stem>_part1.txt`, `<stem>_part2.txt`, etc.
4. **Scrape Repository:** Click to run the scrape on a background thread. Live progress updates appear in the log pane, and a completion dialog lists all written files.

---

## Programmatic Usage

Because the core pipeline has no `tkinter` dependency, you can call it directly from Python scripts, CLIs, or web backends.

### High-Level API

```python
from reposcrape.scraper import scrape_repo

written_paths = scrape_repo(
    repo_root="/path/to/myrepo",  # Accepts Windows or POSIX paths; expands ~
    output_name="repo_dump.txt",  # Appends .txt automatically if omitted
    parts=3,  # 1 = single file; N = N evenly-split parts
    progress=print,  # Optional Callable[[str], None]
)
# -> ['repo_dump_part1.txt', 'repo_dump_part2.txt', 'repo_dump_part3.txt']
```

### Module-Level API

```python
from reposcrape.ignore_loader import IgnoreMatcher
from reposcrape.structure_builder import build_structure
from reposcrape.file_reader import collect_files, BINARY_PLACEHOLDER
from reposcrape.output_writer import (
    SEPARATOR,
    format_file_block,
    split_files,
    write_output,
)

matcher = IgnoreMatcher("/path/to/myrepo")
tree = build_structure("/path/to/myrepo", matcher)
files = collect_files("/path/to/myrepo", matcher)
written = write_output(tree, files, "out.txt", parts=2)
```

---

## Safety and ignore rules

RepoScrape works locally and never transmits data. Before reading files, it skips
symlinks, junctions/reparse points, special files, common build/cache directories,
version-control metadata, and sensitive filenames (including `.env*`, private-key
files, and common credential files). These safety exclusions cannot be overridden
by ignore-file negation. It also skips likely secret-containing files using
heuristic content checks and files over the configurable 1 MiB default limit.
These checks are not exhaustive: review exports before sharing them, especially
with an LLM. File contents may include absolute paths or other personal data.
Use a stable working tree, not an actively or adversarially modified directory.

Rules are evaluated from the root and nested `.gitignore` files, then the root
`.dockerignore` and `.repoignore` as overrides. Later matching rules win within
each visible directory. A directory must itself be re-included before any of its
descendants can be visited. Missing rule files are optional; linked or unreadable
rule files cause an error rather than silently disabling exclusions.

Supported patterns: `*`, `**`, `?`, character classes (e.g. `*.py[cod]`),
root-relative paths, trailing slash for directories, `!` negation, `#` comments,
and escaped special characters. Legacy Windows paths with a trailing backslash
or backslash before an ordinary path character are normalized to POSIX separators;
prefer forward slashes to avoid ambiguity. The matcher is Git-style, not a full
Git or Docker implementation: it does not use global Git excludes, index/tracked
status, or Docker-specific rule semantics. Root-only Docker/RepoScrape files and
the legacy backslash convention are deliberate differences.

The base output filename and all its numbered parts are excluded from discovery.
Existing non-export files are never intentionally overwritten; prior RepoScrape
text exports are recognized by their format header and may be replaced.
Choose a dedicated output directory for snapshots.

### Headless CLI

```bash
uv run reposcrape --repo . --out ../repo_dump.txt --parts 3 --max-file-bytes 1048576
```

No arguments (or `--gui`) launches the desktop app.

---

## Output Format & Splitting Guarantees

### Header (Part 1 Only)

```text
REPOSITORY STRUCTURE
==================================================

myrepo/
├── src/
│   ├── app.py
│   └── utils.py
└── main.py

==================================================

FILE CONTENTS
==================================================
```

### File Blocks

```text
/src/app.py
-------------------------------------------
<file contents>

```

* Paths always begin with `/` and are **repo-rooted** (headers omit the absolute local filesystem path; file contents may still contain it).
* The separator is always **43 dashes** (`SEPARATOR = "-" * 43`).
* Binary or unreadable files emit `[Binary file or unreadable content]` instead of raising an error.

### Continued Parts (Part 2+ of a Split Run)

```text
FILE CONTENTS (continued)
==================================================
Part 2 of 3
==================================================
```

### Splitting Invariants

* Requesting `N` parts always produces `N` files (empty parts are created if there are fewer files than parts).
* Every scraped file appears in **exactly one** part — no duplication and no loss.
* The `REPOSITORY STRUCTURE` tree appears **only in part 1**.
* Files are partitioned by approximate character size (`len(content) + len(path) + 60`).

---

## Architecture

RepoScrape uses a **layered, one-way pipeline architecture** packaged under a standard `src/` layout (`src/reposcrape/`) with a strictly decoupled presentation layer. Data flows in a single direction—from filesystem discovery, through filtering and formatting, to disk output—using only plain Python data structures (`Path`, `str`, `list[tuple[str, str]]`).

### Component & Data-Flow Graph

```mermaid
flowchart TD
    subgraph Entry["Entry Points"]
        MAIN["main.py"]
        MOD["src/reposcrape/__main__.py"]
    end

    subgraph Presentation["Presentation Layer (tkinter)"]
        GUI["src/reposcrape/gui.py<br/>RepoScrapeGUI"]
    end

    subgraph Orchestration["Orchestration Layer (UI-Agnostic)"]
        SCRAPER["src/reposcrape/scraper.py<br/>scrape_repo()"]
    end

    subgraph Pipeline["Core Pipeline Stages"]
        IGNORE["src/reposcrape/ignore_loader.py<br/>IgnoreMatcher"]
        STRUCT["src/reposcrape/structure_builder.py<br/>build_structure()"]
        READER["src/reposcrape/file_reader.py<br/>collect_files()"]
        WRITER["src/reposcrape/output_writer.py<br/>format_file_block() / split_files() / write_output()"]
    end

    subgraph IO["External I/O"]
        REPO[("Target Repository<br/>.gitignore / .dockerignore / .repoignore<br/>Source Files")]
        OUT[("Output File(s)<br/>out.txt or out_partN.txt")]
    end

    MAIN --> GUI
    MOD --> GUI
    GUI -- "spawns daemon thread<br/>scrape_repo(root, out, parts, progress)" --> SCRAPER
    SCRAPER -. "progress(msg) via root.after()" .-> GUI

    SCRAPER -- "1. load rules" --> IGNORE
    REPO -- "read ignore files" --> IGNORE

    SCRAPER -- "2. render tree" --> STRUCT
    IGNORE -. "should_ignore()" .-> STRUCT
    REPO -- "walk directories" --> STRUCT

    SCRAPER -- "3. collect contents" --> READER
    IGNORE -. "should_ignore()" .-> READER
    REPO -- "read UTF-8 / detect binary" --> READER

    SCRAPER -- "4. format, split & write" --> WRITER
    STRUCT -- "tree: str" --> WRITER
    READER -- "files: list[(path, content)]" --> WRITER
    WRITER -- "write .txt part(s)" --> OUT
    WRITER -- "return list[str]" --> SCRAPER
```

### Runtime Execution & Threading Sequence

To keep the desktop window responsive during large scrapes, `RepoScrapeGUI` runs `scrape_repo()` on a background `threading.Thread` and marshals all UI updates (progress logs, completion dialogs, and errors) back to the main `tkinter` event loop via `root.after(0, ...)`.

```mermaid
sequenceDiagram
    actor User
    participant GUI as RepoScrapeGUI (Main Thread)
    participant Worker as Worker Thread
    participant Scraper as scraper.scrape_repo()
    participant Pipeline as Core Modules
    participant FS as Filesystem

    User->>GUI: Click "Scrape Repository"
    GUI->>GUI: Validate inputs & disable button
    GUI->>Worker: Start daemon thread
    Worker->>Scraper: scrape_repo(root, output, parts, progress)

    Scraper->>Pipeline: IgnoreMatcher(root)
    Pipeline->>FS: Read .gitignore, .dockerignore, .repoignore
    Scraper-->>GUI: progress("Loading ignore rules...") [via root.after]

    Scraper->>Pipeline: build_structure(root, matcher)
    Pipeline->>FS: Walk repo tree (Pass 1)
    Scraper-->>GUI: progress("Building repository structure...") [via root.after]

    Scraper->>Pipeline: collect_files(root, matcher)
    Pipeline->>FS: Walk & read files (Pass 2)
    Scraper-->>GUI: progress("Collected N file(s).") [via root.after]

    Scraper->>Pipeline: write_output(structure, files, output, parts)
    Pipeline->>FS: Write 1..N .txt files
    Scraper-->>Worker: Return written file paths

    Worker-->>GUI: _on_success(written) [via root.after]
    GUI->>GUI: Re-enable button & update status bar
    GUI->>User: Show completion dialog with file list
```

### Architectural Layers

| Layer | Modules | Responsibility |
| --- | --- | --- |
| **Entry Points** | `main.py`, `src/reposcrape/__main__.py` | Thin bootstrap scripts that instantiate `tk.Tk()`, attach `RepoScrapeGUI`, and start the event loop. |
| **Presentation** | `src/reposcrape/gui.py` | Manages user inputs, validation, background thread lifecycle, thread-safe log rendering, and result dialogs. Contains zero scraping logic. |
| **Orchestration** | `src/reposcrape/scraper.py` | Public, UI-agnostic facade (`scrape_repo`) that validates the target path and `parts`, coordinates the four pipeline stages, and emits progress messages. |
| **Filtering** | `src/reposcrape/ignore_loader.py` | Reads and merges ignore files in precedence order, normalizes Windows backslashes, compiles glob patterns to regex, and answers `should_ignore(path)`. |
| **Discovery & Reading** | `src/reposcrape/structure_builder.py`, `src/reposcrape/file_reader.py` | Independently traverse the repository using the shared `IgnoreMatcher` to produce the Unicode tree string and `(repo_relative_path, content)` pairs. |
| **Formatting & Persistence** | `src/reposcrape/output_writer.py` | Pure formatting and partitioning layer. Converts plain data into 43-dash file blocks, balances parts by character size, and writes the final `.txt` files. |

### Core Design Principles

* **Single Responsibility:** Every module owns one distinct concern and can be imported and unit-tested in complete isolation.
* **Shared `IgnoreMatcher`:** `structure_builder` and `file_reader` share the exact same `IgnoreMatcher` instance so the rendered tree and exported file contents are guaranteed to match.
* **UI-Agnostic Core:** `scrape_repo()` has no `tkinter` dependency, making it trivial to add a CLI, REST API, or CI step without duplicating logic.
* **Intentional Two-Pass Walk:** Structure generation and file reading walk the directory tree separately. The tree pass is lightweight, and separating the two passes keeps both modules simple and stateless.
* **Pure Output Formatting:** `output_writer` never walks the filesystem; it only transforms in-memory data and writes the requested output files.

---

## Repository File Reference

### Package & Root Files

| File | Responsibility | Corresponding Test File |
| --- | --- | --- |
| `src/reposcrape/__init__.py` | Package initializer; exposes `__version__` (`"0.1.0"`) and `__all__`. | *(Verified indirectly across suite)* |
| `src/reposcrape/ignore_loader.py` | Implements `IgnoreMatcher`, which loads `.gitignore`, `.dockerignore`, and `.repoignore`, normalizes Windows backslashes, compiles glob patterns (`*`, `**`, `?`, `/`, `!`) to regex, and exposes `should_ignore(path)`. | `tests/test_ignore_loader.py` |
| `src/reposcrape/structure_builder.py` | Implements `build_structure(root, matcher)`, which walks the repo (directories first, alphabetically) while skipping ignored entries and renders a Unicode box-drawing tree. | `tests/test_structure_builder.py` |
| `src/reposcrape/file_reader.py` | Implements `collect_files(root, matcher)` and `BINARY_PLACEHOLDER`. Walks the repo, reads UTF-8 text files, and substitutes the placeholder for binary/unreadable files. | `tests/test_file_reader.py` |
| `src/reposcrape/output_writer.py` | Defines `SEPARATOR` (43 dashes), `format_file_block()`, `split_files()`, and `write_output()`. Handles formatting, character-size partitioning, `.txt` suffix normalization, and writing 1 to N files. | `tests/test_output_writer.py` |
| `src/reposcrape/scraper.py` | Implements `scrape_repo(repo_root, output_name, parts, progress)`, the public UI-agnostic orchestrator that validates inputs, runs the pipeline, and reports progress. | `tests/test_scraper.py` & `tests/test_regression.py` |
| `src/reposcrape/gui.py` | Implements `RepoScrapeGUI`, the `tkinter` desktop frontend with file/folder dialogs, split spinner (1–50), background worker thread, live log pane, and status bar. | *(Manual / GUI testing)* |
| `src/reposcrape/__main__.py` | Package entry point for `python -m reposcrape` and `pyproject.toml` console/GUI scripts. Launches `RepoScrapeGUI`. | *(Entry point)* |
| `main.py` | Standalone top-level launcher script that creates the `tk.Tk()` root and starts `RepoScrapeGUI`. | *(Entry point)* |
| `pyproject.toml` | Project metadata, Hatchling build config (`src/reposcrape`), script entry points, dev dependency group, and `pytest`/`coverage`/`ruff` configuration. | *(Tooling config)* |
| `uv.lock` | Locked development dependency tree generated by `uv`. | *(Lockfile)* |
| `.gitignore` | Standard Python/venv/pytest/build exclusions for the RepoScrape repo itself. | *(Repo hygiene)* |
| `README.md` | Project documentation, usage guide, architecture diagrams, file/test reference, and roadmap. | *(Documentation)* |

---

## Test Suite Reference

The test suite is built with `pytest` and organized into unit tests per module plus a locked regression suite.

### Shared Fixtures (`tests/conftest.py`)

* **`sample_repo`**: Creates a temporary multi-directory repository containing `.gitignore`, `.dockerignore`, and `.repoignore`, nested source files (`src/app.py`, `src/utils.py`, `main.py`), ignored build/log/draft/temp files, a negated file (`keep.log`), and a binary file (`data.bin`).
* **`empty_repo`**: Creates an empty temporary repository directory.
* **`windows_style_repo`**: Creates a temporary repository whose `.gitignore` uses Windows-style backslash paths (`dist\`, `src\cache\*.bin`).

### `tests/test_ignore_loader.py`

Tests `src/reposcrape/ignore_loader.py`:

* **`test_merges_all_three_ignore_files`**: Verifies rules from `.gitignore`, `.dockerignore`, and `.repoignore` are all loaded and enforced together while non-matching files remain included.
* **`test_negation_overrides_earlier_rule`**: Verifies `!keep.log` re-includes a file previously matched by `*.log`.
* **`test_cross_file_negation`**: Verifies a negation rule in `.repoignore` overrides an ignore rule from `.gitignore`.
* **`test_anchored_and_double_star_patterns`**: Verifies leading `/` anchors a pattern to the repo root (`/dir` does not ignore `sub/dir`) and `**/` matches at any depth (`**/secret.txt`).
* **`test_windows_backslash_normalization`**: Verifies backslash patterns in ignore files match correctly on all platforms.
* **`test_outside_repo_path_never_ignored`**: Verifies paths outside the repository root always return `False` from `should_ignore()`.
* **`test_ignore_files_not_auto_excluded`**: Verifies `.gitignore`, `.dockerignore`, and `.repoignore` themselves are not silently excluded unless matched by a rule.

### `tests/test_structure_builder.py`

Tests `src/reposcrape/structure_builder.py`:

* **`test_build_structure_renders_tree_and_skips_ignored`**: Verifies the Unicode tree starts with `<repo-name>/`, includes visible files/directories, and omits ignored entries while keeping negated files.
* **`test_build_structure_empty_repo`**: Verifies an empty repository renders cleanly as just `empty_repo/`.

### `tests/test_file_reader.py`

Tests `src/reposcrape/file_reader.py`:

* **`test_collect_files_returns_repo_rooted_posix_paths`**: Verifies collected paths are repo-rooted POSIX strings (e.g., `/src/app.py`), ignored files are omitted, and binary files (`data.bin`) receive `BINARY_PLACEHOLDER`.
* **`test_collect_files_empty_repo`**: Verifies an empty repository returns an empty list `[]`.

### `tests/test_output_writer.py`

Tests `src/reposcrape/output_writer.py`:

* **`test_format_file_block_contract`**: Verifies the formatted block places the repo-rooted path on line 1, the exact 43-dash `SEPARATOR` on line 2, and file content starting on line 3.
* **`test_split_files_preserves_all_entries_and_count`**: Verifies `split_files()` returns the exact requested number of buckets and preserves all files in order without loss or duplication.
* **`test_split_files_fewer_files_than_parts`**: Verifies requesting more parts than files pads the remaining buckets with empty lists.
* **`test_split_files_invalid_parts_raises`**: Verifies `parts < 1` raises `ValueError`.
* **`test_write_output_appends_txt_suffix`**: Verifies `.txt` is automatically appended when `output_name` has no suffix, and that headers and file blocks are written.
* **`test_write_output_multipart_naming_and_headers`**: Verifies multi-part runs produce `<stem>_part1.txt` .. `<stem>_partN.txt`, place `REPOSITORY STRUCTURE` only in part 1, and place `FILE CONTENTS (continued)` + `Part N of total` in subsequent parts.

### `tests/test_scraper.py`

Tests `src/reposcrape/scraper.py`:

* **`test_scrape_repo_end_to_end_and_progress`**: Verifies full pipeline execution writes the expected number of files and invokes the `progress` callback at each stage.
* **`test_scrape_repo_invalid_root_raises`**: Verifies a non-existent or non-directory `repo_root` raises `ValueError`.
* **`test_scrape_repo_invalid_parts_raises`**: Verifies `parts < 1` raises `ValueError`.

### `tests/test_regression.py` *(Locked Output Contracts)*

Locks RepoScrape's core output guarantees — **do not delete or weaken these tests without updating the specification**:

* **`test_separator_is_exactly_43_dashes`**: Locks `SEPARATOR == "-" * 43`.
* **`test_headers_are_repo_rooted_without_absolute_path`**: Ensures every file header starts with `/` and the absolute filesystem path never leaks into output.
* **`test_negation_and_all_three_ignore_files`**: Ensures `.gitignore`, `.dockerignore`, `.repoignore`, and `!negation` all take effect in an end-to-end scrape.
* **`test_multipart_count_no_duplication_no_loss_and_tree_only_in_part1`**: Ensures splitting into `N` parts produces `N` files, preserves every file exactly once, and puts `REPOSITORY STRUCTURE` only in part 1.
* **`test_backslash_patterns_match_on_posix`**: Ensures Windows-style backslash ignore rules work on POSIX systems end-to-end.
* **`test_binary_files_do_not_crash`**: Ensures binary files emit `BINARY_PLACEHOLDER` without crashing the scrape.
* **`test_empty_repo_produces_valid_output`**: Ensures scraping an empty repo (including multi-part) still produces valid formatted output.

---

## Development Workflow

```bash
# Create/update .venv and install dev dependencies + editable package
uv sync

# Run full test suite
uv run pytest

# Run tests with coverage report (targets src/reposcrape via [tool.coverage.run])
uv run pytest --cov

# Run locked regression contract tests verbosely
uv run pytest tests/test_regression.py -v

# Lint and check formatting
uv run ruff check .
uv run ruff format --check .

# Verify lockfile matches pyproject.toml
uv lock --check
```

### Coverage Configuration (`pyproject.toml`)

Because RepoScrape uses a `src/` layout, `pyproject.toml` configures `coverage` to measure `src/reposcrape` directly so `uv run pytest --cov` works without extra flags:

```toml
[tool.coverage.run]
source = ["src/reposcrape"]
```

---

## Known Limitations & Future Roadmap

The following limitations exist in **`v0.1.0`** and are being considered for future releases:

* **Cancel button in GUI**: Long-running scrapes on large repositories cannot be cancelled mid-run yet. Adding cooperative cancellation via `threading.Event` is planned.
* **Smarter binary detection**: Binary detection is currently heuristic (UTF-8 decode failure or null-byte presence). Optional MIME/magic-byte or extension-based detection is under consideration.
* **Alternative split strategies**: Output is currently split by approximate character size. Splitting by file count, token estimate, or max bytes per part is under consideration.
* **Single-pass traversal**: The repository is currently walked twice (once for the tree, once for file contents) to keep modules independent. An optional single-pass mode may be added for very large repos.
* **CI/CD workflow**: No GitHub Actions workflow is included yet; automated `pytest` + `ruff` checks across Linux and Windows are planned.

---

## License

This project is licensed under the **MIT License**.

```text
MIT License

Copyright (c) 2026 RepoScrape Contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```