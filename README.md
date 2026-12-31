# RepoScrape

**v0.5.0** · MIT · Python 3.12+ (tested on 3.12) · No required third-party runtime dependencies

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

In the GUI, choose a repository root, output filename, and format. Select a fixed number of parts or an token budget, optionally enable the manifest, and choose one of two export workflows:

- **Export Entire Repository** preserves the original full-export behavior. If you have an applied selection, the app asks before ignoring it.
- **Browse and Select Files** indexes eligible candidates without loading all file contents. Search by path, filter by extension, and preview a file. Double-click a file or directory (or press Space) to toggle its selection. A directory can be fully selected, partially selected, or unselected; filtering does not change the selection. Use **Clear all** to start from a blank selection, then **Apply Selection** and **Export Selected Files**.

The browser shows selected file count, bytes, an estimated content token count and estimated reduction. The estimate excludes formatting overhead and is based on metadata; safety checks and the final output planner can change actual results. Reopening the browser restores previously selected paths that are still eligible; newly discovered files are not automatically selected. Changing the root, output name, format or input size limit invalidates the applied selection. A selected export never silently falls back to the entire repository.

Set an optional total token limit to cap all output parts combined. Use **Save Profile** to save your applied selection and export settings, and **Load Profile** to reuse them. Select the repository and output destination before loading; the profile does not store either host path. You can cancel a running job. Review the resulting context and manifest before sharing.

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

Selection is an allowlist, not permission to bypass safety rules. Requested paths that disappear or become excluded are reported in progress and the optional manifest. If no selected files remain eligible, a full export fails without replacing previous output. An incremental export can still report removals or an unchanged scope.

CLI progress and skip reasons go to stderr; generated context paths go to stdout. An invalid or failed export returns exit code 1 (argument errors return 2, Ctrl+C returns 130).

### Incremental context exports (Phase 4)

Create a baseline when you first send context to an LLM, then export only added
or modified file blocks for subsequent requests. This works on any local folder
(including uncommitted files), not just Git repositories.

```powershell
# First complete export: keep the baseline locally.
uv run --locked reposcrape --repo . --out ../initial.json --format json --manifest --snapshot .reposcrape/initial.reposcrape-snapshot.json

# Later: export a delta and explicitly save the next baseline.
uv run --locked reposcrape --repo . --out ../delta.json --format json --manifest --since .reposcrape/initial.reposcrape-snapshot.json --snapshot .reposcrape/next.reposcrape-snapshot.json

# Inspect a delta without creating or advancing a baseline.
uv run --locked reposcrape --repo . --out ../review.txt --since .reposcrape/next.reposcrape-snapshot.json --max-tokens 8000
```

The equivalent Python API accepts the same execution options:
```python
from reposcrape.scraper import scrape_repo

scrape_repo(".", "../initial.txt", snapshot=".reposcrape/initial.reposcrape-snapshot.json")
scrape_repo(
    ".",
    "../delta.txt",
    since=".reposcrape/initial.reposcrape-snapshot.json",
    snapshot=".reposcrape/next.reposcrape-snapshot.json",
    max_total_tokens=32000,
)
```

Use **Incremental Options...** in the desktop app to browse for a baseline,
choose a new snapshot filename, or clear either option. With a baseline
selected, the export buttons become delta actions. Save a profile before
changing output paths if you need to reproduce a selected scope. Use the same
repository location and exact selectors for every export in a chain; directory
selectors pick up new descendants, whereas exact file selections do not expand
automatically. A changed scope or moved repository requires a fresh full
baseline. Snapshot paths are execution options, not portable profile settings.

- Snapshots contain normalized-content SHA-256 hashes, statuses, repository
  identity hash, selection and output history; never the source contents or raw
  absolute repository path. Keep them local: paths and fingerprints are still
  repository metadata. Use trusted snapshots; the integrity ID is not a signature.
- Each delta identifies the baseline and proposed successor, counts added,
  modified and unchanged paths, and lists paths that disappeared from discovery
  or became unavailable (for example due to an ignore rule, size or secret
  check). The tree and file blocks describe only the changed export.
