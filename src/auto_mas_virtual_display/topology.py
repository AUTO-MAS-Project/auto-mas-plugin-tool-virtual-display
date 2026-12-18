"""Windows 自动复制桌面时，临时把新接入的 Parsec 输出分配到空闲显示源。"""

import ctypes as c
from ctypes.wintypes import UINT
from dataclasses import dataclass

from .driver import VddError

_user32 = c.WinDLL("user32")
QDC_ALL_PATHS = 1
DISPLAYCONFIG_PATH_ACTIVE = 1
DISPLAYCONFIG_DEVICE_INFO_GET_TARGET_NAME = 2
DISPLAYCONFIG_PATH_MODE_IDX_INVALID = 0xFFFFFFFF
DISPLAYCONFIG_SCALING_PREFERRED = 128
SDC_USE_SUPPLIED_DISPLAY_CONFIG = 0x20
SDC_VALIDATE = 0x40
SDC_APPLY = 0x80


class _Source(c.Structure):
    _pack_ = 4
    _fields_ = [
        ("adapter", c.c_longlong),  # LUID
        ("id", UINT),
        ("mode", UINT),
        ("status", UINT),
    ]


class _Target(c.Structure):
    _pack_ = 4
    _fields_ = [
        ("adapter", c.c_longlong),
        ("id", UINT),
        ("mode", UINT),
        ("technology", UINT),
        ("rotation", UINT),
        ("scaling", UINT),
        ("numerator", UINT),
        ("denominator", UINT),
        ("scan", UINT),
        ("available", UINT),
        ("status", UINT),
    ]


class _Path(c.Structure):
    _pack_ = 4
    _fields_ = [("source", _Source), ("target", _Target), ("flags", UINT)]


class _TargetName(c.Structure):
    _pack_ = 4
    _fields_ = [
        ("type", UINT),
        ("size", UINT),
        ("adapter", c.c_longlong),
        ("id", UINT),
        ("metadata", c.c_byte * 16),
        ("friendly", c.c_wchar * 64),
        ("path", c.c_wchar * 128),
    ]


def _model(target: _Target) -> str:
    info = _TargetName(
        DISPLAYCONFIG_DEVICE_INFO_GET_TARGET_NAME,
        c.sizeof(_TargetName),
        target.adapter,
        target.id,
    )
    code = _user32.DisplayConfigGetDeviceInfo(c.byref(info))
    if code:
        raise c.WinError(code)
    return info.path.partition("#")[2].partition("#")[0].upper()


@dataclass
class Snapshot:
    paths: list[_Path]
    modes: c.Array
    count: int
    models: dict[tuple[int, int], str]

    @property
    def active(self) -> list[_Path]:
        return [p for p in self.paths if p.flags & DISPLAYCONFIG_PATH_ACTIVE]


def snapshot() -> Snapshot:
    count, size = UINT(), UINT()
    code = _user32.GetDisplayConfigBufferSizes(
        QDC_ALL_PATHS, c.byref(count), c.byref(size)
    )
    if code:
        raise c.WinError(code)
    paths = (_Path * count.value)()
    # 原样交还 DISPLAYCONFIG_MODE_INFO，不改写已有屏的位置、分辨率或刷新率。
    modes = (c.c_longlong * (8 * size.value))()
    code = _user32.QueryDisplayConfig(
        QDC_ALL_PATHS, c.byref(count), paths, c.byref(size), modes, None
    )
    if code:
        raise c.WinError(code)
    items = paths[: count.value]
    targets = {
        (p.target.adapter, p.target.id): p.target for p in items if p.target.available
    }
    return Snapshot(
        items, modes, size.value, {key: _model(t) for key, t in targets.items()}
    )


def extend_clone(before: Snapshot) -> None:
    original = before.active
    known = set(before.models.values())
    after = snapshot()
    current = after.active
    sources = {(p.source.adapter, p.source.id) for p in original}
    targets = {(p.target.adapter, p.target.id) for p in original}
    # 有些机器插屏后还会将待机的 HDMI 输出一并复制到主屏。只恢复插屏前的
    # 活跃路径并增加新虚拟屏，其他热插拔、原屏消失或已有 Parsec 输出时放弃。
    if (
        not targets
        or not targets.issubset({(p.target.adapter, p.target.id) for p in current})
        or any(name.startswith("PSCCDD") for name in known)
    ):
        raise VddError("原有显示拓扑已改变或已有 Parsec 输出")
    added = []
    for path in current:
        if (path.source.adapter, path.source.id) not in sources:
            raise VddError("出现了其他显示源")
        if (path.target.adapter, path.target.id) in targets:
            continue
        model = after.models.get((path.target.adapter, path.target.id), "")
        if model.startswith("PSCCDD"):
            added.append(path)
        elif not model or model not in known:
            raise VddError("检测到其他显示器同时接入")
    if len(added) != 1:
        raise VddError("无法唯一识别新增的 Parsec 输出")
    virtual = added[0]
    free = sorted(
        {
            p.source.id
            for p in before.paths
            if p.source.adapter == virtual.source.adapter
            and (p.source.adapter, p.source.id) not in sources
        }
    )
    if not free:
        raise VddError("没有可用的扩展显示源")
    virtual.source.id = free[0]
    virtual.source.mode = virtual.target.mode = DISPLAYCONFIG_PATH_MODE_IDX_INVALID
    virtual.target.numerator = virtual.target.denominator = virtual.target.scan = 0
    virtual.target.scaling = DISPLAYCONFIG_SCALING_PREFERRED
    plan = (_Path * (len(original) + 1))(*original, virtual)
    # 先验证再应用，不允许系统改写原屏模式，也不保存到 Windows 拓扑数据库。
    for action in (SDC_VALIDATE, SDC_APPLY):
        code = _user32.SetDisplayConfig(
            len(plan),
            plan,
            before.count,
            before.modes,
            SDC_USE_SUPPLIED_DISPLAY_CONFIG | action,
        )
        if code:
            raise c.WinError(code)
