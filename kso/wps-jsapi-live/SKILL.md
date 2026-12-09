---
name: wps-jsapi-live
description: >-
  在本机已打开的 WPS/ET/WPP 进程里直接执行原生 JSAPI（Application.* / kwpsapiex），
  走 wps_driver 命名管道（\\.\pipe\wpsdriverlocal_<APP>_<pid>），与线上
  client_execute_wps_jsapi_v8 同一条通道，不需要调试端口、不需要加载项页。
  当用户说「实时调 WPS」「在本机 WPS 里跑这段 JS」「Application.ActiveDocument」
  「kwpsapiex」「wps-jsapi-live」「本地 JSAPI 调试」，或需要对已打开文档立即执行代码、
  做内核边界 L1 实测或改后接口秒级烟测时触发。
  Use when the user wants to execute WPS Word/ET/WPP JSAPI live against a local WPS process.
---

# WPS JSAPI Live（命名管道通道）

**只读本索引，按需查阅 `references/*.md`。** 本工具与线上 `client_execute_wps_jsapi_v8` 共用同一条 `wps_driver` V8 通道——本地实测通过 = 线上同源行为。

| 参考文档 | 内容 |
|---|---|
| [references/protocol.md](references/protocol.md) | 管道协议、OVERLAPPED 超时、原子库注入、多实例防误伤与排错表 |
| [references/examples.md](references/examples.md) | 读文档概况、段落/页眉脚、kwpsapiex 注入、安全读写与证据落盘示例 |

## 铁律

1. **只用本技能脚本 `scripts/wps_live.py`**：不要改用 COM 执行 JS，不要臆造通道；跨机器自动读取 `%USERPROFILE%\.config\cowork-skills\env.local.json` 的 `repos.kwpsapiex_src`（支持 `--config` / `WPS_KWPSAPIEX`）。
2. **防误伤真实文档**：存在多个打开文档的 WPS 进程时脚本会自动拒绝盲选；写操作前必须核对 `active_document` 并传 `--doc` / `--expect-doc`，或在临时副本上实验完用 `close`（默认不保存）清理。
3. **同步执行、先读后写**：通道不泵事件循环（不支持 `await` / `Promise` / `setTimeout`）；批量删除/覆盖前先 `return` 影响范围，且只回传可 JSON 序列化的值。
4. **单次注入跨 `eval` 生效**：`inject` 或 `eval --auto-inject` 会按 SHA256 前 16 位原子注入并缓存；后续 `eval` 自动使用已注入库（传 `--no-lib` 可显式屏蔽，`--force-inject` 强制重载）。
5. **UTF-8 与沙箱说明**：统一使用 `python -X utf8` 调用；Windows 沙箱默认拦截命名管道并报 `[WinError 5]`，需放行管道访问（`BypassSandbox`）。

## 最短命令链

（将 `$WL` 指向本技能目录下的 `scripts/wps_live.py`，默认联合根为 `%USERPROFILE%\.agents\skills\wps-jsapi-live\scripts\wps_live.py`。）

```powershell
python -X utf8 $WL check
python -X utf8 $WL ps
python -X utf8 $WL open   --file "<测试副本.docx>" --read-only
python -X utf8 $WL inject --auto-inject --doc "<文档名子串>"
python -X utf8 $WL eval   --doc "<文档名子串>" --expect-doc "<文档名子串>" --code "return Application.ActiveDocument.Name"
python -X utf8 $WL eval   --auto-inject --file snippet.js --expect-doc "<文档名子串>" --out "<evidence.json>"
python -X utf8 $WL close  --doc "<文档名子串>" --expect-doc "<文档名子串>"
```

## 关联技能

- `cowork-trace-analysis`：对 `A/B` 类边界缺陷做 L1 实测坐实（如公式 600 行上限）
- `cowork-trace-to-eval`：验证脱敏样张与黄金标答在真实 WPS 内的触发边界
- `cowork-fix-and-verify`：Phase 2 修改 `wps.js` 后的秒级接口烟测
- `wps-word-js-coding-standards` / `preserve-file-encoding`：JSAPI 编码性能与文件编码规范
