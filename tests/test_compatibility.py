"""发布包的宿主版本门槛。"""

import tomllib
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name


def test_release_sdk_is_pinned() -> None:
    """发行依赖必须唯一且精确匹配当前测试宿主提供的 SDK。"""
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
    assert str(requirement.specifier) == f"=={sdk_version}"
