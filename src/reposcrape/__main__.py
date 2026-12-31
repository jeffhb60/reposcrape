"""Headless CLI, with the existing GUI launched when no arguments are given."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence

from reposcrape import __version__
from reposcrape.profiles import ContextProfile, load_profile, save_profile
from reposcrape.recommendations import recommend_context
from reposcrape.scraper import scrape_repo


def launch_gui() -> None:
    import tkinter as tk

    from reposcrape.gui import RepoScrapeGUI

    root = tk.Tk()
    RepoScrapeGUI(root)
    root.mainloop()


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args == ["--gui"]:
        launch_gui()
        return 0
    parser = argparse.ArgumentParser(description="Export local repository context.")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--repo", help="Repository root (required for export or recommendation)")
    parser.add_argument("--out", help="Output filename (also used for recommendation exclusions)")
    split = parser.add_mutually_exclusive_group()
    split.add_argument("--parts", type=int, help="Number of parts (1–50)")
    split.add_argument("--max-tokens", type=int, help="Token budget per output part")
    parser.add_argument(
        "--manifest", action="store_true", default=None, help="Write a metadata-only JSON manifest"
    )
    parser.add_argument("--max-file-bytes", type=int)
    parser.add_argument("--format", choices=["text", "json"])
    parser.add_argument(
        "--include-file", action="append", help="Exact repo-relative file; repeatable"
    )
    parser.add_argument("--include-dir", action="append", help="Repo-relative subtree; repeatable")
    parser.add_argument(
        "--oversized",
        choices=["error", "skip", "split"],
        help="Policy for files exceeding a token budget (default: error)",
    )
    parser.add_argument("--max-total-tokens", type=int, help="Maximum tokens across all parts")
    parser.add_argument("--tokenizer", help="estimate (default), model:<name>, encoding:<name>")
    profiles = parser.add_mutually_exclusive_group()
    profiles.add_argument("--profile", help="Load a saved .reposcrape-profile.json")
    profiles.add_argument("--save-profile", help="Save settings only; no context export")
    parser.add_argument("--overwrite-profile", action="store_true", help="Replace a valid profile")
    parser.add_argument("--since", help="Export changes since a saved .reposcrape-snapshot.json")
    parser.add_argument("--snapshot", help="Write a new immutable export baseline after success")
    parser.add_argument("--recommend", metavar="TASK", help="Recommend files; no context export")
    parser.add_argument("--recommend-budget", type=int, help="Estimated single-part token budget")
    options = parser.parse_args(args)
    explicit = {
        key: value
        for key, value in {
            "parts": options.parts,
            "max_file_bytes": options.max_file_bytes,
            "max_tokens": options.max_tokens,
            "max_total_tokens": options.max_total_tokens,
            "manifest": options.manifest,
            "output_format": options.format,
            "include_files": options.include_file,
            "include_dirs": options.include_dir,
            "oversized": options.oversized,
            "tokenizer": options.tokenizer,
        }.items()
        if value is not None
    }
    if options.overwrite_profile and not options.save_profile:
        parser.error("--overwrite-profile requires --save-profile")
    if options.recommend is not None:
        if not options.repo or not options.out or options.recommend_budget is None:
            parser.error("--recommend requires --repo, --out and --recommend-budget")
        if (
            options.profile
            or options.since
            or options.snapshot
            or any(
                key in explicit
                for key in ("parts", "max_tokens", "max_total_tokens", "oversized", "tokenizer")
            )
        ):
            parser.error(
                "Recommendation mode does not accept profile loading, splitting, "
                "tokenizer or snapshot options"
            )
        try:
            plan = recommend_context(
                options.repo,
                options.out,
                options.recommend,
                options.recommend_budget,
                **{key: value for key, value in explicit.items() if key != "manifest"},
                progress=lambda msg: print(msg, file=sys.stderr),
            )
            print(json.dumps(plan.report(), ensure_ascii=True, indent=2))
            if options.save_profile:
                saved = save_profile(
                    options.save_profile,
                    plan.to_profile(manifest=bool(options.manifest)),
                    overwrite=options.overwrite_profile,
                )
                print(f"Saved recommendation profile: {saved}", file=sys.stderr)
        except KeyboardInterrupt:
            print("RepoScrape: cancelled", file=sys.stderr)
            return 130
        except (OSError, ValueError) as exc:
            print(f"RepoScrape: {exc}", file=sys.stderr)
            return 1
        return 0
    if options.recommend_budget is not None:
        parser.error("--recommend-budget requires --recommend")
    if options.profile and explicit:
        parser.error("--profile supplies export settings; do not combine with individual settings")
    if options.save_profile:
        if options.repo or options.out or options.since or options.snapshot:
            parser.error(
                "--save-profile saves settings only; omit --repo, --out, --since and --snapshot"
            )
    elif not options.repo or not options.out:
        parser.error("--repo and --out are required for export")
    try:
        profile = load_profile(options.profile) if options.profile else ContextProfile(**explicit)
        if options.save_profile:
            print(save_profile(options.save_profile, profile, overwrite=options.overwrite_profile))
            return 0
        for path in scrape_repo(
            options.repo,
            options.out,
            progress=lambda msg: print(msg, file=sys.stderr),
            since=options.since,
            snapshot=options.snapshot,
            **profile.export_kwargs(),
        ):
            print(path)
    except KeyboardInterrupt:
        print("RepoScrape: cancelled", file=sys.stderr)
        return 130
    except (OSError, ValueError) as exc:
        print(f"RepoScrape: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
