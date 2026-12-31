"""Review task-driven recommendations before changing browser selection."""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from tkinter import messagebox, ttk

from reposcrape.export_plan import ScrapeCancelled
from reposcrape.recommendations import RecommendationPlan, query_terms, recommend_context


class RecommendationDialog(tk.Toplevel):
    def __init__(
        self,
        parent,
        root: Path,
        output: str | Path,
        *,
        output_format: str,
        max_file_bytes: int,
        paths: tuple[str, ...],
        budget: int,
        on_apply: Callable[[tuple[str, ...]], None],
    ) -> None:
        super().__init__(parent)
        self.parent = parent
        self.root_path = root
        self.output = output
        self.output_format = output_format
        self.max_file_bytes = max_file_bytes
        self.paths = paths
        self.on_apply = on_apply
        self.running = False
        self.closing = False
        self.plan: RecommendationPlan | None = None
        self.stop = threading.Event()
        self.events = queue.SimpleQueue()
        self.title("Recommend context files")
        self.geometry("960x540")
        self.minsize(680, 380)
        self.transient(parent)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.task = tk.StringVar(self)
        self.budget = tk.StringVar(self, value=str(budget))
        self.status = tk.StringVar(self, value="Enter a task to find relevant source files.")

        frame = ttk.Frame(self, padding=10)
        frame.pack(fill=tk.BOTH, expand=True)
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(3, weight=1)
        ttk.Label(frame, text="Task / keywords:").grid(row=0, column=0, sticky=tk.W, pady=4)
        self.task_entry = ttk.Entry(frame, textvariable=self.task)
        self.task_entry.grid(row=0, column=1, columnspan=3, sticky=tk.EW, padx=6)
        ttk.Label(frame, text="Estimated token budget:").grid(row=1, column=0, sticky=tk.W)
        self.budget_entry = ttk.Entry(frame, textvariable=self.budget, width=12)
        self.budget_entry.grid(row=1, column=1, sticky=tk.W, padx=6)
        self.find_button = ttk.Button(frame, text="Find Files", command=self.find)
        self.find_button.grid(row=1, column=2, padx=4)
        self.cancel_button = ttk.Button(
            frame, text="Cancel Scan", command=self.cancel, state=tk.DISABLED
        )
        self.cancel_button.grid(row=1, column=3, padx=4)
        ttk.Label(
            frame,
            text="Matches indexed files using local keywords only. The budget estimates one "
            "complete export; set the main Total token limit to enforce it at export time.",
            wraplength=760,
        ).grid(row=2, column=0, columnspan=4, sticky=tk.W, pady=8)
        table = ttk.Frame(frame)
        table.grid(row=3, column=0, columnspan=4, sticky=tk.NSEW)
        self.tree = ttk.Treeview(
            table, columns=("fit", "score", "tokens", "why"), selectmode="browse"
        )
        for column, label, width in (
            ("#0", "Repository path", 265),
            ("fit", "Plan", 100),
            ("score", "Score", 65),
            ("tokens", "~Block tokens", 100),
            ("why", "Matched task terms", 350),
        ):
            self.tree.heading(column, text=label)
            self.tree.column(column, width=width, stretch=column in ("#0", "why"))
        vertical = ttk.Scrollbar(table, orient=tk.VERTICAL, command=self.tree.yview)
        horizontal = ttk.Scrollbar(table, orient=tk.HORIZONTAL, command=self.tree.xview)
        self.tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        vertical.pack(side=tk.RIGHT, fill=tk.Y)
        horizontal.pack(side=tk.BOTTOM, fill=tk.X)
        self.tree.pack(fill=tk.BOTH, expand=True)
        ttk.Label(frame, textvariable=self.status, wraplength=760).grid(
            row=4, column=0, columnspan=4, sticky=tk.W, pady=6
        )
        self.use_button = ttk.Button(
            frame, text="Use Recommended Files", command=self.apply, state=tk.DISABLED
        )
        self.use_button.grid(row=5, column=2, padx=4)
        ttk.Button(frame, text="Close", command=self.close).grid(row=5, column=3, padx=4)
        self.task.trace_add("write", self.invalidate)
        self.budget.trace_add("write", self.invalidate)
        self.task_entry.focus_set()
        self.grab_set()
        self.after(75, self.poll)

    def invalidate(self, *_args) -> None:
        self.plan = None
        self.use_button.configure(state=tk.DISABLED)
        self.tree.delete(*self.tree.get_children())
        self.status.set("Find files to update the recommendation.")

    def find(self) -> None:
        if self.running:
            return
        query = self.task.get()
        try:
            query_terms(query)
            budget = int(self.budget.get())
            if budget < 1:
                raise ValueError("Budget must be positive")
        except ValueError as exc:
            messagebox.showerror("Invalid task or budget", str(exc), parent=self)
            return
        self.invalidate()
        self.stop.clear()
        self.running = True
        self.set_running()
        self.status.set("Screening and ranking files...")
        threading.Thread(target=self.worker, args=(query, budget), daemon=True).start()

    def worker(self, query: str, budget: int) -> None:
        try:
            plan = recommend_context(
                self.root_path,
                self.output,
                query,
                budget,
                max_file_bytes=self.max_file_bytes,
                output_format=self.output_format,
                include_files=self.paths,
                cancel_event=self.stop,
                progress=lambda message: self.events.put(("progress", message)),
            )
            self.events.put(("result", plan))
        except ScrapeCancelled:
            self.events.put(("error", "Recommendation cancelled; selection unchanged."))
        except Exception as exc:  # noqa: BLE001
            self.events.put(("error", str(exc)))

    def set_running(self) -> None:
        state = tk.DISABLED if self.running else tk.NORMAL
        for control in (self.task_entry, self.budget_entry, self.find_button):
            control.configure(state=state)
        self.cancel_button.configure(state=tk.NORMAL if self.running else tk.DISABLED)

    def poll(self) -> None:
        for _ in range(100):
            try:
                kind, payload = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == "progress":
                self.status.set(payload)
                continue
            self.running = False
            if self.closing:
                self.close()
                return
            self.set_running()
            if kind == "result" and not self.stop.is_set():
                self.show_plan(payload)
            else:
                self.status.set(
                    "Recommendation cancelled; selection unchanged."
                    if self.stop.is_set()
                    else payload
                )
        self.after(75, self.poll)

    def show_plan(self, plan: RecommendationPlan) -> None:
        self.plan = plan
        for item in plan.candidates:
            self.tree.insert(
                "",
                "end",
                text=item.path,
                values=(
                    "Recommended" if item.selected else "Over budget",
                    item.score,
                    item.block_tokens,
                    item.reason,
                ),
            )
        selected = len(plan.selected_paths)
        self.status.set(
            f"{selected:,} recommended / {len(plan.candidates):,} matched | "
            f"~{plan.estimated_tokens:,} / {plan.token_budget:,} tokens | "
            f"{plan.screened_files:,} screened"
            if selected
            else "No matching files fit the budget. Existing selection is unchanged."
        )
        self.use_button.configure(state=tk.NORMAL if selected else tk.DISABLED)

    def apply(self) -> None:
        if self.running or self.plan is None or not self.plan.selected_paths:
            return
        try:
            self.on_apply(self.plan.selected_paths)
        except ValueError as exc:
            messagebox.showerror("Recommendation unavailable", str(exc), parent=self)
            return
        self.close()

    def cancel(self) -> None:
        self.stop.set()
        self.cancel_button.configure(state=tk.DISABLED)
        self.status.set("Cancelling...")

    def close(self) -> None:
        if self.running:
            self.closing = True
            self.cancel()
            return
        self.destroy()
        if self.parent.winfo_exists():
            self.parent.grab_set()
