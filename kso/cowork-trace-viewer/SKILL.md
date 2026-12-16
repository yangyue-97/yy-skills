---
name: cowork-trace-viewer
description: 用本地 Web 页面浏览 WPS Cowork / lingxiclaw 的 test、gray、prod Trace 目录或单个文件。支持按会话和请求定位，逐轮展开执行过程、筛选异常、合并连续同通道轮次、缩放时间轴、查看耗时与 Token 分布、搜索原始 Span。用户要求打开 Trace 网页、回放调用、可视化排查报错或耗时时使用。
---

# Cowork 本地 Trace 可视化查看器

**只读本索引，需要参数说明或快捷键时再读 `references/usage.md`。**

| 主题 | 参考文件 |
| --- | --- |
| 启动参数、关联 `_cases/_verdicts/scores`、页面交互与快捷键 | [references/usage.md](references/usage.md) |

## 铁律

1. **纯脚本零依赖、无需模型二次解析**：`scripts/trace_viewer.py` 仅使用 Python 3.10+ 标准库，前端 `scripts/static/index.html` 零外部 CDN 依赖；直接运行脚本起服务即可，不要让模型手动转写或拼接 HTML。
2. **仅本机访问（沙箱外启动）**：默认绑定 `127.0.0.1`；在 Agent 沙箱内启动供本机浏览器访问时，必须设 `BypassSandbox: true` 与 `IsDaemon: true`，按脚本输出告知用户实际 URL。使用 `--no-open` 可关闭自动打开浏览器。
3. **区分统计范围**：会话汇总覆盖多个请求，主区域展示当前 Trace。异常轮数按轮去重，工具报错次数按调用计。时间轴默认隐藏噪音，可随时还原，原始 Span 列表包含噪音。
4. **切换数据源**：点击顶部目录名可输入另一个目录或单文件路径。

## 最短命令链

```powershell
$TV = "$env:USERPROFILE\.agents\skills\cowork-trace-viewer\scripts\trace_viewer.py"

# 打开整个 trace 目录（自动关联同轮 _index.json / _cases.json / _verdicts.json）
python -X utf8 $TV "analysis\traces\<轮次目录名>"

# 打开单个 .txt trace 文件，或指定端口、不自动弹浏览器
python -X utf8 $TV "analysis\traces\<轮次目录名>\<trace_id>.txt" --port 8765 --no-open

# 显式关联评测分数 / 清单 / 归因文件
python -X utf8 $TV "analysis\traces\<轮次目录名>" --cases "analysis\out\<轮次>\_cases.json" --verdicts "analysis\out\<轮次>\_verdicts.json" --scores "<score_summary.json>"
```