- Apply **all** delta parts to the matching prior context: replace changed
  files by path, assemble numbered chunks, add new files, discard removed or
  unavailable paths, and preserve unchanged files. A removed path means it
  was not discovered, not necessarily physically deleted. No-change deltas
  are valid and contain no source blocks. An unavailable file can be added
  again when eligible.
- Hashes describe the exported representation (normalized UTF-8 text, or a
  binary/unreadable placeholder), not original binary bytes. Discovery and
  safety screening still read every eligible selected file; this is a token
  reduction, not a Git diff or a filesystem change watcher.
- The first part includes delta metadata even without a manifest. Both
  estimated and model-aware token budgets include it. If metadata alone
  exceeds a budget, the export fails rather than silently truncating it.
- Snapshot filenames must end in `.reposcrape-snapshot.json` and use a new
  destination each time. They and the recorded prior output families are
  excluded from subsequent context. Metadata is limited to 16 MiB per snapshot.
  Snapshots are published last using a no-clobber hard link (requires a filesystem
  that supports hard links, such as NTFS). If a final publication fails, some
  context parts may already have been written; do not use them as an acknowledged
  baseline. Cancellation or planning failures do not publish a new snapshot.

**Important:** RepoScrape does not send context to an LLM or know whether an
LLM received an export. Use a successor as the next baseline only after the
complete export has been successfully delivered and applied to the same context.
If you start a new LLM conversation without prior context, export a new full
baseline instead.

### Task-driven context recommendations (Phase 5)

Find relevant files for a specific task instead of manually searching the
entire repository. Recommendations are local, deterministic keyword matches
against filenames, directory names and safely screened UTF-8 file contents.
They require no LLM, embeddings, API key, model download or new dependency.

In **Browse and Select Files**, click **Recommend...**, enter a task such as
`incremental snapshot token budget`, choose an estimated token budget, and
click **Find Files**. Review the ranked paths, estimated block costs and matched
terms. **Use Recommended Files** replaces the browser's checked files with the
proposed set; you can then add or remove files by hand before **Apply
Selection**. Closing or cancelling the dialog leaves selection unchanged.
Recommendations search the indexed repository, not just the visible filter
or current checkboxes. Set the main **Total token limit** to enforce the
desired budget at export time. The recommendation dialog does not change
the main export settings.

```powershell
# Print a metadata-only JSON recommendation report without exporting source.
uv run --locked reposcrape --repo . --out ../focused.json --format json --recommend "incremental snapshot token budget" --recommend-budget 8000

# Optionally save a reusable profile containing the proposed exact file selection.
uv run --locked reposcrape --repo . --out ../focused.json --format json --recommend "snapshot validation" --recommend-budget 8000 --save-profile .reposcrape/review.reposcrape-profile.json --manifest

# Review the proposed files, then explicitly export with the saved profile.
uv run --locked reposcrape --repo . --out ../focused.json --profile .reposcrape/review.reposcrape-profile.json
```

The recommendation mode requires `--repo`, `--out` (used only to exclude the
intended output family), and `--recommend-budget`. Limit the search with
`--include-dir` or `--include-file` if desired. The output filename is not written
in recommendation mode. `--save-profile` is optional, saves settings only, and
refuses an empty recommendation or an existing profile without explicit
`--overwrite-profile`. The manifest flag configures the saved profile, not
the recommendation report.

```python
from reposcrape.recommendations import recommend_context
from reposcrape.scraper import scrape_repo

plan = recommend_context(".", "../focused.txt", "token budget splitting", 8000)
for item in plan.candidates:
    print(item.path, item.score, item.block_tokens, item.reason, item.selected)

# Review first, then explicitly choose to export or save a profile.
if plan.selected_paths:
    scrape_repo(".", "../focused.txt", **plan.to_profile(manifest=True).export_kwargs())
```

**How it works and what to expect:**

- Task terms are case-folded and split on path separators, snake_case and
  common camelCase boundaries; simple English plurals are normalized and common stop words are omitted. Filename
  matches receive the highest weight, then directory matches, then content.
  Exact filename-stem matches receive an additional boost. Repeated content occurrences are capped, and distinct term coverage is
  rewarded. Unmatched files are never added just to fill the budget.
