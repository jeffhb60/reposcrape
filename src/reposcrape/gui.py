"""Tkinter GUI frontend for RepoScrape."""

from __future__ import annotations

import threading
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk

from reposcrape import __version__
from reposcrape.scraper import scrape_repo


class RepoScrapeGUI:
    """Desktop GUI that runs scrape_repo() on a background thread."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(f"RepoScrape v{__version__}")
        self.root.minsize(640, 440)

        self.repo_var = tk.StringVar()
        self.output_var = tk.StringVar(value="repo_scrape.txt")
        self.parts_var = tk.IntVar(value=1)
        self.status_var = tk.StringVar(value="Ready")

        self._build_ui()

    def _build_ui(self) -> None:
        frame = ttk.Frame(self.root, padding=12)
        frame.pack(fill=tk.BOTH, expand=True)
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(4, weight=1)

        # Row 0: Repository root
        ttk.Label(frame, text="Repository Root:").grid(row=0, column=0, sticky=tk.W, pady=4)
        ttk.Entry(frame, textvariable=self.repo_var).grid(
            row=0, column=1, sticky=tk.EW, padx=6, pady=4
        )
        ttk.Button(frame, text="Browse...", command=self._browse_repo).grid(row=0, column=2, pady=4)

        # Row 1: Output file
        ttk.Label(frame, text="Output File:").grid(row=1, column=0, sticky=tk.W, pady=4)
        ttk.Entry(frame, textvariable=self.output_var).grid(
            row=1, column=1, sticky=tk.EW, padx=6, pady=4
        )
        ttk.Button(frame, text="Save As...", command=self._browse_output).grid(
            row=1, column=2, pady=4
        )

        # Row 2: Split count
        ttk.Label(frame, text="Split Parts (1-50):").grid(row=2, column=0, sticky=tk.W, pady=4)
        ttk.Spinbox(frame, from_=1, to=50, textvariable=self.parts_var, width=8).grid(
            row=2, column=1, sticky=tk.W, padx=6, pady=4
        )

        # Row 3: Action button
        self.run_button = ttk.Button(frame, text="Scrape Repository", command=self._start_scrape)
        self.run_button.grid(row=3, column=0, columnspan=3, sticky=tk.EW, pady=(8, 10))

        # Row 4: Progress log pane
        self.log_text = scrolledtext.ScrolledText(frame, height=12, state=tk.DISABLED)
        self.log_text.grid(row=4, column=0, columnspan=3, sticky=tk.NSEW)

        # Status bar
        status_bar = ttk.Label(
            self.root, textvariable=self.status_var, relief=tk.SUNKEN, anchor=tk.W, padding=(8, 3)
        )
        status_bar.pack(side=tk.BOTTOM, fill=tk.X)

    def _browse_repo(self) -> None:
        selected = filedialog.askdirectory(title="Select Repository Root")
        if selected:
            self.repo_var.set(selected)

    def _browse_output(self) -> None:
        selected = filedialog.asksaveasfilename(
            title="Save Output As",
            defaultextension=".txt",
            filetypes=[("Text files", "*.txt"), ("All files", "*.*")],
        )
        if selected:
            self.output_var.set(selected)

    def _append_log(self, message: str) -> None:
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.insert(tk.END, message + "\n")
        self.log_text.see(tk.END)
        self.log_text.configure(state=tk.DISABLED)

    def _clear_log(self) -> None:
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.delete("1.0", tk.END)
        self.log_text.configure(state=tk.DISABLED)

    def _start_scrape(self) -> None:
        repo_root = self.repo_var.get().strip()
        output_name = self.output_var.get().strip()
        try:
            parts = int(self.parts_var.get())
        except (tk.TclError, ValueError):
            messagebox.showerror(
                "Invalid Input", "Split parts must be an integer between 1 and 50."
            )
            return

        if not repo_root:
            messagebox.showerror("Missing Input", "Please select a repository root directory.")
            return
        if not output_name:
            messagebox.showerror("Missing Input", "Please specify an output filename.")
            return
        if not (1 <= parts <= 50):
            messagebox.showerror("Invalid Input", "Split parts must be between 1 and 50.")
            return

        self._clear_log()
        self.run_button.configure(state=tk.DISABLED)
        self.status_var.set("Scraping...")

        thread = threading.Thread(
            target=self._run_worker,
            args=(repo_root, output_name, parts),
            daemon=True,
        )
        thread.start()

    def _run_worker(self, repo_root: str, output_name: str, parts: int) -> None:
        def _progress(msg: str) -> None:
            self.root.after(0, self._append_log, msg)

        try:
            written = scrape_repo(repo_root, output_name, parts=parts, progress=_progress)
        except Exception as exc:  # noqa: BLE001
            self.root.after(0, self._on_error, str(exc))
            return

        self.root.after(0, self._on_success, written)

    def _on_success(self, written: list[str]) -> None:
        self.run_button.configure(state=tk.NORMAL)
        self.status_var.set(f"Done — wrote {len(written)} file(s)")
        file_list = "\n".join(written)
        messagebox.showinfo("Scrape Complete", f"Wrote {len(written)} file(s):\n\n{file_list}")

    def _on_error(self, error_message: str) -> None:
        self.run_button.configure(state=tk.NORMAL)
        self.status_var.set("Error")
        self._append_log(f"ERROR: {error_message}")
        messagebox.showerror("Scrape Failed", error_message)
