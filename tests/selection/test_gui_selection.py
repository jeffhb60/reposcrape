"""Headless tests of the desktop selection/export handoff (no Tk display)."""

import queue
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

pytest.importorskip("tkinter")

from reposcrape import gui  # noqa: E402
from reposcrape.profiles import ContextProfile  # noqa: E402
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
        since_path=None,
        snapshot_button=Mock(),
        selected_paths=None,
        selected_dirs=None,
        load_button=Mock(),
        save_button=Mock(),
        selection_var=Mock(),
        run_button=Mock(),
        selected_button=Mock(),
        selection_button=Mock(),
    )
    app._update_actions = lambda: gui.RepoScrapeGUI._update_actions(app)
    app._has_selection = lambda: gui.RepoScrapeGUI._has_selection(app)
    gui.RepoScrapeGUI._apply_selection(app, ("/file.py",))
    assert app.selected_paths == ("/file.py",)
    app.selected_button.configure.assert_called_with(
        state=gui.tk.NORMAL, text="Export Selected Files"
    )
    app.running = True
    app._update_actions()
    app.selected_button.configure.assert_called_with(
        state=gui.tk.DISABLED, text="Export Selected Files"
    )
    app.selection_button.configure.assert_called_with(state=gui.tk.DISABLED)
    app.running = False
    gui.RepoScrapeGUI._invalidate_selection(app)
    assert app.selected_paths is None
    app.selected_button.configure.assert_called_with(
        state=gui.tk.DISABLED, text="Export Selected Files"
    )


def test_selected_worker_forwards_exact_snapshot_and_policy(monkeypatch):
    fake = Mock(return_value=["out.txt"])
    monkeypatch.setattr(gui, "scrape_repo", fake)
    app = SimpleNamespace(events=queue.SimpleQueue(), cancel_event=Event())
    gui.RepoScrapeGUI._run_worker(
        app,
        "repo",
        "out.txt",
        ContextProfile(
            include_files=("/a.py",),
            max_file_bytes=123,
            max_tokens=1000,
            manifest=True,
            oversized="skip",
        ),
    )
    assert fake.call_args.kwargs["include_files"] == ("/a.py",)
    assert fake.call_args.kwargs["oversized"] == "skip"
    assert fake.call_args.kwargs["max_tokens"] == 1000
    assert app.events.get_nowait() == ("success", ["out.txt"])


def test_empty_selected_export_never_starts_worker(monkeypatch):
    error = Mock()
    monkeypatch.setattr(gui.messagebox, "showerror", error)
    app = SimpleNamespace(running=False, selected_paths=None, _has_selection=lambda: False)
    gui.RepoScrapeGUI._start_scrape(app, selected=True)
    error.assert_called_once()


def test_full_export_confirmation(monkeypatch):
    confirm = Mock(return_value=False)
    monkeypatch.setattr(gui.messagebox, "askyesno", confirm)
    app = SimpleNamespace(_has_selection=lambda: True, _start_scrape=Mock())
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


def test_loaded_profile_roundtrip_retains_directory_scope_and_limits():
    class Var:
        def __init__(self):
            self.value = ""

        def get(self):
            return self.value

        def set(self, value):
            self.value = value

    app = SimpleNamespace(
        **{
            name: Var()
            for name in (
                "parts_var",
                "max_bytes_var",
                "token_var",
                "total_token_var",
                "manifest_var",
                "oversized_var",
                "tokenizer_var",
                "format_var",
                "selection_var",
            )
        },
        _change_format=Mock(),
        _update_actions=Mock(),
    )
    profile = ContextProfile(
        include_files=["README.md"],
        include_dirs=["src"],
        max_tokens=800,
        max_total_tokens=1200,
        tokenizer="encoding:o200k_base",
        oversized="split",
        manifest=True,
        output_format="json",
    )
    gui.RepoScrapeGUI._apply_profile(app, profile)
    assert app.selected_paths == ("/README.md",)
    assert app.selected_dirs == ("/src",)
    assert gui.RepoScrapeGUI._has_selection(app)
    assert gui.RepoScrapeGUI._current_profile(app, selected=True) == profile
    assert not gui.RepoScrapeGUI._current_profile(app, selected=False).selected
    app._update_actions.assert_called_once()
    gui.RepoScrapeGUI._invalidate_selection(app)
    assert not gui.RepoScrapeGUI._has_selection(app)


def test_incremental_worker_forwards_snapshot_paths(monkeypatch):
    fake = Mock(return_value=["delta.txt"])
    monkeypatch.setattr(gui, "scrape_repo", fake)
    app = SimpleNamespace(events=queue.SimpleQueue(), cancel_event=Event())
    gui.RepoScrapeGUI._run_worker(
        app,
        "repo",
        "delta.txt",
        ContextProfile(),
        "first.reposcrape-snapshot.json",
        "next.reposcrape-snapshot.json",
    )
    assert fake.call_args.kwargs["since"] == "first.reposcrape-snapshot.json"
    assert fake.call_args.kwargs["snapshot"] == "next.reposcrape-snapshot.json"
    assert app.events.get_nowait() == ("success", ["delta.txt"])


def test_recommendation_handoff_is_explicit_and_atomic(tmp_path):
    (tmp_path / "a.py").write_text("auth")
    (tmp_path / "b.py").write_text("other")
    manager = SelectionManager(build_index(tmp_path))
    browser = SimpleNamespace(
        manager=manager,
        query=Mock(),
        extension=Mock(),
        render=Mock(),
        scan_complete=True,
        on_apply=Mock(),
        close=Mock(),
    )
    SelectionBrowser.use_recommendations(browser, ("/a.py",))
    assert manager.selected_paths == ("/a.py",)
    assert not browser.on_apply.called
    with pytest.raises(ValueError, match="no longer indexed"):
        SelectionBrowser.use_recommendations(browser, ("/b.py", "/missing.py"))
    assert manager.selected_paths == ("/a.py",)
    with pytest.raises(ValueError):
        SelectionBrowser.use_recommendations(browser, ())
    SelectionBrowser.apply(browser)
    browser.on_apply.assert_called_once_with(("/a.py",))


def test_recommendation_dialog_worker_requires_explicit_apply(tmp_path, monkeypatch):
    from reposcrape.recommendations import recommend_context
    from reposcrape.selection.recommendation_dialog import RecommendationDialog

    (tmp_path / "auth.py").write_text("auth")
    plan = recommend_context(tmp_path, tmp_path / "out.txt", "auth", 500)
    fake = Mock(return_value=plan)
    monkeypatch.setattr("reposcrape.selection.recommendation_dialog.recommend_context", fake)
    dialog = SimpleNamespace(
        root_path=tmp_path,
        output=tmp_path / "out.txt",
        max_file_bytes=1000,
        output_format="text",
        paths=("/auth.py",),
        stop=Event(),
        events=queue.SimpleQueue(),
        on_apply=Mock(),
        close=Mock(),
        running=False,
        plan=None,
    )
    RecommendationDialog.worker(dialog, "auth", 500)
    assert fake.call_args.kwargs["include_files"] == ("/auth.py",)
    assert fake.call_args.kwargs["cancel_event"] is dialog.stop
    assert dialog.events.get_nowait() == ("result", plan)
    assert not dialog.on_apply.called
    RecommendationDialog.apply(dialog)
    assert not dialog.on_apply.called
    dialog.plan = plan
    RecommendationDialog.apply(dialog)
    dialog.on_apply.assert_called_once_with(("/auth.py",))
    dialog.close.assert_called_once()
