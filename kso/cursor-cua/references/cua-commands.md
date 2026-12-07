# CUA 工具命令完整参考

```bash
CUA_TOOL = {CODING}/.wps-debug/tools/cursor_cua.py
```

## 基础操作

| 命令 | 说明 | 示例 |
|------|------|------|
| `screenshot` | 截取全屏或 WPS 窗口 | `screenshot` / `screenshot --window-only` |
| `click` | 点击屏幕坐标 | `click 520 340` / `click 520 340 --button right` |
| `double-click` | 双击 | `double-click 520 340` |
| `scroll` | 滚动 | `scroll 500 300 -d down -a 3` |
| `type` | 输入文本 | `type "Hello"` |
| `key` | 按键/组合键 | `key enter` / `key ctrl+a` |
| `drag` | 普通拖拽 | `drag 100 200 400 200` |
| `slow-drag` | 分步拖拽（Qt5 兼容） | `slow-drag 1012 923 1312 923 --steps 30` |
| `wait` | 等待 | `wait 2000` |
| `dismiss` | 关闭 assert 弹窗 | `dismiss` |
| `focus` | WPS 窗口前台 | `focus --product et` |
| `maximize` | Win32 最大化窗口（跨 VD） | `maximize --product et` |

## 精确定位

| 命令 | 说明 | 示例 |
|------|------|------|
| `window-info` | 获取窗口精确坐标 | `window-info --title "分列"` |
| `pixel-scan` | 像素扫描定位元素 | `pixel-scan 998 920 1560 930` |
| `hover-verify` | 悬停验证元素 | `hover-verify 1012 923` |
| `crop-zoom` | 裁剪屏幕区域并放大 | `crop-zoom 960 700 1560 980 --zoom 3 -o d.png` |

## 复合命令（推荐优先使用）

| 命令 | 说明 | 示例 |
|------|------|------|
| `open-file` | 启动 WPS + 打开文件 + 等待就绪 | `open-file --product et --file "C:/test.xlsx"` |
| `click-relative` | 相对窗口坐标点击 | `click-relative 300 150 --title "分列"` |
| `scan-click` | 扫描区域 → 计算中心 → 点击 | `scan-click 350 20 500 35` |
| `wait-for-window` | 等待对话框出现 | `wait-for-window "分列" --timeout 5000` |
| `goto-cell` | COM/Name Box 导航到单元格 (ET) | `goto-cell A2` / `goto-cell A:A` / `goto-cell A1:B10` |

## 虚拟桌面 & 录制

| 命令 | 说明 | 示例 |
|------|------|------|
| `vd-setup` | WPS 移到虚拟桌面（不影响主桌面） | `vd-setup --product et` |
| `vd-teardown` | 移回主桌面 + 清理 | `vd-teardown` |
| `vd-borrow` | 临时将 WPS 借调到主桌面（批量操作） | `vd-borrow` |
| `vd-return` | 将 WPS 归还到虚拟桌面 | `vd-return` |
| `vd-switch-to` | 切换到 WPS 虚拟桌面 | `vd-switch-to` |
| `vd-switch-back` | 切回主桌面 | `vd-switch-back` |
| `vd-screenshot` | PrintWindow 截图（无需切桌面） | `vd-screenshot -o screen.png` |
| `record-start` | 开始录制 CUA 命令 | `record-start` (需设 `CUA_RECORDING=1`) |
| `record-stop` | 停止录制 | `record-stop` |
| `replay-export` | 导出独立回放脚本 | `replay-export -o replay.py --mode inprocess` |
| `replay-run` | 进程内回放 (智能等待+检查点) | `replay-run --checkpoint-interval 5` |

## Pipeline 模式

操作命令支持 `--screenshot` (`-s`) 标志，操作后自动等待+截图：

| 参数 | 说明 | 示例 |
|------|------|------|
| `--screenshot` / `-s` | 操作后自动截图 | `click 500 300 -s` |
| `--sdelay` | 截图前等待毫秒 (默认 500) | `click 500 300 -s --sdelay 300` |

> 适用于所有操作命令（click, key, type, scroll, drag 等），不适用于 screenshot, wait, find-* 等只读命令。

## key 命令语法速查

```
enter  esc  tab  delete  backspace
left  right  up  down  home  end
f2  f4  f5  ...
ctrl+c  ctrl+v  ctrl+a  ctrl+z
shift+right  ctrl+shift+right
alt+f4  ctrl+w
```

## RTL/BiDi 文本

- `shift+right` → 向视觉右方选中（RTL 中是向逻辑开头方向）
- `home` → 视觉最右端（RTL 中是逻辑开头）
- `end` → 视觉最左端（RTL 中是逻辑末尾）
- 复现前必须确认文本方向！

## 窗口事实（Debug 构建）

- **所有产品的进程名都是 `wps`**，不是 `et.exe` 或 `wpp.exe`
- **所有窗口标题都包含 "WPS Office"**，不包含 "ET"、"WPP" 等
- ET 新建文档标题：`工作簿1 - WPS Office`
- WPS Writer 新建文档标题：`(文档名) - WPS Office`
- WPP 新建文档标题：`(演示名) - WPS Office`
- Debug 构建启动较慢（5-10 秒）

## 时序规则

- **每个 CUA 操作（click/key/type）之后，必须截图 + Read 读取 + 分析确认结果，再继续下一步。**
- 打开文件 / 切换 tab 后 `wait 2000`，再截图验证。
- 如果操作依赖 UI 渲染完成，`wait 1000` 后再截图。
- CUA 所有坐标均为**屏幕绝对坐标**。
- **禁止连续执行多个操作而不截图验证中间结果。**

## 禁止事项

- **禁止 Alt+字母组合键**（如 `key alt+a`）。被微信截图等全局热键拦截。Ribbon 标签用 SoM。
- **禁止截图→缩放→目测坐标**。必须用 Win32 / UIA / SoM / OCR 程序化定位。
- **禁止直接使用 `pyautogui` 或 `ctypes` 编写临时脚本**。所有操作通过 `cursor_cua.py` 命令。
- 定位策略优先级：键盘（Enter/Esc/Ctrl+组合）→ Win32 `find-control` → UIA `click-element` → SoM `click-som` → OCR `click-text`。
