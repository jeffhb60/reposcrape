"""CLI contracts without launching a desktop window or spawning processes."""

from __future__ import annotations

from pathlib import Path

import pytest

from reposcrape import __main__ as cli


def test_gui_dispatch(monkeypatch: pytest.MonkeyPatch) -> None:
    invoked = []
    monkeypatch.setattr(cli, "launch_gui", lambda: invoked.append(True))
    assert cli.main([]) == 0
    assert cli.main(["--gui"]) == 0
    assert invoked == [True, True]


def test_cli_version(capsys: pytest.CaptureFixture) -> None:
    with pytest.raises(SystemExit) as error:
        cli.main(["--version"])
    assert error.value.code == 0
    assert capsys.readouterr().out.strip() == "0.4.0"


def test_cli_json_and_manifest(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "main.py").write_text("pass")
    output = tmp_path / "dump"
    assert (
        cli.main(["--repo", str(repo), "--out", str(output), "--format", "json", "--manifest"]) == 0
    )
    assert (tmp_path / "dump.json").exists()
    assert (tmp_path / "dump_manifest.json").exists()
    assert "dump.json" in capsys.readouterr().out


def test_cli_invalid_root_returns_error(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    assert cli.main(["--repo", str(tmp_path / "absent"), "--out", str(tmp_path / "dump")]) == 1
    assert "not a valid directory" in capsys.readouterr().err


def test_cli_cancel(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    def interrupt(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "scrape_repo", interrupt)
    assert cli.main(["--repo", ".", "--out", "dump"]) == 130
    assert "cancelled" in capsys.readouterr().err
