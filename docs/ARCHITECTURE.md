# Architecture and tests

RepoScrape keeps presentation separate from its standard-library-only export API.

```mermaid
flowchart TD
  GUI[Desktop GUI] --> API[scrape_repo]
  CLI[Headless CLI] --> API
  API --> DISC[Safe discovery and ignore matcher]
  DISC --> READ[Bounded per-file reader and secret screening]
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
| `gui.py` | Tkinter main thread and worker communicating through a queue |
| `__main__.py` | Argparse CLI and lazy GUI launch |

The main pipeline walks the repository once, reads at most the configured limit plus one byte per file, then spools screened file blocks in a private temporary directory. It retains path and size metadata rather than every file's content in RAM. Spooling uses local disk space and temporary output copies. Cleanup occurs on normal completion, handled exceptions and cancellation; abrupt process termination or system failure can leave temporary data behind. The tree is generated from permitted entries, not a second filesystem walk.

The legacy `collect_files()`, `build_structure()` and `write_output()` APIs remain available; the compatibility list API is intentionally not a bounded whole-repository memory interface.

## Test groups

| Test file(s) | Purpose |
| --- | --- |
| `test_ignore_loader.py`, `test_structure_builder.py`, `test_file_reader.py` | Matching, tree and reading contracts |
| `test_output_writer.py`, `test_scraper.py`, `test_regression.py` | Original text and orchestration contracts |
| `test_hardening.py` | Secrets, bounded reads, links/cycles, output collision, nested ignore, CLI |
| `test_export_plan.py` | Estimated budgets, manifests, cancellation, bounded-memory regression |
| `test_json_export.py` | JSON schema, multipart serialization, budget and repeat export |
| `test_entrypoints.py` | CLI dispatch, errors, version and JSON/manifest options |

Run a group with `uv run --locked pytest tests/test_hardening.py -v`. The original 27 tests remain unchanged. The CI workflow executes the entire suite plus lint, formatting, packaging and CLI smoke checks on Windows and Linux with Python 3.12. Symlink creation tests skip only when the platform lacks permission to create the test symlinks. Interactive GUI behavior should also be smoke-tested on a desktop.

## Future work

Phase 2 should separate discovery metadata into a persistent or in-memory repository index and expose selected-file IDs as an explicit context request. All paths must still pass the same safety and ignore checks prior to exporting. Keep the full-repository mode and existing text/JSON contracts.
