"""发布包的宿主版本门槛。"""

import tomllib
from pathlib import Path

from packaging.requirements import Requirement
from packaging.version import Version


def _core_requirement() -> Requirement:
    project = tomllib.loads(
        (Path(__file__).parents[1] / "pyproject.toml").read_text(encoding="utf-8")
    )["project"]
    return next(
        Requirement(value)
        for value in project["dependencies"]
        if Requirement(value).name == "auto_mas_core"
    )


def test_previous_host_is_rejected() -> None:
    requirement = _core_requirement()
    assert not requirement.specifier.contains(Version("5.10.0b1"), prereleases=True)
    assert not requirement.specifier.contains(
        Version("5.10.0b2.dev1"), prereleases=True
    )


def test_release_sdk_is_pinned() -> None:
    requirement = _core_requirement()
    assert not requirement.specifier.contains(
        Version("5.10.0b2.dev6"), prereleases=True
    )
    assert not requirement.specifier.contains(Version("5.10.0b2"), prereleases=True)
    assert not requirement.specifier.contains(Version("5.10.0b3"), prereleases=True)
    assert requirement.specifier.contains(Version("5.10.0b4"), prereleases=True)
