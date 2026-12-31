# Architecture and tests

RepoScrape keeps presentation separate from its standard-library-only export API.

```mermaid
flowchart TD
  GUI[Desktop GUI] --> SELECT[Metadata index and selection snapshot]
  SELECT --> API[scrape_repo]
  GUI --> API
  CLI[Headless CLI] --> API
  API --> DISC[Safe discovery and ignore matcher]
  DISC --> FILTER[Explicit allowlist or full export]
  FILTER --> READ[Bounded per-file reader and secret screening]
  READ --> SPOOL[Temporary permitted-content spool + metadata]
  SPOOL --> PLAN[Tree and fixed-count / token-budget plan]
  PLAN --> WRITE[Staged text / JSON / manifest writer]
  WRITE --> OUTPUT[Publish output files]
```

## Modules

| Module | Responsibility |
| --- | --- |
| `safety.py` | Sensitive paths/content, link/reparse-point checks and safe regular files |
| `ignore_loader.py` | Scoped Git-style ignore rules and root overrides |
| `discovery.py` | Shared deterministic traversal, hard exclusions, skip reporting |
| `file_reader.py` | Bounded UTF-8 reads and status classification; legacy list API |
| `structure_builder.py` | Tree rendering from the discovered inventory |
| `export_plan.py` | Temporary block spool, split planning, cancellation, JSON/manifest serialization |
| `output_writer.py` | Legacy text helpers, output-family exclusions, collision checks, staged publication |
| `scraper.py` | Public orchestration API, progress and common validation |
| `selection/index.py`, `selection/manager.py`, `selection/filters.py` | Safe metadata index, selection state, search and extension filters |
| `selection/browser.py`, `selection/scope.py` | Desktop preview/apply workflow and shared repo-relative allowlist |
| `gui.py` | Tkinter main thread and worker communicating through a queue |
| `__main__.py` | Argparse CLI and lazy GUI launch |

The main pipeline walks the repository once, reads at most the configured limit plus one byte per file, then spools screened file blocks in a private temporary directory. It retains path and size metadata rather than every file's content in RAM. Spooling uses local disk space and temporary output copies. Cleanup occurs on normal completion, handled exceptions and cancellation; abrupt process termination or system failure can leave temporary data behind. The tree is generated from permitted entries, not a second filesystem walk.

Selected exports compare IDs against the current discovery inventory before the content reader runs. Directory selectors match whole path components. The GUI uses exact file snapshots; newly created files do not expand an applied selection. Discovery and reads still enforce all safety exclusions; the tree is pruned to admitted files and their ancestors. Metadata-only manifests may describe unselected files.

An oversized token-budget block is kept as a whole by default (planning then errors if it cannot fit). Optional skip and split policies operate during per-file spooling. Split mode first screens the entire permitted input, then uses encoded block sizes to locate Unicode-safe chunk boundaries. JSON escapes and chunk metadata count toward the budget; the writer never splits a serialized block. The original 50-part cap remains in force.

The legacy `collect_files()`, `build_structure()` and `write_output()` APIs remain available; the compatibility list API is intentionally not a bounded whole-repository memory interface.

## Test groups

| Test file(s) | Purpose |
| --- | --- |
| `test_ignore_loader.py`, `test_structure_builder.py`, `test_file_reader.py` | Matching, tree and reading contracts |
| `test_output_writer.py`, `test_scraper.py`, `test_regression.py` | Original text and orchestration contracts |
| `test_hardening.py` | Secrets, bounded reads, links/cycles, output collision, nested ignore, CLI |
| `test_export_plan.py` | Estimated budgets, manifests, cancellation, bounded-memory regression |
| `test_json_export.py` | JSON schema, multipart serialization, budget and repeat export |
| `tests/selection/` | Metadata indexing, filters, snapshot selection, safety revalidation and CLI/API integration |
| `test_budget_overflow.py` | Oversized policy validation, skip manifests, Unicode/JSON reconstruction, hard safety limits |
| `test_entrypoints.py` | CLI dispatch, errors, version and JSON/manifest options |

Run a group with `uv run --locked pytest tests/test_hardening.py -v`. The original 27 tests remain unchanged. The CI workflow executes the entire suite plus lint, formatting, packaging and CLI smoke checks on Windows and Linux with Python 3.12. Symlink creation tests skip only when the platform lacks permission to create the test symlinks. Interactive GUI behavior should also be smoke-tested on a desktop.

## Future work

Future work includes saved selections, precise model tokenizers, incremental exports and relevance recommendations. Preserve safety checks and explicit scope, and avoid introducing network calls into the local export pipeline.

## Desktop acceptance checklist

1. Launch the GUI on Windows with `uv run --locked reposcrape`.
2. Choose a repository and output path, open the browser, clear all, select a
   directory and deselect one file. Try search, extension filtering and preview.
3. Apply the selection and export selected files with a manifest. Verify context
   and tree omit all unselected files and the manifest reports their status.
4. Reopen the browser and verify the selection is restored. Canceling the browser
   must not alter the previously applied selection.
5. Change the output path or input byte limit; verify selected export is disabled
   until a new selection is applied.
6. Try a small token budget with error, skip and split; verify byte-size estimates,
   chunk labels and no partial publication on errors or cancellation.
7. Verify full export still works and asks before disregarding an applied selection.