- The rank-first greedy planner admits whole files while reserving enough
  formatted UTF-8 bytes for the single-part text/JSON header, tree, file blocks
  and JSON delimiters. It skips oversized matches and continues trying
  smaller ones. The reported total is a conservative byte-estimator bound,
  not an exact model token count or the sum of displayed block estimates.
  A saved profile enforces the same cumulative estimated limit at export.
- No matching files or no files fitting the budget means an empty proposal,
  never a full-repository fallback. The report includes all matching
  candidates, reasons, selection flags and skip-reason counts, but no source
  excerpts or absolute repository path. The task terms and relative paths
  are still private metadata; review before sharing the report.
- Each scan reads eligible files one at a time and reuses the safe traversal,
  ignore, size and secret checks. Binary/unreadable files, profile/snapshot
  metadata, destination output families, and recognized prior RepoScrape
  exports are excluded. The export itself revalidates files and budgets.
- Recommendations are heuristic, not semantic search, dependency analysis
  or a guarantee of completeness. The budget covers a single estimated
  export, not model-aware tokenization, multipart overhead, delta metadata or
  API message framing. These modes remain available for explicit exports
  through the existing planner. Changed files can make a previous estimate
  stale; use the final export's token limit. A changed recommended selection
  also requires a new full baseline before using incremental exports.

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

## Saved context profiles

Profiles are portable local JSON files ending in `.reposcrape-profile.json`. They contain only export settings: literal repository-relative file and directory selectors, format, part count, maximum input file size, token limits, tokenizer, overflow policy, and manifest preference. No source content, repository location, output destination, API keys, or credentials are required or stored. Filenames themselves can be sensitive, so review profiles before sharing them.

Create a focused profile once, then reuse it for repeated reviews:

```powershell
uv run --locked reposcrape --save-profile .reposcrape/review.reposcrape-profile.json --include-dir src --include-file README.md --max-tokens 8000 --max-total-tokens 24000 --oversized split --manifest

uv run --locked reposcrape --repo . --out ../review.txt --profile .reposcrape/review.reposcrape-profile.json
```

Saving a profile writes settings only; do not provide `--repo` or `--out` with `--save-profile`. Loading a profile supplies all export settings. For clarity and to avoid accidental scope expansion, individual settings cannot be combined with `--profile`; edit or save another profile instead. Use `--overwrite-profile` with `--save-profile` to explicitly replace an existing valid profile. Unknown schemas, invalid fields, linked files, and profiles exceeding 1 MiB are rejected.

A profile created from GUI selection stores a snapshot of exact file IDs. A profile created with CLI directory selectors includes currently eligible descendants when exported. Loading such a profile in the GUI preserves the recursive selectors until you apply a new exact selection from the browser. Missing or newly excluded files are reported; a wholly ineligible selected scope fails closed. Full-repository profiles are supported explicitly. Profile files and the `.reposcrape` directory are excluded from exports, including full-repository exports.

Python API:

```python
from reposcrape.profiles import ContextProfile, load_profile, save_profile
from reposcrape.scraper import scrape_repo

profile = ContextProfile(
    include_dirs=("src",),
    include_files=("README.md",),
    max_tokens=8000,
    max_total_tokens=24000,
    manifest=True,
)
path = save_profile(".reposcrape/review.reposcrape-profile.json", profile)
written = scrape_repo(".", "../review.txt", **load_profile(path).export_kwargs())
```

## Model-specific token counting

The default `estimate` tokenizer remains dependency-free. For exact counts of serialized context text under a supported OpenAI encoding, install/use the optional locked extra:

```powershell
uv sync --locked --extra model-tokens --python 3.12
uv run --locked --extra model-tokens reposcrape --repo . --out ../focused.json --format json --include-dir src --tokenizer model:gpt-4o --max-tokens 8000 --max-total-tokens 24000 --oversized split --manifest
```

For desktop model mode, launch with `uv run --locked --extra model-tokens reposcrape` and choose an appropriate tokenizer. Supported selector forms:

