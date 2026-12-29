import tomllib
from pathlib import Path

import pytest

from downloader import __version__
from downloader.cli import main


def test_version_prints_the_version(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["version"]) == 0
    assert capsys.readouterr().out == f"{__version__}\n"


def test_version_matches_pyproject() -> None:
    pyproject = Path(__file__).parent.parent / "pyproject.toml"
    project = tomllib.loads(pyproject.read_text())["project"]
    assert project["version"] == __version__


def test_serve_says_it_is_not_built(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["serve"]) == 1
    assert "not built yet" in capsys.readouterr().err


def test_command_is_required() -> None:
    with pytest.raises(SystemExit) as error:
        main([])
    assert error.value.code == 2


def test_command_is_named_splice(capsys: pytest.CaptureFixture[str]) -> None:
    pyproject = Path(__file__).parent.parent / "pyproject.toml"
    project = tomllib.loads(pyproject.read_text())["project"]
    assert project["scripts"] == {"splice": "downloader.cli:main"}

    with pytest.raises(SystemExit):
        main(["--help"])
    assert capsys.readouterr().out.startswith("usage: splice ")
