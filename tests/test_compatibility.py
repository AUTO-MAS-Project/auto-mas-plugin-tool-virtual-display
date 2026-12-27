"""发布包的宿主版本门槛。"""

import tomllib
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from packaging.version import Version


def test_release_sdk_range() -> None:
    """发行依赖须覆盖当前宿主，且不能跨入下一次版本。"""
    from auto_mas_core import __version__ as sdk_version

    project = tomllib.loads(
        (Path(__file__).parents[1] / "pyproject.toml").read_text(encoding="utf-8")
    )["project"]
    requirements = [
        req
        for req in map(Requirement, project["dependencies"])
        if canonicalize_name(req.name) == "auto-mas-core"
    ]
    assert len(requirements) == 1
    requirement = requirements[0]
    assert requirement.marker is None
    assert not requirement.extras
    sdk = Version(sdk_version)
    bounds = {item.operator: Version(item.version) for item in requirement.specifier}
    assert len(requirement.specifier) == 2
    assert set(bounds) == {">=", "<"}
    assert bounds[">="].release[:2] == sdk.release[:2]
    assert bounds["<"] == Version(f"{sdk.major}.{sdk.minor + 1}")
    assert requirement.specifier.contains(sdk, prereleases=True)
