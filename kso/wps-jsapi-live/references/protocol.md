# 管道协议与实现细节

本文件解释 `scripts/wps_live.py` 背后的东西，排查问题时看这里。

## 1. 通道

```
Windows : \\.\pipe\wpsdriverlocal_<APP>_<pid>
macOS   : ~/Library/Containers/com.kingsoft.wpsoffice.mac/Data/wpsdriverlocal_<APP>_<pid>
Linux   : /tmp/wpsdriverlocal_<APP>_<pid>
```

- `<APP>`：`WPS`（文字）/ `ET`（表格）/ `WPP`（演示）/ `PDF`
- 第三段：**该组件进程的 pid**（新构建）。老构建是实例序号（从 1 起），
  所以不能硬编码 `_1`——先枚举进程，再拿 pid 拼管道名。

`ps` 命令就是「枚举进程 → 逐个探测管道 → 报出挂着的文档」。

## 2. 报文

所有请求都是 HTTP/1.1 文本，靠 `Content-Length` 分帧（管道没有天然消息边界）：

```
POST /session HTTP/1.1
Content-Type: application/json
Content-Length: <n>
Connection: close

{}
```

回执：

```json
{ "isSuccess": true, "value": { "sessionId": "..." } }
```

之后每个动作都要带 session：

```
POST /session/<sessionId>/execute/script/evaluate
{ "script": "<js 源码>" }
```

回执：

```json
{ "isSuccess": true, "value": "<脚本 return 的值>" }
```

- 失败时 `isSuccess: false`，`value` 里通常是错误信息；
- 脚本本身抛异常不会让请求失败——`isSuccess` 仍是 true，异常信息在 `value` 里，
  所以 `wps_live.py` 把用户代码包进 `try/catch` 并返回 `{ok:false,error,stack}`。

## 3. 为什么包成 IIFE + new Function

用户代码可能写顶层 `return`。执行侧统一包成：

```js
(function () {
  try {
    /* 注入的库源码 */
    /* 用户代码 */
  } catch (e) { return JSON.stringify({ok:false, error:..., stack:...}) }
})()
```

库源码和用户代码拼在同一个函数体里，所以库里的顶层 `function` / `var` 对用户代码可见，
且**每次 eval 都是新的作用域**——不会出现「上次的变量这次还在」。

## 3.1 必须同步：这个通道不泵微任务

实测结论（2026-10，真实 WPS 进程）：

- 脚本返回 Promise 时，driver 直接把 **`"Promise"` 字符串**当结果回给你；
- `promise.then(...)` 的回调**永远不会执行**——宿主不在两次请求之间跑事件循环；
- 因此 `await` 在这里没有任何意义，只会在 `new Function` 编译期报
  `SyntaxError: await is only valid in async functions`。

所以用户代码一律写成同步形式。好处是行为可预测：一条请求 = 一次执行 = 一个结果；
不会出现「代码还在后台跑，我已经拿到半截数据」的竞态。

> 这也意味着 `setTimeout`、`fetch` 这类异步原语在本通道不可用。
> 需要等待的场景（比如等排版刷新）请改用「再发一条请求读状态」的方式模拟。

## 4. 库注入（kwpsapiex/wps.js）

`wps.js` 常有几十万字符，直接塞进请求体会超长或撞引号，因此分两步：

1. 按 60,000 字符切块，每块：
   `globalThis.__wps_live_lib += "<json 转义后的片段>";`
2. 记录 `sha256(源码)[:16]` 到 `globalThis.__wps_live_hash`。

执行时把 `globalThis.__wps_live_lib` 读出来拼进函数体。

缓存语义：

- 每次 `eval` 先比对哈希，一致就跳过注入（`cached: true`）；
- 改完 `wps.js` 保存，下一次 `eval` 自动重注入（**不用重启 WPS**）；
- `--force-inject` 强制重灌；进程重启后全局变量消失，缓存自然失效。

> 分块大小 60KB 是实测值：太小会多几百次往返，太大在部分构建上会触发
> 管道写超时。想调就改 `CHUNK`。

## 5. pid 定位

1. `tasklist /FI "IMAGENAME eq wps.exe"` 拿候选（失败退回 `EnumProcesses`）；
2. 逐个连管道，问一句 `Application.ActiveDocument.Name`；
3. 能答且文档名匹配的就是目标；多个都有文档时，优先取「有活动文档」的第一个。

所以「文档已打开」很重要。没有活动文档时 `ActiveDocument` 为 null，
探测仍然成功（说明管道活着），但 `eval` 应当先 `open`。

## 6. 与 CDP 通道的差异（为什么不再用）

| | 命名管道 | CDP |
|---|---|---|
| 前置 | WPS 在跑即可 | 必须 `--remote-debugging-port` + 加载项页 |
| 执行上下文 | WPS 进程内 V8 | 加载项页面的 JS 上下文 |
| 与线上一致性 | 同一条 driver 通道 | 只是「调到了同一个对象模型」 |
| 失败可见性 | 每步有 JSON 回执 | DevTools 协议错误较绕 |

CDP 唯一优势是能看页面 console；本 skill 不再提供，需要时直接用浏览器 DevTools。

## 7. 常见错误码

| 现象 | 含义 |
|---|---|
| PyInstaller 式 `OSError: [WinError 2]` | 管道不存在（进程退出/构建不带 driver） |
| `[WinError 5]` | 拒绝访问（权限或已断开的管道） |
| `[WinError 231]` | 管道忙（上一个请求未结束），重试即可 |
| `回执不是 JSON` | 版本不匹配，或请求打到了别的服务 |
| `sessionId 缺失` | driver 未初始化完成，稍等或重启 WPS |
