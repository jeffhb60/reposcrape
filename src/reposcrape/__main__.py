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
    parser.add_argument("--parts", type=int, default=1, help="Number of parts (1–50)")
    parser.add_argument("--max-file-bytes", type=int, default=DEFAULT_MAX_FILE_BYTES)
    options = parser.parse_args(args)
    try:
        for path in scrape_repo(
            options.repo,
            options.out,
            options.parts,
            progress=lambda msg: print(msg, file=sys.stderr),
            max_file_bytes=options.max_file_bytes,
        ):
            print(path)
    except (OSError, ValueError) as exc:
        print(f"RepoScrape: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
