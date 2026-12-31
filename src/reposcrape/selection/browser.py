"""Interactive metadata browser with explicit selection application."""

import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk

from reposcrape.file_reader import read_entry
from reposcrape.output_writer import output_exclusion
from reposcrape.recommendations import DEFAULT_RECOMMEND_BUDGET
from reposcrape.selection import SelectionManager, build_index, filter_files
from reposcrape.selection.recommendation_dialog import RecommendationDialog
from reposcrape.selection.scope import ExportSelection


class SelectionBrowser(tk.Toplevel):
    """Inspect candidates and apply an immutable snapshot of selected file IDs."""

    def __init__(
        self,
        parent,
        root,
        limit,
        output,
        *,
        on_apply,
        initial_paths=None,
        initial_dirs=None,
        output_format="text",
        recommend_budget=DEFAULT_RECOMMEND_BUDGET,
    ):
        super().__init__(parent)
        self.title("Repository file selection")
        self.geometry("1000x650")
        self.root_path = Path(root).expanduser().resolve()
        self.limit = limit
        self.output = output
        self.output_format = output_format
        self.recommend_budget = recommend_budget
        self.events = queue.SimpleQueue()
        self.stop = threading.Event()
        self.files = ()
        self.manager = SelectionManager(())
        self.query = tk.StringVar(self)
        self.extension = tk.StringVar(self, value="All")
        self.status = tk.StringVar(self, value="Scanning...")
        self.preview_id = 0
        self.on_apply = on_apply
        self.initial_selection = ExportSelection.create(initial_paths, initial_dirs)
        self.scan_complete = False
        self.preview_active = False
        self.pending_preview = None
        self.protocol("WM_DELETE_WINDOW", self.close)
        bar = ttk.Frame(self, padding=8)
        bar.pack(fill=tk.X)
        ttk.Label(bar, text="Search:").pack(side=tk.LEFT)
        ttk.Entry(bar, textvariable=self.query).pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.extensions = ttk.Combobox(bar, textvariable=self.extension, state="readonly", width=14)
        self.extensions.pack(side=tk.LEFT, padx=5)
        ttk.Button(bar, text="Select all", command=lambda: self.select_all(True)).pack(side=tk.LEFT)
        ttk.Button(bar, text="Clear all", command=lambda: self.select_all(False)).pack(side=tk.LEFT)
        self.recommend_button = ttk.Button(
            bar, text="Recommend...", command=self.open_recommendations, state=tk.DISABLED
        )
        self.recommend_button.pack(side=tk.LEFT, padx=(5, 0))
        panes = ttk.Panedwindow(self, orient=tk.HORIZONTAL)
        panes.pack(fill=tk.BOTH, expand=True, padx=8)
        left = ttk.Frame(panes)
        right = ttk.Frame(panes)
        panes.add(left, weight=1)
        panes.add(right, weight=1)
        self.tree = ttk.Treeview(left, columns=("bytes",), selectmode="browse")
        self.tree.heading("#0", text="Repository / selection")
        self.tree.heading("bytes", text="Bytes")
        self.tree.column("bytes", width=85, stretch=False)
        scroll = ttk.Scrollbar(left, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.tree.pack(fill=tk.BOTH, expand=True)
        self.tree.bind("<Double-1>", self.toggle)
        self.tree.bind("<space>", self.toggle)
        self.tree.bind("<<TreeviewSelect>>", self.request_preview)
        self.preview = tk.Text(right, wrap="none", state=tk.DISABLED)
        scroll = ttk.Scrollbar(right, orient=tk.VERTICAL, command=self.preview.yview)
        self.preview.configure(yscrollcommand=scroll.set)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.preview.pack(fill=tk.BOTH, expand=True)
        ttk.Label(
            self,
            text="Double-click or Space to toggle. Filters preserve selection. "
            "Apply the selection to enable selected-file export.",
            padding=8,
        ).pack(fill=tk.X)
        ttk.Label(self, textvariable=self.status, padding=8).pack(fill=tk.X)
        buttons = ttk.Frame(self, padding=8)
        buttons.pack(fill=tk.X)
        ttk.Button(buttons, text="Cancel", command=self.close).pack(side=tk.RIGHT)
        self.apply_button = ttk.Button(
            buttons, text="Apply Selection", state=tk.DISABLED, command=self.apply
        )
        self.apply_button.pack(side=tk.RIGHT, padx=6)
        self.query.trace_add("write", lambda *_: self.render())
        self.extension.trace_add("write", lambda *_: self.render())
        threading.Thread(target=self.scan, daemon=True).start()
        self.after(75, self.poll)

    def checkpoint(self):
        if self.stop.is_set():
            raise InterruptedError

    def scan(self):
        try:
            files = build_index(
                self.root_path,
                max_file_bytes=self.limit,
                excluded=output_exclusion(self.output),
                checkpoint=self.checkpoint,
            )
            self.events.put(("scan", files))
        except Exception as exc:  # noqa: BLE001
            self.events.put(("error", str(exc)))

    def render(self):
        if not self.scan_complete:
            return
        opened = {item for item in self.walk() if self.tree.item(item, "open")}
        self.tree.delete(*self.tree.get_children())
        ext = self.extension.get()
        selected = set(self.manager.selected_paths)
        for file in filter_files(
            self.files,
            query=self.query.get(),
            extensions=None if ext == "All" else ["" if ext == "(none)" else ext],
        ):
            parent = ""
            parts = file.path.strip("/").split("/")
            for part in parts[:-1]:
                directory = parent + "/" + part
                if not self.tree.exists(directory):
                    state = self.manager.directory_state(directory)
                    mark = {"all": "[x]", "partial": "[-]", "none": "[ ]"}[state]
                    self.tree.insert(
                        parent,
                        "end",
                        iid=directory,
                        text=f"{mark} {part}",
                        open=directory in opened,
                        tags=("directory",),
                    )
                parent = directory
            mark = "[x]" if file.path in selected else "[ ]"
            self.tree.insert(
                parent, "end", iid=file.path, text=f"{mark} {parts[-1]}", values=(file.size_bytes,)
            )
        stats = self.manager.stats()
        self.apply_button.configure(state=tk.NORMAL if stats.selected_files else tk.DISABLED)
        self.status.set(
            f"{stats.selected_files:,}/{stats.total_files:,} files | "
            f"{stats.selected_bytes:,} bytes | ~{stats.estimated_tokens:,} tokens | "
            f"{stats.reduction:.1%} reduction (content estimate)"
        )

    def walk(self, parent=""):
        for item in self.tree.get_children(parent):
            yield item
            yield from self.walk(item)

    def open_recommendations(self):
        if not self.scan_complete or not self.files:
            return
        RecommendationDialog(
            self,
            self.root_path,
            self.output,
            output_format=self.output_format,
            max_file_bytes=self.limit,
            paths=tuple(file.path for file in self.files),
            budget=self.recommend_budget,
            on_apply=self.use_recommendations,
        )

    def use_recommendations(self, paths):
        # This only changes browser checkboxes, not the applied export selection.
        self.manager.replace(paths)
        self.query.set("")
        self.extension.set("All")
        self.render()

    def select_all(self, selected):
        self.manager.select_all() if selected else self.manager.clear()
        self.render()

    def toggle(self, event):
        item = (
            self.tree.identify_row(event.y)
            if event.type == tk.EventType.ButtonPress
            else self.tree.focus()
        )
        if not item:
            return "break"
        if "directory" in self.tree.item(item, "tags"):
            self.manager.set_directory(item, self.manager.directory_state(item) != "all")
        else:
            self.manager.set_file(item, item not in self.manager.selected_paths)
        self.render()
        return "break"

    def show_preview(self, text):
        self.preview.configure(state=tk.NORMAL)
        self.preview.delete("1.0", tk.END)
        self.preview.insert("1.0", text)
        self.preview.configure(state=tk.DISABLED)

    def request_preview(self, _event):
        self.preview_id += 1
        self.pending_preview = None
        selection = self.tree.selection()
        self.show_preview("")
        if not selection or "directory" in self.tree.item(selection[0], "tags"):
            return
        item = selection[0]
        generation = self.preview_id
        self.show_preview("Loading...")
        self.pending_preview = (item, generation)
        self.start_preview()

    def start_preview(self):
        # At most one re-index/read worker per browser; newer requests replace
        # queued requests, and stale results never replace the current preview.
        if self.preview_active or self.pending_preview is None:
            return
        item, generation = self.pending_preview
        self.pending_preview = None
        self.preview_active = True
        threading.Thread(target=self.read_preview, args=(item, generation), daemon=True).start()

    def read_preview(self, item, generation):
        try:
            # Re-index to enforce current ignore rules and exclusions before reading.
            files = build_index(
                self.root_path,
                max_file_bytes=self.limit,
                excluded=output_exclusion(self.output),
                checkpoint=self.checkpoint,
            )
            if item not in {file.path for file in files}:
                text = "Preview unavailable: path no longer eligible."
            else:
                content, status = read_entry(
                    self.root_path, self.root_path / item.lstrip("/"), self.limit
                )
                text = content if status == "included" else f"Preview unavailable: {status}"
            self.events.put(("preview", (generation, text)))
        except Exception as exc:  # noqa: BLE001
            self.events.put(("preview", (generation, f"Preview unavailable: {exc}")))

    def poll(self):
        for _ in range(50):
            try:
                kind, payload = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == "scan":
                self.files = payload
                self.manager = SelectionManager(payload, select_all=self.initial_selection is None)
                if self.initial_selection is not None:
                    for file in payload:
                        if self.initial_selection.matches(file.path):
                            self.manager.set_file(file.path, True)
                self.scan_complete = True
                self.recommend_button.configure(state=tk.NORMAL if payload else tk.DISABLED)
                self.extensions.configure(
                    values=("All", *sorted({f.extension or "(none)" for f in payload}))
                )
                self.render()
            elif kind == "preview":
                self.preview_active = False
                generation, text = payload
                if generation == self.preview_id:
                    self.show_preview(text)
                self.start_preview()
            else:
                self.status.set(payload)
        self.after(75, self.poll)

    def apply(self):
        paths = self.manager.selected_paths
        if self.scan_complete and paths:
            self.on_apply(paths)
            self.close()

    def close(self):
        self.stop.set()
        self.destroy()
