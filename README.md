<!-- auto-mas:i18n
{
  "display_name_i18n": {
    "zh_CN": "虚拟显示器",
    "en": "Virtual Display"
  },
  "description_i18n": {
    "zh_CN": "在没有真实显示输出时为 AUTO-MAS 维持一块虚拟显示器。",
    "en": "Keep a virtual display available when no physical output is connected."
  },
  "tags_i18n": {
    "zh_CN": ["显示器", "无人值守"],
    "en": ["display", "headless"]
  }
}
-->

# auto-mas-virtual-display

为 Windows 主桌面提供虚拟显示器和桌面守卫。适用于关屏后失去显示输出、远程断开或无显示器的无人值守场景。

## 使用

1. 在插件中心启用「虚拟显示器」，打开「工具箱 → 虚拟显示器」。
2. 如果提示缺少 Parsec VDD，可通过「获取驱动」打开 [Parsec VDD 发布页](https://github.com/nomi-san/parsec-vdd/releases/latest)，自行安装驱动。插件不包含驱动，也不会代为安装。
3. 点击「检测驱动」。确认后会复用本插件已挂载的屏，或临时插入一块屏并在检测后拆除。显示拓扑变化可能移动窗口，请在空闲时检测。
4. 开启「启用虚拟显示器」，选择 60 Hz 或 30 Hz 后保存。固定分辨率为 1920 × 1080。已挂载时需先拆除才能调整刷新率。

首次使用默认关闭，刷新率为 60 Hz。旧版宿主和旧插件的设置不会导入，请重新配置。

## 守卫行为

- 仅在主进程工作。守卫每 5 秒检查一次显示输出，连续两次没有真实输出才挂载。主桌面自动代理开始时会立即检查，驱动失败不会改变任务结果。仅在分身执行且没有前后脚本的任务不会触发启动检查。
- 实体屏恢复后，主桌面队列空闲时自动拆屏。队列仍在运行时，在恢复的屏幕上询问是否拆除。关闭提示或选择保留会等待队列结束。队列内切换托管时也会保留。
- 「立即拆除」需要确认，可能影响运行中的任务。没有其他显示输出且守卫仍开启时会自动重新挂载。要保持拆除状态，请在任务结束后关闭守卫。
- 如果 Windows 自动复制屏幕，插件会在确认显示器归属后尝试临时扩展桌面，沿用原有屏幕的模式。无法唯一识别新增输出时会中止检测并清理本次挂载。
- 插件停用或宿主退出时会停止心跳、关闭提示并释放所持显示器。异常退出后只尝试清理同一开机周期内、原进程已退出且设备身份仍匹配的记录。无法确认归属时请检查 Windows 显示设置。

## 开发与验证

插件 ID 为 `virtual_display`。工具页使用独立的 `ToolEntry`，通过现有任务状态变更与运行快照判断桌面占用。插件自行管理驱动、心跳、提示及清理。以下接口均需要本机桌面端授权。

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/api/plugin/virtual_display/status` | 只读探测 |
| POST | `/api/plugin/virtual_display/check` | 检测显示输出与刷新率 |
| POST | `/api/plugin/virtual_display/detach` | 拆除本插件持有的虚拟屏 |

在与 `pyproject.toml` 匹配的 AUTO-MAS 开发环境中运行。将宿主源码和 `plugins/auto_mas_core/src` 加入 Python 搜索路径，使用该环境的 Python 执行测试。

```powershell
python -m ruff check src tests
python -m ruff format --check src tests
python -m pytest tests -q
uv build
```

自动测试使用替身模拟显示器和驱动。实机验收需在安装 Parsec VDD 的 Windows 设备上核对断屏、恢复、任务中确认和退出清理。

## 维护更新日志

用户可见改动请新增一个 [`changelog.d/` 碎片](changelog.d/README.md)，日常 PR 不改版本号和根日志。
发版 PR 由维护者标记 `release` 后按现有版本约定运行 `python scripts/changelog.py collect`；标签本身不发布版本。
