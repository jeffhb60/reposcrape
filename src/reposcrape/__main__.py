"""Headless CLI, with the existing GUI launched when no arguments are given."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from reposcrape import __version__
from reposcrape.safety import DEFAULT_MAX_FILE_BYTES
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
    parser.add_argument("--repo", required=True, help="Repository root")
    parser.add_argument("--out", required=True, help="Output filename")
    split = parser.add_mutually_exclusive_group()
    split.add_argument("--parts", type=int, default=1, help="Number of parts (1–50)")
    split.add_argument("--max-tokens", type=int, help="Estimated tokens per output part")
    parser.add_argument(
        "--manifest", action="store_true", help="Write a metadata-only JSON manifest"
    )
    parser.add_argument("--max-file-bytes", type=int, default=DEFAULT_MAX_FILE_BYTES)
    parser.add_argument("--format", choices=["text", "json"], default="text")
    parser.add_argument(
        "--include-file", action="append", help="Exact repo-relative file; repeatable"
    )
    parser.add_argument("--include-dir", action="append", help="Repo-relative subtree; repeatable")
    parser.add_argument(
        "--oversized",
        choices=["error", "skip", "split"],
        default="error",
        help="Policy for files exceeding a token budget (default: error)",
    )
    options = parser.parse_args(args)
    try:
        for path in scrape_repo(
            options.repo,
            options.out,
            options.parts,
            progress=lambda msg: print(msg, file=sys.stderr),
            max_file_bytes=options.max_file_bytes,
            max_tokens=options.max_tokens,
            manifest=options.manifest,
            output_format=options.format,
            include_files=options.include_file,
            include_dirs=options.include_dir,
            oversized=options.oversized,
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
