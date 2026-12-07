---
name: wps-jsapi-live
description: >-
  在本机已打开的 WPS 进程里直接执行原生 JSAPI（Application.* / kwpsapiex），
  走 wps_driver 命名管道（\\\\.\\pipe\\wpsdriverlocal_WPS_<pid>），与线上
  client_execute_wps_jsapi_v8 同一条通道，不需要调试端口、不需要加载项页。
  当用户说「实时调 WPS」「在本机 WPS 里跑这段 JS」「Application.ActiveDocument」
  「kwpsapiex」「wps-jsapi-live」「本地 JSAPI 调试」，或需要对已打开文档立即执行代码时触发。
  Use when the user wants to execute WPS Word JSAPI live against a local WPS process.
---

# WPS JSAPI Live（命名管道通道）

在**本机正在运行的 WPS** 里执行 JS。JS 跑在 WPS 进程内的 V8 中，
通道与考试/线上 `client_execute_wps_jsapi_v8` 完全一致——本地通过 = 线上同源行为。

## 铁律

1. **只用本 skill 的脚本**：`wps_live.py`。不要改用 COM 执行 JS、不要新起 WPS 实例、不要臆造通道。
2. **小步提交**：一次只做一件事，拿不准就先 `return` 读数，再决定下一步。
3. **变量不跨次保留，文档状态保留**：每次 `eval` 是独立函数作用域；文档被你改了就是改了。
4. **写操作前先读**：批量删除/覆盖前，先用同样的代码 `return` 出将要影响的范围。

## 工具路径

```powershell
$TOOL = "$env:USERPROFILE\.dsh\skills\wps-jsapi-live\scripts\wps_live.py"
```

## 前置（失败先跑 check）

1. WPS 已启动，且是**带 wps_driver 的构建**（内部包/考试包；普通发行版没有该管道）
2. 目标文档已在该进程里打开（`Application.ActiveDocument` 指向它）
3. `pywin32` 已安装（管道传输；`open` 命令还需要 COM）

```powershell
python $TOOL check
```

`ok: true` + `targets` 里有 `active_document` 才算就绪。

## 命令

| 命令 | 用途 |
|---|---|
| `ps` | 列出所有 wps 进程：pid、管道是否可达、各自的活动文档 |
| `check` | 一键探测：选定 pid、活动文档、已注入库的哈希 |
| `eval` | 执行 JS（`--code` / `--file` / stdin） |
| `inject` | 只注入库（kwpsapiex/wps.js），不执行 |
| `open` | 用 COM 打开文档并定位 pid（`--file`） |

### 探查

```powershell
python $TOOL ps
python $TOOL check
```

多实例（多个 wps.exe）时，`ps` 看哪个 pid 上挂着目标文档，后续命令加 `--pid`。

### 执行

```powershell
python $TOOL eval --code "return Application.ActiveDocument.Name"
python $TOOL eval --file snippet.js
```

可用顶层 `return`；回执固定为 JSON：

```json
{ "ok": true,  "result": <可序列化值> }
{ "ok": false, "error": "...", "stack": "..." }
```

需要结构化回传时 `return {ok:true, data:{...}}`，或直接 `return JSON.stringify(...)`。

### 注入 kwpsapiex（高级 API）

```powershell
# 显式路径
python $TOOL eval --inject "E:\branch\...\kwpsapiex\wps.js" `
    --code "return typeof insertPageNumber"

# 或环境变量 + 自动发现
$env:WPS_KWPSAPIEX = "E:\branch\...\kwpsapiex\wps.js"
python $TOOL eval --auto-inject --code "return insertPageNumber({sectionBegin:1,sectionEnd:1})"
```

注入细节（对写库的人重要）：

- 库源码按 60KB 分块塞进进程的 `globalThis.__wps_live_lib`，执行时拼进函数体再跑；
- 按 **sha256 前 16 位** 缓存：文件没变就跳过注入（`cached: true`）；改了文件下次自动重注入；
- `--force-inject` 强制重载；进程重启后缓存自然失效。

### 打开文档

```powershell
python $TOOL open --file "D:\tmp\report.docx"
```

只做「打开 + 激活 + 定位 pid」，不执行 JS。

## 代码约定

- **同步执行**：该通道不泵事件循环，`await`/`Promise.then` 永远不会完成。
  写成同步代码；JSAPI 本身都是同步调用，不需要 async。
- 根对象：`Application`（等价 VBA Application）；活动文档：`Application.ActiveDocument`
- 可用顶层 `return`；回执固定为 JSON：`{ok:true,result}` / `{ok:false,error,stack}`
- 每次执行是独立函数作用域（变量不残留），但 `globalThis` 跨次保留
- 集合属性（`Paragraphs.Count`、`Fields.Count`）**循环外缓存**，见 `wps-word-js-coding-standards`
- 返回指针/对象会失败：只回传可 JSON 序列化的值（字符串、数字、数组、普通对象）
- 保存：显式 `Application.ActiveDocument.Save()` 或 `SaveAs2(path)`；不保存则只在内存生效

## 失败处理

| 现象 | 原因 | 动作 |
|---|---|---|
| `没有可用目标` | WPS 未启动 / 该构建无驱动 / 文档未打开 | 先 `ps`；确认是内部构建；打开文档 |
| `管道不可达`（错误码 2/5） | 管道名第三段不是该 pid，或进程已退出 | `ps` 重新取 pid；`--pid` 显式指定 |
| `回执不是 JSON` | 驱动版本不匹配 | 换与 WPS 同版本的 driver；用 `ps` 确认能用 |
| `创建 session 失败` | 该进程 driver 未就绪 | 重启 WPS 后重试 |
| `ActiveDocument` 为空 | 没打开文档 | `open --file` 或手动打开 |
| 注入后 `typeof xxx` 是 undefined | 库没注入 / 注入的是旧文件 | `--auto-inject`，或 `--force-inject` 重注 |
| `await is only valid in async functions` | 通道同步执行，不支持 await | 改同步写法，见「代码约定」 |
| 返回中文乱码 | 编码链路 | 回执是 UTF-8 JSON；确认终端 `chcp 65001` |

## 与其它通道的关系

| 通道 | 命令 | 适用 |
|---|---|---|
| 命名管道（本 skill） | `wps_live.py eval` | 本地调试、回归验证、开发闭环；与线上同源 |
| 线上 Agent 工具 | `client_execute_wps_jsapi_v8` | 考试/生产链路，由宿主调用 |

**不要**为了本地调试去改线上调用方式；两者共用同一份 `kwpsapiex/wps.js` 源码即可。

## 相关 skill

- `wps-word-js-coding-standards`：写 JSAPI 的性能与规范（集合缓存、IIFE 规则）
- `preserve-file-encoding`：改 `wps.js` 时保持 UTF-8 无 BOM + CRLF
- `kos-exam-rootcause`：从机评结果反查模型调用（与本 skill 方向相反）
