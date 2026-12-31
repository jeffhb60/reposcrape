import pytest

from reposcrape.selection import FileMetadata, SelectionManager, build_index, filter_files


def test_index_excludes_sensitive_ignored_and_large_paths(tmp_path):
    (tmp_path / "a.py").write_text("abcd", encoding="utf-8")
    (tmp_path / ".env").write_text("hidden", encoding="utf-8")
    (tmp_path / "large.txt").write_text("x" * 20, encoding="utf-8")
    (tmp_path / ".gitignore").write_text("ignored.py\n", encoding="utf-8")
    (tmp_path / "ignored.py").touch()
    files = build_index(tmp_path, max_file_bytes=16)
    paths = {file.path for file in files}
    assert "/a.py" in paths
    assert not paths & {"/.env", "/large.txt", "/ignored.py"}
    assert next(file for file in files if file.path == "/a.py").estimated_tokens == 1


def test_selection_and_filters():
    files = (
        FileMetadata("/src/a.py", 4, 0, ".py"),
        FileMetadata("/src/b.txt", 8, 0, ".txt"),
        FileMetadata("/src2/c.py", 12, 0, ".py"),
    )
    manager = SelectionManager(files)
    manager.set_file("/src/a.py", False)
    assert manager.directory_state("/src") == "partial"
    assert filter_files(files, extensions=["PY"]) == (files[0], files[2])
    assert manager.stats().selected_bytes == 20
    manager.set_directory("/src", False)
    assert manager.selected_paths == ("/src2/c.py",)
    assert manager.stats().reduction == 0.5
    with pytest.raises(KeyError):
        manager.set_file("/.env", True)
    manager.clear()
    assert manager.directory_state("/") == "none"
    manager.select_all()
    assert manager.directory_state("/") == "all"
