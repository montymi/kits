"""The installed release names itself, so an app can report it against the security floor."""

import tomllib
from pathlib import Path

import authkit


def test_the_installed_version_is_the_packages():
    project = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())["project"]
    assert project["name"] == "montymi-authkit"
    assert authkit.__version__ == project["version"]
