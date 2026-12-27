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

<h1 align="center">AUTO-MAS · 虚拟显示器</h1>

<p align="center">为失去显示输出的 Windows 主桌面提供虚拟显示器。</p>

<p align="center">
  <a href="https://github.com/AUTO-MAS-Project/auto-mas-plugin-tool-virtual-display/stargazers"><img alt="Stars" src="https://img.shields.io/github/stars/AUTO-MAS-Project/auto-mas-plugin-tool-virtual-display?style=flat-square"></a>
  <a href="https://github.com/AUTO-MAS-Project/auto-mas-plugin-tool-virtual-display/forks"><img alt="Forks" src="https://img.shields.io/github/forks/AUTO-MAS-Project/auto-mas-plugin-tool-virtual-display?style=flat-square"></a>
  <a href="https://github.com/AUTO-MAS-Project/auto-mas-plugin-tool-virtual-display/commits/main"><img alt="最近提交" src="https://img.shields.io/github/last-commit/AUTO-MAS-Project/auto-mas-plugin-tool-virtual-display?style=flat-square"></a>
  <a href="https://github.com/AUTO-MAS-Project/auto-mas-plugin-tool-virtual-display/graphs/contributors"><img alt="贡献人数" src="https://img.shields.io/github/contributors/AUTO-MAS-Project/auto-mas-plugin-tool-virtual-display?style=flat-square"></a>
  <a href="https://github.com/AUTO-MAS-Project/auto-mas-plugin-tool-virtual-display/actions/workflows/ci.yml"><img alt="CI" src="https://img.shields.io/github/actions/workflow/status/AUTO-MAS-Project/auto-mas-plugin-tool-virtual-display/ci.yml?style=flat-square"></a>
  <a href="https://pypi.org/project/auto-mas-virtual-display/"><img alt="PyPI" src="https://img.shields.io/pypi/v/auto-mas-virtual-display?style=flat-square"></a>
  <a href="https://github.com/AUTO-MAS-Project/auto-mas-plugin-tool-virtual-display/blob/main/LICENSE"><img alt="许可证" src="https://img.shields.io/github/license/AUTO-MAS-Project/auto-mas-plugin-tool-virtual-display?style=flat-square"></a>
</p>

<!-- maintainers:start -->
**主要负责人**　[@qiyinxi](https://github.com/qiyinxi)
<!-- maintainers:end -->

## 功能介绍

关屏、断开远程连接或拔掉显示器后，Windows 主桌面可能失去显示输出。桌面守卫会在需要时挂载虚拟屏，并在实体屏恢复、队列空闲后拆除。插件只管理自己创建的虚拟屏。

## 首次使用

1. 在插件中心启用「虚拟显示器」，打开「工具箱 → 虚拟显示器」。
2. 如果提示缺少 Parsec VDD，可通过「获取驱动」打开 [Parsec VDD 发布页](https://github.com/nomi-san/parsec-vdd/releases/latest)，自行安装驱动。插件不包含驱动，也不会代为安装。
3. 点击「检测驱动」。确认后会复用本插件已挂载的屏，或临时插入一块屏并在检测后拆除。显示拓扑变化可能移动窗口，请在空闲时检测。
4. 开启「启用虚拟显示器」，选择 60 Hz 或 30 Hz 后保存。固定分辨率为 1920 × 1080。已挂载时需先拆除才能调整刷新率。

首次使用默认关闭，刷新率为 60 Hz。旧版宿主和旧插件的设置不会导入，请重新配置。

### 守卫行为

- 仅在主进程工作。守卫每 5 秒检查一次显示输出，连续两次没有真实输出才挂载。主桌面自动代理开始时会立即检查，驱动失败不会改变任务结果。仅在分身执行且没有前后脚本的任务不会触发启动检查。
- 实体屏恢复后，主桌面队列空闲时自动拆屏。队列仍在运行时，在恢复的屏幕上询问是否拆除。关闭提示或选择保留会等待队列结束。队列内切换托管时也会保留。
- 「立即拆除」需要确认，可能影响运行中的任务。没有其他显示输出且守卫仍开启时会自动重新挂载。要保持拆除状态，请在任务结束后关闭守卫。
- 如果 Windows 自动复制屏幕，插件会在确认显示器归属后尝试临时扩展桌面，沿用原有屏幕的模式。无法唯一识别新增输出时会中止检测并清理本次挂载。
- 插件停用或宿主退出时会停止心跳、关闭提示并释放所持显示器。异常退出后只尝试清理同一开机周期内、原进程已退出且设备身份仍匹配的记录。无法确认归属时请检查 Windows 显示设置。

## 问题反馈

遇到问题或有功能建议，请前往 [AUTO-MAS 主仓 Issues](https://github.com/AUTO-MAS-Project/AUTO-MAS/issues) 反馈。

## 参与贡献

先阅读[插件开发与调试](https://doc.auto-mas.top/developer/plugins/fundamentals/develop.html)。插件源码位于 [src](https://github.com/AUTO-MAS-Project/auto-mas-plugin-tool-virtual-display/tree/main/src)，SDK 和第三方依赖见 [pyproject.toml](https://github.com/AUTO-MAS-Project/auto-mas-plugin-tool-virtual-display/blob/main/pyproject.toml)。

<details>
<summary>开发、测试与发布说明</summary>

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

</details>

## 关于

### 特别鸣谢

- 感谢 [Parsec VDD 工具](https://github.com/nomi-san/parsec-vdd) 的维护者提供虚拟显示器驱动安装工具。

### 贡献者

感谢以下贡献者对本项目做出的贡献

<a href="https://github.com/AUTO-MAS-Project/auto-mas-plugin-tool-virtual-display/graphs/contributors">

  <img src="https://contrib.rocks/image?repo=AUTO-MAS-Project/auto-mas-plugin-tool-virtual-display" />

</a>

### Star History

[![仓库 Star 趋势](https://api.star-history.com/chart?repos=AUTO-MAS-Project/auto-mas-plugin-tool-virtual-display&type=date)](https://www.star-history.com/?repos=AUTO-MAS-Project/auto-mas-plugin-tool-virtual-display&type=date)

### 官方社区

欢迎加入 AUTO-MAS 项目组官方社群！

- QQ 交流群：[957750551](https://qm.qq.com/q/bd9fISNoME)
- QQ 开发者交流群：[1094208135](https://qm.qq.com/q/MJYbfjwScM)
- Telegram：[@AUTO_MAS_top](https://t.me/AUTO_MAS_top)
