# RepoScrape

**v0.2.0** · MIT · Python 3.12+ (tested on 3.12) · No third-party runtime dependencies

RepoScrape is a local-first desktop tool, CLI, and Python library for turning a repository into portable context for LLMs, code reviews, and audits. It exports a directory tree and source files while applying safety exclusions and repository ignore rules.

## Quick start

```bash
git clone https://github.com/jeffhb60/reposcrape.git
cd reposcrape
uv sync --locked --python 3.12
uv run reposcrape
```

The GUI requires Tkinter (included with most Windows Python installers; on Linux, install the Tk package for your Python distribution). The CLI and library do not import Tkinter.

Launch the GUI with `uv run reposcrape`, `uv run reposcrape-gui`, `uv run python -m reposcrape`, or `uv run python main.py`.

## Export context

In the GUI, choose a repository root, output filename, and format. Select a fixed number of parts or an estimated token budget, optionally enable the manifest, and choose one of two export workflows:

- **Export Entire Repository** preserves the original full-export behavior. If you have an applied selection, the app asks before ignoring it.
- **Browse and Select Files** indexes eligible candidates without loading all file contents. Search by path, filter by extension, and preview a file. Double-click a file or directory (or press Space) to toggle its selection. A directory can be fully selected, partially selected, or unselected; filtering does not change the selection. Use **Clear all** to start from a blank selection, then **Apply Selection** and **Export Selected Files**.

The browser shows selected file count, bytes, an estimated content token count and estimated reduction. The estimate excludes formatting overhead and is based on metadata; safety checks and the final output planner can change actual results. Reopening the browser restores previously selected paths that are still eligible; newly discovered files are not automatically selected. Changing the root, output name, format or input size limit invalidates the applied selection. A selected export never silently falls back to the entire repository.

You can cancel a running job. Review the resulting context and manifest before sharing.

### CLI

```bash
# Export three approximately balanced text files.
uv run reposcrape --repo . --out ../repo_dump.txt --parts 3

# Split by estimated tokens per part and write an audit manifest.
uv run reposcrape --repo . --out ../repo_dump.txt --max-tokens 8000 --manifest

# Export structured JSON with a custom maximum input file size (bytes).
uv run reposcrape --repo . --out ../context.json --format json --max-file-bytes 262144 --manifest

# Send only the relevant files and directories to an LLM.
uv run reposcrape --repo . --out ../focused.txt --include-dir src --include-file README.md --max-tokens 8000 --manifest

# Split a large permitted source file into budget-sized chunks.
uv run reposcrape --repo . --out ../focused.json --format json --include-file src/reposcrape/gui.py --max-tokens 3000 --oversized split --manifest

uv run reposcrape --help
```

Repeat `--include-file` and/or `--include-dir` to form a union. Selectors are literal, case-sensitive repository paths, not globs or host filesystem paths. Both `src/example.py` and the browser ID `/src/example.py` refer to the same in-repository file; Windows-style relative separators are accepted too (for example `src\example.py`). Directory selectors include descendants by path component, not string prefix. Use `--include-dir .` to select the root explicitly. Drive/UNC paths and parent traversal are rejected. Without selectors, the full-export behavior is unchanged.

Selection is an allowlist, not permission to bypass safety rules. Requested paths that disappear or become excluded are reported in progress and the optional manifest. If no selected files remain eligible, the export fails without replacing previous output.

CLI progress and skip reasons go to stderr; generated context paths go to stdout. An invalid or failed export returns exit code 1 (argument errors return 2, Ctrl+C returns 130).

### Python API

```python
from threading import Event
from reposcrape.scraper import scrape_repo

cancel = Event()
written_paths = scrape_repo(
    repo_root="/path/to/repo",
    output_name="repo_dump.txt",
    max_tokens=8000,
    include_files=["README.md"],
    include_dirs=["src"],
    oversized="skip",
    max_file_bytes=1_048_576,
    manifest=True,
    cancel_event=cancel,
    progress=print,
)
```

Omit both `include_files` and `include_dirs` (or pass `None` for both) for the entire repository. Passing an empty collection without any other selector is an error, not a request to export everything. A GUI selection passes a snapshot of exact file IDs; a CLI/API directory selector is evaluated against the current repository at export time.

Existing calls using `parts=1` through `parts=50` still work. The API returns context filenames, not the optional manifest. Use `output_format="json"` to produce JSON instead of text. Call `cancel.set()` from another thread to request cooperative cancellation; the API raises `reposcrape.export_plan.ScrapeCancelled` before publication.

## Safety and ignore rules

No network services or LLM API keys are required. RepoScrape skips symlinks, Windows junctions/reparse points, special files, version-control metadata, common build/cache folders, common credential filenames (including `.env` and `.env.*`), and likely secret-containing text. These safety exclusions cannot be overridden by negated ignore rules.

