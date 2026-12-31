"""Headless tests of the desktop selection/export handoff (no Tk display)."""

import queue
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

pytest.importorskip("tkinter")

from reposcrape import gui  # noqa: E402
from reposcrape.selection import SelectionManager, build_index  # noqa: E402
from reposcrape.selection.browser import SelectionBrowser  # noqa: E402


def test_browser_applies_only_explicit_nonempty_snapshot(tmp_path):
    (tmp_path / "one.py").write_text("one")
    (tmp_path / "two.py").write_text("two")
    manager = SelectionManager(build_index(tmp_path), select_all=False)
    browser = SimpleNamespace(
        manager=manager,
        scan_complete=True,
        on_apply=Mock(),
        close=Mock(),
    )
    SelectionBrowser.apply(browser)
    browser.on_apply.assert_not_called()
    manager.set_file("/one.py", True)
    SelectionBrowser.apply(browser)
    browser.on_apply.assert_called_once_with(("/one.py",))
    browser.close.assert_called_once()
    manager.set_file("/two.py", True)
    # The immutable captured tuple does not expand with subsequent changes.
    browser.on_apply.assert_called_once_with(("/one.py",))


def test_selection_invalidation_and_running_state():
    app = SimpleNamespace(
        running=False,
        selected_paths=None,
        selection_var=Mock(),
        run_button=Mock(),
        selected_button=Mock(),
        selection_button=Mock(),
    )
    app._update_actions = lambda: gui.RepoScrapeGUI._update_actions(app)
    gui.RepoScrapeGUI._apply_selection(app, ("/file.py",))
    assert app.selected_paths == ("/file.py",)
    app.selected_button.configure.assert_called_with(state=gui.tk.NORMAL)
    app.running = True
    app._update_actions()
    app.selected_button.configure.assert_called_with(state=gui.tk.DISABLED)
    app.selection_button.configure.assert_called_with(state=gui.tk.DISABLED)
    app.running = False
    gui.RepoScrapeGUI._invalidate_selection(app)
    assert app.selected_paths is None
    app.selected_button.configure.assert_called_with(state=gui.tk.DISABLED)


def test_selected_worker_forwards_exact_snapshot_and_policy(monkeypatch):
    fake = Mock(return_value=["out.txt"])
    monkeypatch.setattr(gui, "scrape_repo", fake)
    app = SimpleNamespace(events=queue.SimpleQueue(), cancel_event=Event())
    gui.RepoScrapeGUI._run_worker(
        app,
        "repo",
        "out.txt",
        1,
        123,
        1000,
        True,
        "text",
        ("/a.py",),
        "skip",
    )
    assert fake.call_args.kwargs["include_files"] == ("/a.py",)
    assert fake.call_args.kwargs["oversized"] == "skip"
    assert fake.call_args.kwargs["max_tokens"] == 1000
    assert app.events.get_nowait() == ("success", ["out.txt"])


def test_empty_selected_export_never_starts_worker(monkeypatch):
    error = Mock()
    monkeypatch.setattr(gui.messagebox, "showerror", error)
    app = SimpleNamespace(running=False, selected_paths=None)
    gui.RepoScrapeGUI._start_scrape(app, selected=True)
    error.assert_called_once()


def test_full_export_confirmation(monkeypatch):
    confirm = Mock(return_value=False)
    monkeypatch.setattr(gui.messagebox, "askyesno", confirm)
    app = SimpleNamespace(selected_paths=("/chosen.py",), _start_scrape=Mock())
    gui.RepoScrapeGUI._start_full_export(app)
    app._start_scrape.assert_not_called()
    confirm.return_value = True
    gui.RepoScrapeGUI._start_full_export(app)
    app._start_scrape.assert_called_once_with()


def test_preview_requests_coalesce_while_one_is_running(monkeypatch):
    thread = Mock()
    monkeypatch.setattr("reposcrape.selection.browser.threading.Thread", thread)
    browser = SimpleNamespace(
        preview_active=False,
        pending_preview=("/one.py", 1),
        read_preview=Mock(),
    )
    SelectionBrowser.start_preview(browser)
    assert browser.preview_active
    thread.assert_called_once()
    browser.pending_preview = ("/two.py", 2)
    SelectionBrowser.start_preview(browser)
    browser.pending_preview = ("/three.py", 3)
    SelectionBrowser.start_preview(browser)
    assert thread.call_count == 1
    browser.preview_active = False
    SelectionBrowser.start_preview(browser)
    assert thread.call_count == 2
    assert thread.call_args.kwargs["args"] == ("/three.py", 3)
