# CUA 精确定位协议 v3.0 与操作指南

> **核心原则**: 禁止截图→缩放→目测坐标。所有坐标定位必须通过程序化方法获取。
> **禁止 Alt+字母组合键** — 被微信截图等全局热键拦截，Ribbon 标签统一用 SoM。

```bash
CUA_TOOL = {CODING}/.wps-debug/tools/cursor_cua.py
```

## 五级定位策略（按优先级递减）

### [优先级 0 - 最高] 键盘快捷键（~0.65秒, 最快最可靠）

适用于：对话框确认/取消、导航键、Ctrl+组合键。**不含 Alt+字母**。

```bash
python {CUA_TOOL} key enter           # 确认
python {CUA_TOOL} key escape          # 取消
python {CUA_TOOL} key ctrl+a          # 全选
python {CUA_TOOL} key tab             # 切换焦点
```

> **⚠ 禁止 `key alt+字母`**：Alt+A 被微信截图拦截，Alt+其他字母同理不可靠。Ribbon 标签切换用 SoM（优先级 3）。

### [优先级 1] Win32 控件查找（~1秒, 瞬时零误差）

适用于：对话框标题/位置、窗口查找

```bash
python {CUA_TOOL} window-info --title "分列"
python {CUA_TOOL} list-controls --title "分列向导"
python {CUA_TOOL} click-control "确定" --title "分列"
```

### [优先级 2] UIA 元素查找（~1.7秒, 适用于 Qt5 控件）

适用于：Qt5 对话框按钮 (确定/取消/下一步)、RadioButton、文本框

```bash
python {CUA_TOOL} find-element "fixedwidth"
python {CUA_TOOL} click-element "next"
python {CUA_TOOL} click-element "确定"
python {CUA_TOOL} list-elements --all --depth 8
```

> **滚动条操作**：禁止使用 `drag-element`（对 Qt5 控件无效）。统一使用 `hover-verify` 定位滑块 + `slow-drag` 拖动：
> ```bash
> python {CUA_TOOL} hover-verify <x> <y>
> python {CUA_TOOL} slow-drag <x1> <y1> <x2> <y2> --steps 30
> ```

### [优先级 3] SoM 标注点击（~2秒, Ribbon 标签首选）

适用于：**Ribbon 标签切换**、小目标、密集 UI 区域

```bash
python {CUA_TOOL} screenshot --annotate --ocr   # 截图 + OCR 标注
python {CUA_TOOL} click-som 数据                  # 按文字点击 Ribbon 标签
python {CUA_TOOL} click-som 5                    # 按编号点击
```

### [优先级 4] OCR 文字识别（~2.5秒, 自绘控件最后手段）

适用于：Ribbon 按钮（非标签切换）、Sheet 标签、屏幕上的任何可见文字。

```bash
python {CUA_TOOL} find-text "分列"
python {CUA_TOOL} click-text "分列"
python {CUA_TOOL} click-text "分列" --then-key e
```

## 操作最佳实践

| 场景 | 正确做法 | 错误做法 |
|------|---------|---------|
| **Ribbon 标签切换** | **SoM** `screenshot --annotate --ocr` → `click-som 数据` | `key alt+字母`（被微信等拦截）、OCR 或坐标点击 |
| Ribbon 按钮 | OCR `click-text "分列"`（Auto-Zone，禁止指定 `--x1/y1/x2/y2`） | 手动指定 OCR 区域或从截图目测坐标 |
| 对话框按钮 | UIA `click-element "确定"` | 截图估坐标 |
| 下拉菜单项 | `click-text "分列" --then-key e` | 分两步 click + key (菜单会关闭) |
| 操作对话框 | Win32 `window-info --title` 获取坐标 | 从全屏截图估算 |
| 滚动条（通用） | `hover-verify` 定位 → `slow-drag` 拖动 | `drag-element`（对 Qt5 无效） |
| Qt5 overlay 滚动条 | `hover-verify` + `slow-drag` | 直接 `drag` 或 `scroll` |

> **⚠ Alt+字母组合键已全面禁用**：被微信截图等全局热键拦截，且 KeyTips 在 Debug 构建中不稳定。

## 常见陷阱

1. **滚动条操作必须用 slow-drag**：`drag-element` 对 Qt5 控件无效。正确流程：先 `list-elements` 找到 ScrollBar 确认方向（水平/垂直），再 `hover-verify` 定位滑块精确位置，最后 `slow-drag --steps 30` 缓慢拖动。
2. **Qt5 overlay 滚动条**：初始不可见，需要 hover 激活。用 `hover-verify` 确认后再 `slow-drag`。
3. **WPS 窗口未最大化**：坐标不稳定。首次初始化时 `focus` + `maximize`，后续无需重复。
4. **Assert 弹窗干扰**：WPS debug 构建会弹 assert。首次初始化时 `dismiss`，后续仅在截图发现弹窗时处理。
5. **绝对禁止从聊天缩放截图估算坐标**：2560×1440 屏幕的截图在聊天中被缩放到 ~1024×576（2.5 倍），缩放比不固定。`crop-zoom` 仅用于视觉确认，不是坐标来源。

## 完整复现示例

```bash
# ========== 首次初始化（仅执行一次）==========
python {CUA_TOOL} dismiss
python {CUA_TOOL} open-file --product et --file "C:/test.xlsx"
python {CUA_TOOL} focus --product et
python {CUA_TOOL} maximize --product et
python {CUA_TOOL} screenshot
# → Read 读取截图，确认文件已打开且 WPS 已就绪

# ========== 操作循环 1: 切换到数据标签（SoM）==========
python {CUA_TOOL} screenshot --annotate --ocr
# → Read 读取标注截图，找到"数据"标签编号
python {CUA_TOOL} click-som 数据
python {CUA_TOOL} screenshot
# → Read 确认已切换到数据标签

# ========== 操作循环 2: 点击"分列" ==========
python {CUA_TOOL} click-text "分列"
python {CUA_TOOL} screenshot
# → Read 确认分列对话框已弹出

# ========== 操作循环 3: 对话框操作 ==========
python {CUA_TOOL} wait-for-window "分列" --timeout 5000
python {CUA_TOOL} click-element "fixedwidth"
python {CUA_TOOL} screenshot
# → Read 确认"固定宽度"已选中

# ========== 操作循环 4: 滚动条拖拽 ==========
python {CUA_TOOL} hover-verify 1012 923
python {CUA_TOOL} slow-drag 1012 923 1312 923 --steps 30
python {CUA_TOOL} screenshot
# → Read 确认滚动条已移动
```

> **注意**：每个操作循环中的 "→ Read" 不是可选注释，是**强制步骤**——必须实际用 Read 工具读取截图并分析结果。

## 截图坐标禁令（铁律）

**绝对禁止从聊天窗口中显示的缩放截图估算屏幕坐标。**

- 聊天中显示的截图被缩放至 ~1024px 宽（原始 2560px 的 40%），缩放比不固定、不可靠
- 从缩放图上"目测"坐标再乘以比例的做法，误差通常 >50px，极易点错元素
- **正确做法**：全部通过程序化定位获取坐标（键盘 > Win32 > UIA > OCR > `crop-zoom` 分析）
- `crop-zoom` 仅用于**视觉确认**，不是坐标来源
