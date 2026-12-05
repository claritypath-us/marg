"""Tests for scaffolding a self-hosted marg Worker."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from marg import __version__, cli
from marg.scaffold import REPO_URL, scaffold_worker, worker_source


def test_scaffold_writes_independent_project(tmp_path: Path) -> None:
    """The project is complete, named, and pinned to this marg release."""
    target = tmp_path / "proxy"
    written = scaffold_worker(target, "acme-proxy")
    names = {p.relative_to(target).as_posix() for p in written}
    assert names == {
        "wrangler.toml",
        "pyproject.toml",
        "package.json",
        ".gitignore",
        "DEPLOY.md",
        "worker.py",
    }
    wrangler = tomllib.loads((target / "wrangler.toml").read_text())
    assert wrangler["name"] == "acme-proxy"
    assert wrangler["vars"]["MARG_VAULT_CONTEXT"] == "acme-proxy"
    assert not {"VAULT_TOKEN", "MARG_AUTH_TOKEN"} & set(wrangler["vars"])
    project = tomllib.loads((target / "pyproject.toml").read_text())
    wheel = f"{REPO_URL}/releases/download/v{__version__}/marg-{__version__}-py3-none-any.whl"
    assert project["project"]["dependencies"] == [f"marg @ {wheel}"]
    assert (target / "worker.py").read_text() == worker_source()


def test_scaffold_refuses_non_empty_directory(tmp_path: Path) -> None:
    """An existing project is never overwritten."""
    (tmp_path / "keep.txt").write_text("x")
    with pytest.raises(FileExistsError):
        scaffold_worker(tmp_path, "acme")


def test_cli_init_worker(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The CLI writes the project and refuses a second run into the same place."""
    cli.main(["init-worker", str(tmp_path / "p"), "--name", "team-proxy"])
    assert "DEPLOY.md" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        cli.main(["init-worker", str(tmp_path / "p")])
