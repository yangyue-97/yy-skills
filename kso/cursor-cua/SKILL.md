---
name: cursor-cua
description: >-
  Cursor CUA（Computer Use Agent）— 用 AI 直接操控 WPS 桌面应用。
  通过截图→分析→操作→验证的循环自动化 WPS Office（ET/WPS文字/WPP）。
  当用户说"帮我在WPS中操作"、"CUA"、"用AI操控WPS"、"帮我点击"、
  "帮我截图看看"、"cursor-cua"、"屏幕操作"、"UI自动化"时触发。
---

# Cursor Computer Use Agent (CUA)

通过截图→分析→操作→验证的循环操控 WPS 桌面应用。

## 工具路径

```
TOOL = {CODING}/.wps-debug/tools/cursor_cua.py
```

从 Cursor workspace paths 推导 `CODING`：找到包含 `Coding` 的路径。

## 核心循环

### 首次初始化（仅执行一次）

```shell
python {TOOL} dismiss              # 关闭 assert 弹窗
python {TOOL} focus --product et   # WPS 窗口前台
python {TOOL} maximize --product et # 最大化（坐标稳定）
python {TOOL} screenshot           # 确认就绪（自动缩放到 ~1366x768）
```

### 操作循环

| Step | 动作 | 说明 |
|------|------|------|
| 1 | `screenshot` | 截图，自动缩放到 ~1366x768 |
| 2 | Read 截图分析 | 选择最佳定位方式 |
| 3 | 按优先级执行 | 见定位优先级表 |
| 4 | `screenshot` 验证 | 确认成功，失败则重试 |

## 定位优先级

| 优先级 | 方式 | 适用场景 | 精度 | 命令 |
|--------|------|----------|------|------|
| **0** | **键盘** | Enter/Escape/Tab/Ctrl+组合（**不含 Alt+字母**） | 100% | `key enter`, `key escape` |
| **1** | **Win32** | 对话框标准控件 | 100% | `click-control` |
| **2** | **UIA** | Qt5 控件（Radio/CheckBox） | 99% | `click-element` |
| **3** | **SoM** | **Ribbon 标签**、小目标、密集 UI | 98% | `screenshot --annotate --ocr` → `click-som` |
| **4** | **OCR** | 文字定位 fallback | 90% | `click-text` |

### 强制规则

1. **禁止 Alt+字母组合键和 Ctrl+Space** — Alt+A 被微信截图拦截，Ctrl+Space 被中文 IME 拦截。**Ribbon 标签用 SoM**，对话框控件用 UIA/Win32，选中整列用 `goto-cell A:A`
2. **每次操作前确保焦点** — `focus --product et`
3. **对话框控件** — 确认→Enter，取消→Escape，其余→UIA/Win32
4. **Ribbon 标签** — `screenshot --annotate --ocr` → `click-som`
5. **下拉菜单** — `find-text` 获取坐标 → `click {x} {y} --then-key {key} --then-delay 500`
6. **滚动条** — 实时像素分析：hover→scroll→screenshot→RGB扫描→拖拽。详见 [qt5-overlay-protocol](references/qt5-overlay-protocol.md)
7. **禁止模型视觉推断坐标** — 正确率仅 70%，已废弃

### 验证策略

| 操作类型 | 验证方式 | 原因 |
|----------|----------|------|
| UIA/Win32 | `screenshot` 即可 | 精度 99-100%，无需 crop-zoom |
| 键盘操作 | `crop-zoom`（屏幕坐标）| 缩小截图上经常看不出变化 |
| SoM/OCR | `screenshot`，失败再 crop-zoom | |

> `crop-zoom` 使用**屏幕物理坐标**（如 2560x1440），非模型坐标。转换：`screen_xy = model_xy × scale_factor`

## 常见陷阱

| # | 陷阱 | 正确做法 |
|---|------|---------|
| 1 | `crop-zoom` 传了模型坐标 | 乘以 scale_factor 转屏幕坐标 |
| 2 | 对话框中先试 OCR | UIA/Win32 优先，OCR 是最后手段 |
| 3 | UIA 成功后做 crop-zoom | 直接 screenshot 验证（节省 ~80s） |
| 4 | **用 Alt+字母切换 Ribbon** | **SoM `click-som` 代替** |
| 5 | 下拉菜单分步操作 | `click --then-key` 一步完成 |
| 6 | 用 Ctrl+Space 选列 | `goto-cell A:A`（IME 拦截 Ctrl+Space）|
| 7 | 滚动条 crop-zoom 估坐标不准 | 实时像素分析(scroll触发+screenshot+RGB扫描) |

## 效率优化

### 预规划 + 批量执行

实测：7 步逐步执行 618s（思考占 89%）。**批量脚本可压缩到 ~91s（节省 85%）**。

```python
steps = [
    (['focus', '--product', 'et'],),
    (['goto-cell', 'A:A'],),
    (['screenshot', '--annotate', '--ocr'],),
    (['click-som', '数据'],),                            # SoM 切换 Ribbon（禁止 alt+字母）
    (['click-element', 'fixedwidth', '--title', '分列'],),
    (['click-element', 'next', '--title', '分列'],),
]
```

### Pipeline 模式

操作命令加 `-s` 标志，自动在操作后截图：

```shell
python {TOOL} click-som 数据 -s
python {TOOL} click-control "确定" -s
```

## 坐标系

截图缩放到 ~1366x768，所有坐标命令自动转换：`model(683,384)` → `screen(1280,720)`。
禁用缩放：`screenshot --scale none`。

## SoM 高精度模式

```shell
python {TOOL} screenshot --annotate --ocr  # 截图+OCR标注
python {TOOL} click-som 数据                # 按文字点击
python {TOOL} click-som 5                  # 按编号点击
```

标记颜色：红=Win32控件，绿=OCR文字，蓝=像素簇。

## Additional Resources

- [CUA 精确定位协议与最佳实践](references/cua-protocol.md)
- [CUA 工具命令完整参考](references/cua-commands.md)
- [Qt5 Overlay 滚动条协议](references/qt5-overlay-protocol.md)
