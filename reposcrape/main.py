"""Standalone launcher for RepoScrape."""

from __future__ import annotations

import tkinter as tk

from reposcrape.gui import RepoScrapeGUI


def main() -> None:
    root = tk.Tk()
    RepoScrapeGUI(root)
    root.mainloop()


if __name__ == "__main__":
    main()
