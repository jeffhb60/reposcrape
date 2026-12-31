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
from reposcrape.profiles import PROFILE_SUFFIX, ContextProfile, load_profile, save_profile
from reposcrape.recommendations import DEFAULT_RECOMMEND_BUDGET
from reposcrape.safety import DEFAULT_MAX_FILE_BYTES
from reposcrape.scraper import scrape_repo
from reposcrape.selection.browser import SelectionBrowser
from reposcrape.snapshots import SUFFIX, snapshot_path, validate_new_snapshot


class RepoScrapeGUI:
    """Desktop GUI with the same safety and budgeting options as the CLI."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        root.title(f"RepoScrape v{__version__}")
        root.minsize(820, 690)
        self.repo_var = tk.StringVar()
        self.output_var = tk.StringVar(value="repo_scrape.txt")
        self.parts_var = tk.StringVar(value="1")
        self.max_bytes_var = tk.StringVar(value=str(DEFAULT_MAX_FILE_BYTES))
        self.token_var = tk.StringVar()
        self.total_token_var = tk.StringVar()
        self.tokenizer_var = tk.StringVar(value="estimate")
        self.manifest_var = tk.BooleanVar(value=False)
        self.format_var = tk.StringVar(value="text")
        self.status_var = tk.StringVar(value="Ready")
        self.oversized_var = tk.StringVar(value="error")
        self.selection_var = tk.StringVar(value="No file selection applied")
        self.since_path: str | None = None
        self.snapshot_path: str | None = None
        self.snapshot_status = tk.StringVar(value="Full export; no snapshot")
        self.selected_paths: tuple[str, ...] | None = None
        self.selected_dirs: tuple[str, ...] | None = None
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
        frame.rowconfigure(13, weight=1)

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
        ttk.Label(frame, text="Token budget / part:").grid(row=4, column=0, sticky=tk.W, pady=4)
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
        ttk.Label(frame, text="Total token limit:").grid(row=7, column=0, sticky=tk.W, pady=4)
        ttk.Entry(frame, textvariable=self.total_token_var, width=16).grid(
            row=7, column=1, sticky=tk.W, padx=6
        )
        ttk.Label(frame, text="Optional; across all parts").grid(row=7, column=2, sticky=tk.W)
        ttk.Label(frame, text="Tokenizer:").grid(row=8, column=0, sticky=tk.W, pady=4)
        ttk.Combobox(
            frame,
            textvariable=self.tokenizer_var,
            values=("estimate", "model:gpt-4o", "encoding:o200k_base", "encoding:cl100k_base"),
            width=27,
        ).grid(row=8, column=1, sticky=tk.W, padx=6)
        ttk.Label(frame, text="Model mode requires tiktoken").grid(row=8, column=2, sticky=tk.W)
        self.load_button = ttk.Button(frame, text="Load Profile...", command=self._load_profile)
        self.load_button.grid(row=9, column=0, sticky=tk.EW, pady=4)
        self.save_button = ttk.Button(frame, text="Save Profile...", command=self._save_profile)
        self.save_button.grid(row=9, column=1, sticky=tk.W, padx=6, pady=4)
        self.snapshot_button = ttk.Button(
            frame, text="Incremental Options...", command=self._snapshot_options
        )
        self.snapshot_button.grid(row=10, column=0, sticky=tk.EW, pady=4)
        ttk.Label(frame, textvariable=self.snapshot_status).grid(
            row=10, column=1, columnspan=2, sticky=tk.W, padx=6
        )
        self.selection_button = ttk.Button(
            frame, text="Browse and Select Files", command=self._open_selection
        )
        self.selection_button.grid(row=11, column=0, sticky=tk.EW, pady=6)
        ttk.Label(frame, textvariable=self.selection_var).grid(
            row=11, column=1, columnspan=2, sticky=tk.W, padx=6
        )
        self.run_button = ttk.Button(
            frame, text="Export Entire Repository", command=self._start_full_export
        )
        self.run_button.grid(row=12, column=0, sticky=tk.EW, pady=8)
        self.selected_button = ttk.Button(
            frame,
            text="Export Selected Files",
            command=lambda: self._start_scrape(selected=True),
            state=tk.DISABLED,
        )
        self.selected_button.grid(row=12, column=1, sticky=tk.EW, padx=6, pady=8)
        self.cancel_button = ttk.Button(
            frame, text="Cancel", state=tk.DISABLED, command=self._cancel
        )
        self.cancel_button.grid(row=12, column=2, sticky=tk.EW, padx=(6, 0), pady=8)
        self.log_text = scrolledtext.ScrolledText(frame, height=12, state=tk.DISABLED)
        self.log_text.grid(row=13, column=0, columnspan=3, sticky=tk.NSEW)
        ttk.Label(
            frame, textvariable=self.status_var, relief=tk.SUNKEN, anchor=tk.W, padding=(8, 3)
        ).grid(row=14, column=0, columnspan=3, sticky=tk.EW, pady=(8, 0))

    def _invalidate_selection(self, *_args) -> None:
        self.selected_paths = None
        self.selected_dirs = None
        self.selection_var.set("No file selection applied")
        self._update_actions()

    def _update_actions(self) -> None:
        self.run_button.configure(
            state=tk.DISABLED if self.running else tk.NORMAL,
            text="Export Repository Delta" if self.since_path else "Export Entire Repository",
        )
        self.snapshot_button.configure(state=tk.DISABLED if self.running else tk.NORMAL)
        self.selection_button.configure(state=tk.DISABLED if self.running else tk.NORMAL)
        self.load_button.configure(state=tk.DISABLED if self.running else tk.NORMAL)
        self.save_button.configure(state=tk.DISABLED if self.running else tk.NORMAL)
        self.selected_button.configure(
            state=tk.NORMAL if self._has_selection() and not self.running else tk.DISABLED,
            text="Export Selected Delta" if self.since_path else "Export Selected Files",
        )

    def _snapshot_options(self) -> None:
        if self.running:
            return
        dialog = tk.Toplevel(self.root)
        dialog.title("Incremental Export")
        dialog.transient(self.root)
        dialog.columnconfigure(1, weight=1)
        baseline = tk.StringVar(value=self.since_path or "")
        destination = tk.StringVar(value=self.snapshot_path or "")
        types = [("RepoScrape snapshot", "*" + SUFFIX)]

        def browse_baseline() -> None:
            if path := filedialog.askopenfilename(parent=dialog, filetypes=types):
                baseline.set(path)

        def browse_destination() -> None:
            if path := filedialog.asksaveasfilename(
                parent=dialog, filetypes=types, defaultextension=SUFFIX
            ):
                destination.set(path)

        for row, label, variable, browse in (
            (0, "Baseline (optional)", baseline, browse_baseline),
            (1, "New snapshot (optional)", destination, browse_destination),
        ):
            ttk.Label(dialog, text=label).grid(row=row, column=0, padx=8, pady=8)
            ttk.Entry(dialog, textvariable=variable, width=48).grid(row=row, column=1, sticky=tk.EW)
            ttk.Button(dialog, text="Browse...", command=browse).grid(row=row, column=2, padx=8)
            ttk.Button(dialog, text="Clear", command=lambda var=variable: var.set("")).grid(
                row=row, column=3, padx=(0, 8)
            )
        ttk.Label(
            dialog,
            text="Use the same repository and selection as the baseline. A new snapshot is "
            "never selected automatically; save only to a new filename.",
            wraplength=540,
        ).grid(row=2, column=0, columnspan=4, sticky=tk.W, padx=8, pady=8)

        def apply() -> None:
            try:
                old = baseline.get().strip() or None
                new = destination.get().strip() or None
                if old and not snapshot_path(old).is_file():
                    raise ValueError("Choose an existing baseline")
                if new:
                    validate_new_snapshot(snapshot_path(new))
            except (OSError, ValueError) as exc:
                messagebox.showerror("Snapshot Error", str(exc), parent=dialog)
                return
            self.since_path, self.snapshot_path = old, new
            self.snapshot_status.set(
                ("Delta: " + Path(old).name if old else "Full export")
                + ("; save snapshot" if new else "; no new snapshot")
            )
            self._update_actions()
            dialog.destroy()

        ttk.Button(dialog, text="Apply", command=apply).grid(row=3, column=2, pady=8)
        ttk.Button(dialog, text="Cancel", command=dialog.destroy).grid(row=3, column=3, pady=8)
        dialog.grab_set()

    def _has_selection(self) -> bool:
        return bool(self.selected_paths or self.selected_dirs)

    def _apply_selection(self, paths: tuple[str, ...]) -> None:
        self.selected_paths = paths or None
        self.selected_dirs = None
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
        try:
            recommend_budget = int(self.total_token_var.get())
            if recommend_budget < 1:
                raise ValueError
        except ValueError:
            recommend_budget = DEFAULT_RECOMMEND_BUDGET
        browser = SelectionBrowser(
            self.root,
            root,
            limit,
            output,
            on_apply=self._apply_selection,
            initial_paths=self.selected_paths,
            initial_dirs=self.selected_dirs,
            output_format=self.format_var.get(),
            recommend_budget=recommend_budget,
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

    def _current_profile(self, *, selected: bool) -> ContextProfile:
        token_text = self.token_var.get().strip()
        total_text = self.total_token_var.get().strip()
        return ContextProfile(
            include_files=self.selected_paths if selected else None,
            include_dirs=self.selected_dirs if selected else None,
            parts=int(self.parts_var.get()),
            max_file_bytes=int(self.max_bytes_var.get()),
            max_tokens=int(token_text) if token_text else None,
            max_total_tokens=int(total_text) if total_text else None,
            manifest=self.manifest_var.get(),
            output_format=self.format_var.get(),
            oversized=self.oversized_var.get(),
            tokenizer=self.tokenizer_var.get().strip(),
        )

    def _save_profile(self) -> None:
        if self.running:
            return
        selected = self._has_selection()
        if not selected and not messagebox.askyesno(
            "Save full-repository profile", "Save settings for the entire repository?"
        ):
            return
        try:
            profile = self._current_profile(selected=selected)
            path = filedialog.asksaveasfilename(
                title="Save Context Profile",
                defaultextension=PROFILE_SUFFIX,
                filetypes=[("RepoScrape profiles", "*" + PROFILE_SUFFIX)],
                confirmoverwrite=False,
            )
            if not path:
                return
            overwrite = Path(path).exists()
            if overwrite and not messagebox.askyesno(
                "Replace Profile", "Replace this saved profile?"
            ):
                return
            save_profile(path, profile, overwrite=overwrite)
            self.status_var.set(f"Saved profile: {Path(path).name}")
        except (OSError, ValueError) as exc:
            messagebox.showerror("Profile Error", str(exc))

    def _apply_profile(self, profile: ContextProfile) -> None:
        # Traces invalidate old selection while eligibility settings change.
        # Restore the loaded scope only after changing all those settings.
        self.parts_var.set(str(profile.parts))
        self.max_bytes_var.set(str(profile.max_file_bytes))
        self.token_var.set("" if profile.max_tokens is None else str(profile.max_tokens))
        self.total_token_var.set(
            "" if profile.max_total_tokens is None else str(profile.max_total_tokens)
        )
        self.manifest_var.set(profile.manifest)
        self.oversized_var.set(profile.oversized)
        self.tokenizer_var.set(profile.tokenizer)
        self.format_var.set(profile.output_format)
        self._change_format(None)
        self.selected_paths = profile.include_files
        self.selected_dirs = profile.include_dirs
        if profile.selected:
            self.selection_var.set(
                f"Profile: {len(profile.include_files or ()):,} file(s), "
                f"{len(profile.include_dirs or ()):,} subtree(s)"
            )
        else:
            self.selection_var.set("Full-repository profile")
        self._update_actions()

    def _load_profile(self) -> None:
        if self.running:
            return
        if not self.repo_var.get().strip() or not self.output_var.get().strip():
            messagebox.showerror("Profile Error", "Choose a repository and output before loading.")
            return
        path = filedialog.askopenfilename(
            title="Load Context Profile", filetypes=[("RepoScrape profiles", "*" + PROFILE_SUFFIX)]
        )
        if not path:
            return
        try:
            profile = load_profile(path)
            self._apply_profile(profile)
            self.status_var.set(f"Loaded profile: {Path(path).name}")
        except (OSError, ValueError) as exc:
            messagebox.showerror("Profile Error", str(exc))

    def _start_full_export(self) -> None:
        if self._has_selection() and not messagebox.askyesno(
            "Export Entire Repository",
            "Ignore the applied selection and export all eligible repository files?",
        ):
            return
        self._start_scrape()

    def _start_scrape(self, *, selected: bool = False) -> None:
        if self.running:
            return
        if selected and not self._has_selection():
            messagebox.showerror("Selection Required", "Apply a nonempty file selection first.")
            return
        repo = self.repo_var.get().strip()
        output = self.output_var.get().strip()
        try:
            if not repo or not output:
                raise ValueError("Select a repository root and output filename.")
            profile = self._current_profile(selected=selected)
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
            args=(repo, output, profile, self.since_path, self.snapshot_path),
        ).start()

    def _run_worker(self, repo, output, profile: ContextProfile, since=None, snapshot=None) -> None:
        try:
            written = scrape_repo(
                repo,
                output,
                progress=lambda msg: self.events.put(("log", msg)),
                cancel_event=self.cancel_event,
                **({"since": since} if since is not None else {}),
                **({"snapshot": snapshot} if snapshot is not None else {}),
                **profile.export_kwargs(),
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
