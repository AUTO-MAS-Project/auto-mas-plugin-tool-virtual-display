"""Windows 复制屏场景只验证提交给系统的方案，不切换测试机输出。"""

import sys
from unittest.mock import Mock

import pytest

from auto_mas_virtual_display.driver import VddError

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows 显示路径")


@pytest.fixture
def clone(monkeypatch):
    from auto_mas_virtual_display import topology as t

    def path(source, target, active):
        p = t._Path()
        p.source.adapter = p.target.adapter = 9
        p.source.id = source
        p.target.id = target
        p.flags = active
        return p

    original = path(0, 1, 1)
    original.source.mode = 3
    idle = path(1, 2, 0)
    before = t.Snapshot([original, idle], None, 4, {(9, 1): "panel", (9, 2): "HDMI"})
    after = t.Snapshot(
        [original, path(0, 2, 1), path(0, 3, 1)],
        None,
        5,
        {**before.models, (9, 3): "PSCCDD0"},
    )
    monkeypatch.setattr(t, "snapshot", lambda: after)
    api = Mock()
    api.SetDisplayConfig.return_value = 0
    monkeypatch.setattr(t, "_user32", api)
    return t, before, after, api.SetDisplayConfig


def test_clone_only_extends_the_new_virtual_output(clone):
    t, before, _, submit = clone
    t.extend_clone(before)
    assert [call.args[-1] for call in submit.call_args_list] == [0x60, 0xA0]
    size, paths, count, _, _ = submit.call_args.args
    assert size == 2 and count == before.count
    assert [(p.source.id, p.target.id) for p in paths] == [(0, 1), (1, 3)]
    assert paths[0].source.mode == 3
    assert paths[1].source.mode == paths[1].target.mode == 0xFFFFFFFF


@pytest.mark.parametrize("change", ["hotplug", "occupied", "missing", "other_vdd"])
def test_no_topology_change_when_ownership_is_unclear(clone, change):
    t, before, after, submit = clone
    if change == "hotplug":
        after.models[9, 2] = "unknown"
    elif change == "occupied":
        before.paths.pop()
    elif change == "missing":
        after.paths.pop(0)
    else:
        before.models[9, 4] = "PSCCDD1"
    with pytest.raises(VddError):
        t.extend_clone(before)
    submit.assert_not_called()


def test_rejected_plan_is_not_applied(clone):
    t, before, _, submit = clone
    submit.return_value = 87
    with pytest.raises(OSError):
        t.extend_clone(before)
    assert submit.call_count == 1
    assert submit.call_args.args[-1] == 0x60