- Default maximum input file size: **1 MiB** (1,048,576 bytes), configurable with `--max-file-bytes`. Oversized files are skipped, not silently truncated.
- Binary and unreadable files retain the placeholder `[Binary file or unreadable content]`.
- The output family (base, numbered parts, and manifest) is excluded from discovery. Previous exports of the other supported format with the same stem are also excluded when recognized.
- Existing arbitrary files are refused; existing RepoScrape exports recognized by their format headers can be replaced. Old unused parts are not automatically deleted. Use a dedicated output folder and rely on the returned paths or manifest to identify the new export.
- Outputs are staged before publication. Each file replacement is atomic; a multi-file publish is not an all-or-nothing filesystem transaction if an OS error occurs during replacement. GUI/programmatic cancellation is cooperative and does not interrupt an in-progress publication.
- Content filtering is heuristic, not comprehensive secret scanning. Contents and filenames may still reveal sensitive information; review exports before sharing them. Use a stable working tree, not one being concurrently or adversarially modified.

### Ignore semantics

Rules from the root and nested `.gitignore` files are processed first, followed by the root `.dockerignore` and `.repoignore` as overrides. Later matching rules win within each visible directory. Re-include an excluded parent directory before re-including a descendant. Linked, unreadable, or greater-than-1-MiB ignore files fail closed.

| Pattern | Meaning |
|---|---|
| `*.log` | Match log filenames at any depth |
| `build/` | Exclude directories named build |
| `/docs/draft.md` | Match a root-relative file |
| `**/cache/*.bin` | Match nested cache binaries |
| `*.py[cod]` | Character class |
| `!keep.log` | Re-include an otherwise ignored file |
| `\\#literal` | Escaped special character |

Use forward slashes. Legacy Windows-style rules with a trailing backslash or a backslash before an ordinary path character are normalized to POSIX separators. This is a Git-style subset with deliberate RepoScrape differences, not an implementation of every Git or Docker rule: Git's index, global excludes, and Docker-specific matching are not consulted.

## Output contracts

Text is the default format. Paths are repository-rooted POSIX paths, the separator is exactly 43 dashes, and the tree appears only in part 1. By default every included file stays whole and appears in exactly one part; an explicit token-budget split policy can create labeled chunks. Fixed-count mode produces exactly the requested number of files, including empty parts when necessary.

```text
/src/example.py
-------------------------------------------
print("hello")
```

JSON parts are individually parseable documents with schema `reposcrape-context-v1`, part number, total parts, and a `files` array containing path, content, and status. The first part also includes the tree in `structure`. Use a .json filename (automatically appended when omitted).

The optional `<stem>_manifest.json` has schema `reposcrape-manifest-v1`, the current output filenames, and metadata on included, binary, unreadable, and skipped entries (including skip reasons). Pruned directories are recorded once; their descendants are not enumerated. Unselected candidates are marked `not_selected`, absent or pruned requested paths `not_found_or_excluded`, and token-budget skips `token_budget`. No source contents are written to the manifest. The selected-export context tree includes only exported files and their ancestors, but the manifest and progress log may contain names of skipped or unselected files; review them separately before sharing.

### Estimated token budget

The estimate is `ceil(UTF-8 bytes / 4)`, including serialized file blocks and headers. It is **not model-specific tokenization** and cannot guarantee a provider's actual context limit. Allow additional space for prompts, conversation history and output. Token-budget mode automatically chooses up to 50 parts. Choose an overflow policy with `--oversized` (Python API: `oversized=`):

| Policy | Behavior |
|---|---|
| `error` (default) | Reject a file that cannot fit into a part. |
| `skip` | Exclude oversized formatted file blocks, prune their paths from the tree, and report the reason. |
| `split` | Divide permitted UTF-8 text into explicitly numbered chunks, retaining all normalized source characters. |

The input byte cap and secret checks always run first; none of these policies permits reading an oversized or sensitive input file. Skip/split use the conservative continuation-header capacity, including serialization overhead. An oversized tree, a budget too small for even a chunk, or a plan requiring more than 50 parts still fails before publication. The budget is **per part**, not a total request budget. Export fewer files if all parts together exceed your desired context.

Text chunks use a `[RepoScrape chunk N/M]` line below the normal path separator. Text framing adds newlines as in the existing text format, so use JSON for exact reconstruction. JSON chunk records retain the original `path` and add integer `chunk` and `chunks` fields. Concatenate `content` in chunk order to reconstruct the normalized source. Manifest entries include the same chunk indices. Whole-file records retain their existing shape. Each part is independently parseable; the existing schema identifiers are unchanged.

## Development

```bash
uv sync --locked --python 3.12
uv run --locked pytest --cov
uv run --locked ruff check .
uv run --locked ruff format --check .
uv lock --check
uv build --no-sources
```

See [architecture and testing](docs/ARCHITECTURE.md), [changelog](CHANGELOG.md), and [license](LICENSE).

## Roadmap

Phase 2 (v0.2.0) adds interactive selection, search, metadata indexing, safe previews, selected-only exports and token-budget overflow policies. Later phases may add saved profiles, model-specific tokenizers, incremental context and relevance recommendations. All export modes remain local; RepoScrape does not transmit content to an LLM or API.
