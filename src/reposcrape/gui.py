"""Responsive Tkinter frontend; all worker messages pass through a queue."""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

from reposcrape import __version__
from reposcrape.export_plan import ScrapeCancelled
from reposcrape.output_writer import normalize_output_path
from reposcrape.safety import DEFAULT_MAX_FILE_BYTES
from reposcrape.scraper import scrape_repo
from reposcrape.selection.browser import SelectionBrowser


class RepoScrapeGUI:
    """Desktop GUI with the same safety and budgeting options as the CLI."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        root.title(f"RepoScrape v{__version__}")
        root.minsize(760, 600)
        self.repo_var = tk.StringVar()
        self.output_var = tk.StringVar(value="repo_scrape.txt")
        self.parts_var = tk.StringVar(value="1")
        self.max_bytes_var = tk.StringVar(value=str(DEFAULT_MAX_FILE_BYTES))
        self.token_var = tk.StringVar()
        self.manifest_var = tk.BooleanVar(value=False)
        self.format_var = tk.StringVar(value="text")
        self.status_var = tk.StringVar(value="Ready")
        self.oversized_var = tk.StringVar(value="error")
        self.selection_var = tk.StringVar(value="No file selection applied")
        self.selected_paths: tuple[str, ...] | None = None
        self.events: queue.SimpleQueue[tuple[str, object]] = queue.SimpleQueue()
        self.cancel_event = threading.Event()
        self.running = False
        self.closing = False
        self._build_ui()
        for variable in (self.repo_var, self.output_var, self.max_bytes_var, self.format_var):
            variable.trace_add("write", self._invalidate_selection)
        root.protocol("WM_DELETE_WINDOW", self._close)
        root.after(75, self._poll)

    def _build_ui(self) -> None:
        frame = ttk.Frame(self.root, padding=12)
        frame.pack(fill=tk.BOTH, expand=True)
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(9, weight=1)

        for row, label, variable, action, button_text in (
            (0, "Repository Root:", self.repo_var, self._browse_repo, "Browse..."),
            (1, "Output File:", self.output_var, self._browse_output, "Save As..."),
        ):
            ttk.Label(frame, text=label).grid(row=row, column=0, sticky=tk.W, pady=4)
            ttk.Entry(frame, textvariable=variable).grid(
                row=row, column=1, sticky=tk.EW, padx=6, pady=4
            )
            ttk.Button(frame, text=button_text, command=action).grid(row=row, column=2, pady=4)

        ttk.Label(frame, text="Split Parts (1–50):").grid(row=2, column=0, sticky=tk.W, pady=4)
        ttk.Spinbox(frame, from_=1, to=50, textvariable=self.parts_var, width=10).grid(
            row=2, column=1, sticky=tk.W, padx=6
        )
        ttk.Label(frame, text="Max file bytes:").grid(row=3, column=0, sticky=tk.W, pady=4)
        ttk.Entry(frame, textvariable=self.max_bytes_var, width=16).grid(
            row=3, column=1, sticky=tk.W, padx=6
        )
        ttk.Label(frame, text="Estimated tokens / part:").grid(row=4, column=0, sticky=tk.W, pady=4)
        ttk.Entry(frame, textvariable=self.token_var, width=16).grid(
            row=4, column=1, sticky=tk.W, padx=6
        )
        ttk.Label(frame, text="Optional; parts must be 1").grid(row=4, column=2, sticky=tk.W)
        ttk.Checkbutton(frame, text="Write JSON manifest", variable=self.manifest_var).grid(
            row=5, column=1, sticky=tk.W, padx=6, pady=4
        )
        choice = ttk.Combobox(
            frame, values=("text", "json"), textvariable=self.format_var, state="readonly", width=8
        )
        choice.grid(row=5, column=2, sticky=tk.W)
        choice.bind("<<ComboboxSelected>>", self._change_format)
        ttk.Label(frame, text="Oversized budget blocks:").grid(row=6, column=0, sticky=tk.W)
        ttk.Combobox(
            frame,
            values=("error", "skip", "split"),
            textvariable=self.oversized_var,
            state="readonly",
            width=10,
        ).grid(row=6, column=1, sticky=tk.W, padx=6)
        self.selection_button = ttk.Button(
            frame, text="Browse and Select Files", command=self._open_selection
        )
        self.selection_button.grid(row=7, column=0, sticky=tk.EW, pady=6)
        ttk.Label(frame, textvariable=self.selection_var).grid(
            row=7, column=1, columnspan=2, sticky=tk.W, padx=6
        )
        self.run_button = ttk.Button(
            frame, text="Export Entire Repository", command=self._start_full_export
        )
        self.run_button.grid(row=8, column=0, sticky=tk.EW, pady=8)
        self.selected_button = ttk.Button(
            frame,
            text="Export Selected Files",
            command=lambda: self._start_scrape(selected=True),
            state=tk.DISABLED,
        )
        self.selected_button.grid(row=8, column=1, sticky=tk.EW, padx=6, pady=8)
        self.cancel_button = ttk.Button(
            frame, text="Cancel", state=tk.DISABLED, command=self._cancel
        )
        self.cancel_button.grid(row=8, column=2, sticky=tk.EW, padx=(6, 0), pady=8)
        self.log_text = scrolledtext.ScrolledText(frame, height=12, state=tk.DISABLED)
        self.log_text.grid(row=9, column=0, columnspan=3, sticky=tk.NSEW)
        ttk.Label(
            frame, textvariable=self.status_var, relief=tk.SUNKEN, anchor=tk.W, padding=(8, 3)
        ).grid(row=10, column=0, columnspan=3, sticky=tk.EW, pady=(8, 0))

    def _invalidate_selection(self, *_args) -> None:
        self.selected_paths = None
        self.selection_var.set("No file selection applied")
        self._update_actions()

    def _update_actions(self) -> None:
        self.run_button.configure(state=tk.DISABLED if self.running else tk.NORMAL)
        self.selection_button.configure(state=tk.DISABLED if self.running else tk.NORMAL)
        self.selected_button.configure(
            state=tk.NORMAL if self.selected_paths and not self.running else tk.DISABLED
        )

    def _apply_selection(self, paths: tuple[str, ...]) -> None:
        self.selected_paths = paths or None
        self.selection_var.set(f"{len(paths):,} file(s) selected" if paths else "No files selected")
        self._update_actions()

    def _open_selection(self) -> None:
        if self.running:
            return
        try:
            root = self.repo_var.get().strip()
            limit = int(self.max_bytes_var.get())
            output = self.output_var.get().strip()
            if not root or not Path(root).expanduser().is_dir() or limit < 1 or not output:
                raise ValueError("Select a repository, output filename and positive file limit.")
            output = normalize_output_path(output, self.format_var.get())
        except ValueError as exc:
            messagebox.showerror("Invalid Input", str(exc))
            return
        browser = SelectionBrowser(
            self.root,
            root,
            limit,
            output,
            on_apply=self._apply_selection,
            initial_paths=self.selected_paths,
        )
        browser.transient(self.root)
        browser.grab_set()

    def _browse_repo(self) -> None:
        if selected := filedialog.askdirectory(title="Select Repository Root"):
            self.repo_var.set(selected)

    def _change_format(self, _event: object) -> None:
        name = self.output_var.get().strip()
        if name:
            self.output_var.set(
                str(Path(name).with_suffix(".json" if self.format_var.get() == "json" else ".txt"))
            )

    def _browse_output(self) -> None:
        if selected := filedialog.asksaveasfilename(
            title="Save Output As",
            defaultextension=".json" if self.format_var.get() == "json" else ".txt",
            filetypes=[("JSON files", "*.json"), ("Text files", "*.txt"), ("All files", "*.*")],
        ):
            self.output_var.set(selected)

    def _append_log(self, message: str) -> None:
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.insert(tk.END, message + "\n")
        self.log_text.see(tk.END)
        self.log_text.configure(state=tk.DISABLED)

    def _start_full_export(self) -> None:
        if self.selected_paths and not messagebox.askyesno(
            "Export Entire Repository",
            "Ignore the applied selection and export all eligible repository files?",
        ):
            return
        self._start_scrape()

    def _start_scrape(self, *, selected: bool = False) -> None:
        if self.running:
            return
        if selected and not self.selected_paths:
            messagebox.showerror("Selection Required", "Apply a nonempty file selection first.")
            return
        paths = self.selected_paths if selected else None
        repo = self.repo_var.get().strip()
        output = self.output_var.get().strip()
        try:
            parts = int(self.parts_var.get())
            max_bytes = int(self.max_bytes_var.get())
            token_text = self.token_var.get().strip()
            max_tokens = int(token_text) if token_text else None
            if not 1 <= parts <= 50 or max_bytes < 1:
                raise ValueError("Parts must be 1–50; max file bytes must be positive.")
            if max_tokens is not None and (max_tokens < 1 or parts != 1):
                raise ValueError("Enter a positive token budget with parts set to 1.")
            if not repo or not output:
                raise ValueError("Select a repository root and output filename.")
            oversized = self.oversized_var.get()
            if max_tokens is None and oversized != "error":
                raise ValueError("Skip or split requires an estimated token budget.")
        except ValueError as exc:
            messagebox.showerror("Invalid Input", str(exc))
            return

        self.log_text.configure(state=tk.NORMAL)
        self.log_text.delete("1.0", tk.END)
        self.log_text.configure(state=tk.DISABLED)
        self.cancel_event.clear()
        self.running = True
        self._update_actions()
        self.cancel_button.configure(state=tk.NORMAL)
        self.status_var.set("Scraping...")
        threading.Thread(
            target=self._run_worker,
            args=(
                repo,
                output,
                parts,
                max_bytes,
                max_tokens,
                self.manifest_var.get(),
                self.format_var.get(),
                paths,
                oversized,
            ),
        ).start()

    def _run_worker(
        self,
        repo,
        output,
        parts,
        max_bytes,
        max_tokens,
        manifest,
        output_format,
        paths,
        oversized,
    ) -> None:
        try:
            written = scrape_repo(
                repo,
                output,
                parts,
                progress=lambda msg: self.events.put(("log", msg)),
                max_file_bytes=max_bytes,
                max_tokens=max_tokens,
                manifest=manifest,
                output_format=output_format,
                cancel_event=self.cancel_event,
                include_files=paths,
                oversized=oversized,
            )
        except ScrapeCancelled:
            self.events.put(("cancelled", "Cancelled before publication"))
        except Exception as exc:  # noqa: BLE001
            self.events.put(("error", str(exc)))
        else:
            self.events.put(("success", written))

    def _cancel(self) -> None:
        self.cancel_event.set()
        self.status_var.set("Cancelling...")
        self.cancel_button.configure(state=tk.DISABLED)

    def _close(self) -> None:
        if self.running:
            self.closing = True
            self._cancel()
        else:
            self.root.destroy()

    def _poll(self) -> None:
        # Keep the UI responsive even when an export reports many skipped files.
        for _ in range(200):
            try:
                event, payload = self.events.get_nowait()
            except queue.Empty:
                break
            if event == "log":
                self._append_log(str(payload))
                continue
            self.running = False
            self._update_actions()
            self.cancel_button.configure(state=tk.DISABLED)
            if self.closing:
                self.root.destroy()
                return
            if event == "success":
                self.status_var.set("Done")
                messagebox.showinfo("Scrape Complete", "\n".join(payload))
            elif event == "cancelled":
                self.status_var.set("Cancelled")
                self._append_log(str(payload))
            else:
                self.status_var.set("Error")
                self._append_log(str(payload))
                messagebox.showerror("Scrape Failed", str(payload))
        self.root.after(75, self._poll)