| Tokenizer | Meaning |
| --- | --- |
| `estimate` | Default, ceil(serialized UTF-8 bytes / 4). |
| `model:gpt-4o` | Resolve a model name using the installed tiktoken model mapping. |
| `encoding:o200k_base` | Choose an explicit tiktoken encoding. |
| `encoding:cl100k_base` | Choose a different explicit encoding. |

The optional tiktoken backend may download public tokenizer vocabulary data on first use and cache it locally; install/warm it up before offline use. Repository contents are tokenized locally and are never submitted to an LLM or API. An unavailable backend or unrecognized model/encoding fails explicitly; it does not silently fall back to estimates. This supports tiktoken encodings, not arbitrary providers' private tokenizers.

Model mode counts each complete, serialized output part (including headers, separators, JSON escaping and chunk metadata) using the selected encoding. It does not include API message framing, system prompts, conversation history or model response tokens. Final parts are re-counted before publication; the packer may conservatively reject difficult budgets rather than exceed them. Counting uses one serialized part at a time and enforces a 32 MiB per-part materialization cap in model mode; reduce the selection or use more parts for very large outputs. The default estimator continues streaming. Browser statistics remain inexpensive metadata estimates until an export runs.

Use `--max-total-tokens N` (API: `max_total_tokens=N`) to cap the sum of all context parts. It works with either tokenizer and fixed-part or token-budget export. If a plan exceeds the cumulative limit, it fails before replacing any outputs; no selected source is silently truncated or removed to satisfy the total. Allow headroom for input framing and response tokens. The progress log and optional manifest report each part's serialized bytes and token count, the total, and tokenizer/encoding attribution. The manifest itself is not counted as context.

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

In default estimate mode, the estimate is `ceil(UTF-8 bytes / 4)`, including serialized file blocks and headers. It is **not model-specific tokenization** and cannot guarantee a provider's actual context limit. Allow additional space for prompts, conversation history and output. Token-budget mode automatically chooses up to 50 parts. Choose an overflow policy with `--oversized` (Python API: `oversized=`):

| Policy | Behavior |
|---|---|
| `error` (default) | Reject a file that cannot fit into a part. |
| `skip` | Exclude oversized formatted file blocks, prune their paths from the tree, and report the reason. |
| `split` | Divide permitted UTF-8 text into explicitly numbered chunks, retaining all normalized source characters. |

The input byte cap and secret checks always run first; none of these policies permits reading an oversized or sensitive input file. Skip/split use the continuation-header capacity, including serialization overhead; model mode measures serialized continuation candidates with the selected encoding. An oversized tree, a budget too small for even a chunk, or a plan requiring more than 50 parts still fails before publication. The `--max-tokens` budget is **per part**. Set `--max-total-tokens` for a separate cumulative limit.

Text chunks use a `[RepoScrape chunk N/M]` line below the normal path separator. Text framing adds newlines as in the existing text format, so use JSON for exact reconstruction. JSON chunk records retain the original `path` and add integer `chunk` and `chunks` fields. Concatenate `content` in chunk order to reconstruct the normalized source. Manifest entries include the same chunk indices. Whole-file records retain their existing shape. Each part is independently parseable; the existing schema identifiers are unchanged.

## Development

```bash
uv sync --locked --python 3.12
uv run --locked pytest --cov
uv run --locked --extra model-tokens pytest tests/test_tokenization.py -v
uv run --locked ruff check .
uv run --locked ruff format --check .
uv lock --check
uv build --no-sources
```

See [architecture and testing](docs/ARCHITECTURE.md), [changelog](CHANGELOG.md), and [license](LICENSE).

## Roadmap

Phase 2 (v0.2.0) delivered interactive file selection. Phase 3 (v0.3.0) added saved profiles and model-aware token budgets. Phase 4 (v0.4.0) added incremental exports and snapshots. Phase 5 (v0.5.0) adds task-driven context recommendations. Future work may include dependency-aware recommendations, context caching and integrations. All export modes remain local; RepoScrape does not transmit content to an LLM or API.
