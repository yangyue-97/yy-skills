# 管道协议、安全机制与排错表

## 1. 通道与三端兼容

```text
Windows : \\.\pipe\wpsdriverlocal_<APP>_<pid>
macOS   : ~/Library/Containers/com.kingsoft.wpsoffice.mac/Data/wpsdriverlocal_<APP>_<pid>
Linux   : /tmp/wpsdriverlocal_<APP>_<pid>
```

- `<APP>`：`WPS`（文字 `wps.exe`）/ `ET`（表格 `et.exe`）/ `WPP`（演示 `wpp.exe`）/ `PDF`（`wpspdf.exe`）。
- 探针 `PROBE_JS` 同时兼容 `ActiveDocument` / `ActiveWorkbook` / `ActivePresentation`，并返回当前进程打开的文档数 `doc_count`。
- 单个异常进程探针失败不会打断 `ps` / `check` 的全量扫描，会在对应行输出 `error` 字段。

## 2. 报文、Session 复用与端到端超时

1. **HTTP/1.1 + Content-Length 分帧**：
   - `POST /session` → 获取 `sessionId`
   - `POST /session/<sessionId>/execute/script/evaluate`（同一次命令内复用同一个 `sessionId`，如 `eval` 里的文档核对 + 分块注入 + 脚本执行）
   - 退出时尽力 `DELETE /session/<sessionId>` 释放资源。
2. **OVERLAPPED 端到端超时**：
   - 命名管道以 `FILE_FLAG_OVERLAPPED` 打开，`WriteFile` 与 `ReadFile` 共享 `--timeout-ms`（默认 `20000`）截止时间；
   - 超时后自动 `CancelIo` 并报错退出，避免 WPS 弹窗或 JS 死循环导致脚本永久挂死；
   - 按 4KB/64KB 分块读取并严格校验 `Content-Length`，响应截断时明确报错。

## 3. 同步执行与原子库注入（`kwpsapiex/wps.js`）

- **必须同步**：`wps_driver` 不泵微任务/事件循环，`await` / `Promise.then` / `setTimeout` 均不可用；脚本统一包进同步 IIFE + `new Function`，支持顶层 `return`。
- **路径自动发现优先级**（`--auto-inject` / `inject`）：
  1. 显式 `--inject <path>`；
  2. 环境变量 `WPS_KWPSAPIEX` 或 `WPS_LIVE_INJECT`；
  3. 共享配置 `%USERPROFILE%\.config\cowork-skills\env.local.json`（支持 `COWORK_SKILLS_CONFIG` / `--config`）中的 `repos.kwpsapiex_src`；
  4. `WPS_WORKSPACE_ROOTS` / `CURSOR_WORKSPACE_ROOTS` 下受限深度（≤5 层、排除 `.git`/`node_modules`/`wps_build`/`.bak*`）搜索 `kwpsapiex/wps.js`。
- **并发安全的原子注入**：按 60,000 字符分块拼入临时全局变量 `globalThis.__wps_live_buf_<nonce>`，全部成功后再原子切换到 `globalThis.__wps_live_lib` 与 `globalThis.__wps_live_hash`（SHA256 前 16 位）并删除临时变量。
- **跨次复用**：进程内 `globalThis.__wps_live_hash` 非空时，后续 `eval` 默认自动启用已注入库（传 `--no-lib` 可屏蔽，`--force-inject` 强制重载）。

## 4. 多实例防误伤与文档生命周期

- **拒绝盲选**：`discover()` 发现多个带活动文档的 WPS 进程且未传 `--pid` / `--doc` 时，直接报错并列出全部 `pid + active_document`。
- **执行前核对**：`eval` / `close` 支持 `--expect-doc <子串>`，执行用户代码前先核对当前 `ActiveDocument.Name`，不匹配立即中止。
- **生命周期**：`open --file <path> [--read-only]` 按 `--app` 分发 `kwps/ket/kwpp.Application`，对路径做 `.resolve()` 后轮询直到管道就绪；`close [--save]` 默认不保存关闭（`Close(0)`）。
- **统一输出**：全部子命令固定返回 `"ok": true/false` 与 `"elapsed_ms"`；`eval --out <file.json>` 可落盘结构化实测证据；`check` 在配置了 `env.local.json` 时附带 `deployed_wps_js` 下发池哈希供对比。

## 5. 常见错误排错表

| 现象 | 常见原因 | 处理方式 |
|---|---|---|
| `管道不可达`（`WinError 5`） | Windows 沙箱拦截命名管道，或权限隔离/管道已断开 | 在沙箱外放行管道访问（`BypassSandbox`），或先 `ps` 核对 pid |
| `管道不可达`（`WinError 2`） | 进程已退出，或 WPS 构建不带 `wps_driver` | 启动带 `wps_driver` 的内部/考试包，跑 `ps` |
| `管道不可达`（`WinError 231`） | 管道忙（上一条请求未结束） | 稍候重试 |
| `管道读取超时` | 脚本耗时超限、死循环，或 WPS 弹出模态对话框 | 检查 WPS 窗口有无弹窗，或调大 `--timeout-ms` |
| `检测到 N 个打开文档的进程，拒绝盲选` | 桌面同时打开了多个 WPS 实例 | 显式传 `--pid <pid>` 或 `--doc <文档名子串>` |
| `文档安全校验失败` | `--expect-doc` 与当前活动文档名不匹配 | 切换正确标签页或核对 `--pid` 后重试 |
| `await is only valid in async functions` | 通道同步执行，不支持 `await` | 改为同步 JSAPI 调用 |
| `回执不是 JSON` / `管道响应截断` | 驱动版本不匹配或进程中途崩溃 | 重启同版本 WPS 后重跑 `check` |
