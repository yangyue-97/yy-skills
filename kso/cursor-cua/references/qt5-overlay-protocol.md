# Qt5 Overlay 元素交互协议

标准方法（键盘/Win32/UIA/SoM/OCR）全部失败时，目标可能是 Qt5 overlay 元素。

**特征**：UIA 不可见、hover 才短暂显示、hit-test 极小（3-25px）、直接跳过去就消失。

## 滚动条：实时像素分析 + 拖拽（首选）

单个 Python 脚本内完成全流程，不允许分步调用外部命令：

```python
import pyautogui, ctypes, ctypes.wintypes, time
pyautogui.FAILSAFE = False; pyautogui.PAUSE = 0

user32 = ctypes.windll.user32
hwnd = DIALOG_HWND  # window-info 获取
user32.SetForegroundWindow(hwnd); time.sleep(0.5)

rect = ctypes.wintypes.RECT()
user32.GetWindowRect(hwnd, ctypes.byref(rect))
dx_l, dx_r = rect.left + 15, rect.right - 25
cy = (rect.top + rect.bottom) // 2

# 1. hover + scroll 触发 overlay
pyautogui.moveTo((dx_l + dx_r) // 2, cy, duration=0.2)
time.sleep(0.3); pyautogui.scroll(-1); time.sleep(0.15)

# 2. 实时截图 + 像素扫描 RGB(200-220) 灰色簇
img = pyautogui.screenshot()
rows = []
for y in range(rect.bottom - 120, rect.bottom - 60):
    gx = [x for x in range(dx_l, dx_r)
          if all(abs(c - img.getpixel((x,y))[0]) < 10
                 for c in img.getpixel((x,y))) and 200 <= img.getpixel((x,y))[0] <= 220]
    if len(gx) >= 10 and max(gx)-min(gx) < 200:
        rows.append((y, min(gx), max(gx)))

if rows:
    m = rows[len(rows)//2]
    tx, ty = (m[1]+m[2])//2, (rows[0][0]+rows[-1][0])//2
    # 3. 逐像素移到滑块（不停顿，保持 overlay）
    for y in range(cy, ty+1): pyautogui.moveTo(tx, y, duration=0.003)
    # 4. 立即拖拽
    pyautogui.mouseDown(button='left'); time.sleep(0.05)
    for x in range(tx, dx_r-10): pyautogui.moveTo(x, ty, duration=0.002)
    time.sleep(0.1); pyautogui.mouseUp(button='left')
```

| 要素 | 说明 |
|------|------|
| scroll 触发 | `scroll(-1)` 确保 overlay 可见 |
| 像素匹配 | 滑块 RGB ≈ (214,214,214)，灰色簇 ≥10px 宽 <200px |
| 无间断移动 | 逐像素移到滑块，不停顿 |
| 立即 mouseDown | 0 延迟按下鼠标 |

**备选：点击轨道**（多次 click 累积 page scroll，适合精度不够时）

## 非滚动 overlay：crop-zoom + 渐进式轨迹

1. `GetWindowRect(hwnd)` → 精确屏幕坐标
2. `crop-zoom --zoom 10` → 定位目标（**必须 10x**，5x 误差 10+px）
3. 坐标转换：`screen_x = crop_left + zoomed_x / zoom`
4. 渐进式移动：`moveTo(远处)` → `moveTo(内容区)` → 逐像素到目标 → 交互
