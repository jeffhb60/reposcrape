# Architecture and tests

RepoScrape keeps presentation separate from its standard-library export API by default, with optional local model tokenization.

```mermaid
flowchart TD
  GUI[Desktop GUI] --> SELECT[Metadata index and selection snapshot]
  SELECT --> API[scrape_repo]
  GUI --> API
  CLI[Headless CLI] --> API
  PROFILE[Portable context profile] --> GUI
  PROFILE --> CLI
  PLAN --> TOK[Token count and cumulative guard]
  TOK --> WRITE
  API --> DISC[Safe discovery and ignore matcher]
  DISC --> FILTER[Explicit allowlist or full export]
  FILTER --> READ[Bounded per-file reader and secret screening]
  READ --> SPOOL[Temporary permitted-content spool + metadata]
  SPOOL --> PLAN[Tree and fixed-count / token-budget plan]
  WRITE[Staged text / JSON / manifest writer]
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
| `profiles.py` | Immutable export settings, strict versioned JSON, bounded reads and safe writes |
| `tokenization.py` | Dependency-free estimate, optional lazy tiktoken adapter and backend attribution |
| `gui.py` | Tkinter main thread and worker communicating through a queue |
| `__main__.py` | Argparse CLI and lazy GUI launch |

The main pipeline walks the repository once, reads at most the configured limit plus one byte per file, then spools screened file blocks in a private temporary directory. It retains path and size metadata rather than every file's content in RAM. Spooling uses local disk space and temporary output copies. Cleanup occurs on normal completion, handled exceptions and cancellation; abrupt process termination or system failure can leave temporary data behind. The tree is generated from permitted entries, not a second filesystem walk.

Selected exports compare IDs against the current discovery inventory before the content reader runs. Directory selectors match whole path components. The GUI uses exact file snapshots; newly created files do not expand an applied selection. Discovery and reads still enforce all safety exclusions; the tree is pruned to admitted files and their ancestors. Metadata-only manifests may describe unselected files.

An oversized token-budget block is kept as a whole by default (planning then errors if it cannot fit). Optional skip and split policies operate during per-file spooling. Split mode first screens the entire permitted input, then uses encoded block sizes to locate Unicode-safe chunk boundaries. JSON escapes and chunk metadata count toward the budget; the writer never splits a serialized block. The original 50-part cap remains in force.

Profiles use exactly the same settings validation as direct exports. The profile schema stores neither the repository nor destination; they are selected separately. File selectors are snapshots and subtree selectors are evaluated against current discovery. Loading does not read source or initialize the tokenizer until export.

The default estimate uses exact formatted UTF-8 byte lengths (not file metadata) and needs no additional materialization. Model mode counts complete serialized parts with tiktoken and bounds part materialization at 32 MiB. Candidate packing is a search heuristic: it measures actual serialized payloads, replans with final part-count metadata, then verifies all final part counts. The cumulative limit sums counts of each complete context part. No output is staged until budget checks pass. Tokenizer initialization may obtain public vocabulary data; source tokenization is local and no prompt/API framing is counted.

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
| `test_profiles.py` | Portable schema, safe replacement, revalidated selection and CLI/API profile workflow |
| `test_tokenization.py` | Full serialized part counting, optional local BPE, model budget packing, cumulative failures |
| `test_snapshots.py` | Immutable baselines, change detection, scope binding, safety, budgets, chaining and cancellation |
| `test_recommendations.py` | Local relevance scoring, budget packing, safe scanning, profile and CLI contracts |
| `test_entrypoints.py` | CLI dispatch, errors, version and JSON/manifest options |

Run a group with `uv run --locked pytest tests/test_hardening.py -v`. The original 27 tests remain unchanged. The CI workflow executes the entire suite plus lint, formatting, packaging and CLI smoke checks on Windows and Linux with Python 3.12. Symlink creation tests skip only when the platform lacks permission to create the test symlinks. Interactive GUI behavior should also be smoke-tested on a desktop.

## Future work

Future work may include dependency-aware expansion, relevance evaluation, and context caching. Preserve safety checks and explicit scope, and avoid introducing network calls into the local export pipeline.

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

Phase 3 desktop acceptance:

1. Select a repository and output, apply a selection, set per-part/total budgets and save a profile.
2. Close and reopen the GUI, choose root and output, reload the profile and verify the original scope/settings.
3. Export selected files; verify the context and manifest counts. Confirm changing root/output clears selection.
4. Relaunch with the model-token extra, select an encoding and export. Verify the tokenizer attribution in the manifest.
5. Set the total limit below the planned count and verify existing outputs are preserved.

## Phase 4: Snapshot and delta pipeline

`snapshots.py` implements the strict `reposcrape-snapshot-v1` schema. It records
the represented export state (path, normalized-content SHA-256 and status),
canonical selector scope, a hash of the resolved repository location and
lineage output families. A deterministic snapshot ID hashes the canonical
metadata. It is a corruption check, not authentication. Metadata reads are
bounded and new baselines are immutable.

The orchestrator optionally loads a baseline, checks scope/root identity and
adds its output families to discovery exclusions. The existing bounded reader
screens the entire file before fingerprinting. An unchanged fingerprint stops
processing before formatting/spooling; a newly admissible file or modified
representation goes through the normal oversize policy. The successor includes
only unchanged represented paths and files staged for delivery. Changed/skipped
paths absent from the successor are classified using discovery/skip reasons
(including ancestor exclusions); missing discovery is not proof of deletion.

The `reposcrape-delta-v1` metadata appears in the first context part and optional
manifest. Serialization, byte estimation and exact model token counting all
include the first-part metadata. Prior represented paths not in the successor
must be discarded; changed paths replace the entire file (including all chunks).
Snapshots are deliberately not portable profiles, nor Git commit IDs, nor
proof of LLM receipt. The caller explicitly selects the baseline.

The staged writer publishes context parts and manifest before the create-only
snapshot. Atomic hard-link creation protects the snapshot from a concurrent
overwrite; the existing multi-file publication is not transactional. On a
filesystem or publication error, a subset of context files may already exist
without a successor. A local filesystem supporting hard links is required.

Phase 4 desktop acceptance:
1. Export a full repository with a new snapshot using Incremental Options.
2. Edit, add and delete files; choose that baseline and a different output and
   new snapshot filename; export a delta and inspect the changed blocks and metadata.
3. Choose the successor and export again without source edits. Verify no source
   blocks, unless other eligible files changed.
4. Try the original baseline with a different scope and verify safe refusal.
5. Clear incremental options and confirm ordinary full/selected exports work.


## Phase 5: Local context recommendations

`recommendations.py` is independent of Tk and requires no model or third-party
runtime dependency. It validates a bounded task query, traverses the current
repository with the same discovery and output rules, and calls the bounded
content reader before scoring. It rejects non-text representations and known
export headers. No source fragments or embeddings are retained in the plan.

Ranking is deterministic: score = 12 × distinct filename matches + 6 ×
distinct directory matches + 4 × distinct matched task terms + capped content
frequency (up to three occurrences per term) + 8 for a fully matched filename
stem. Simple English plural normalization is heuristic. Ties favor smaller formatted
blocks, then case-folded path and exact path. Rank-first greedy packing is not
a globally optimal knapsack or semantic retrieval algorithm. It does not add
zero-relevance files. Queries are limited to 2,048 characters and 64 terms.

Planning measures each permitted block with the existing text/JSON serializer,
retains only metadata, and accounts for the first-part header plus a
conservative serialized tree cost (longest guide characters, unique path
components, and JSON escaping). JSON packing reserves one extra comma per
block. With identical source, scope and formatting, the resulting estimate
bounds a single-part selected export using the byte estimator. The actual
export rechecks safety and token budgets; the recommendation pass does not
promise exact model counts, multipart or delta overhead, or API framing.

The JSON report schema `reposcrape-recommendations-v1` exposes selected paths,
ranked candidates, match reasons, block costs, skip-reason counts and the
estimated total. It does not write context; the optional existing profile
schema freezes the selected paths and cumulative estimated limit. Empty
plans cannot be converted to profiles. GUI work runs in a cancellable worker
with queue-based result delivery. The review dialog only replaces browser
checkboxes after explicit acceptance; the browser's separate Apply Selection
action commits them to the main app. No main token settings or snapshot state
are silently changed.

Phase 5 desktop acceptance:

1. Open Browse and Select Files, then Recommend. Enter meaningful task terms
   and a finite budget. Confirm ranking and reasons.
2. Try a query with no matches and a very small budget. Confirm Use Recommended
   Files is disabled and existing checkboxes remain intact.
3. Run a recommendation and cancel or close it; verify the old selection is
   unchanged. Apply a meaningful proposal, manually adjust the checkboxes,
   then Apply Selection.
4. Export selected files with a Total token limit and a manifest; confirm the
   final exported paths and counts. Repeat with JSON format.
5. Save/reload a profile, and confirm manual full/selected exports and
   snapshot/delta exports remain available.
