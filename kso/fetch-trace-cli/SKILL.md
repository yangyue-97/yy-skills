---
name: fetch-trace-cli
description: 后台拉取 Unified Tracing / Jaeger trace（test/gray/prod），并在本地用 utosec wasm 把正式环境（prod）的加密 tag 解成明文（用户 query、模型输出、工具入参出参、提示词），可选 --hydrate 回填完整对话上下文。When the user gives trace_id(s) or asks to 拉 trace / 下载 trace / 解密 trace / 看 trace 明文 / 拉正式环境 trace / prod trace，use this skill. No browser needed (browser CDP only as fallback).
---

# fetch-trace-cli

后台拉 trace，**并且在本地把密文解开**——正式环境（`prod`）的 `gen_ai.*` 字段在 ES 里是
`.s` / `.z.s` 加密 tag，纯拉取只能拿到骨架，这个 skill 内置了前端插件的 utosec wasm，能把明文解出来。

```
JWT → ES _msearch 拉 span → 检测 .s/.z.s → MFA 换 decrypt session → wasm 逐 tag 解密 → 体检 → 落 .txt
```

全程不用浏览器；`--cdp-url` 只在 wasm 解不开（插件改版）时兜底。

## 工具路径

```powershell
$TOOL = "$env:USERPROFILE\.cursor\skills\fetch-trace-cli\scripts\trace_fetch.py"   # 与 ~/.dsh/skills/... 是同一份
```

依赖：Python 3.10+、Node 18+（解密引擎）、`pip install lz4`（test 环境的 `.z` 压缩）；
兜底用浏览器时才需要 `pip install playwright`。

## 最常用

```powershell
# 正式环境（prod）：拉 + 解密，一步到位
python -X utf8 $TOOL fetch <trace_id> --env prod --out trace_logs

# 通过报告目录批量（报告里没有 trace_id 行的会列出来，不会整批报错退出）
python -X utf8 $TOOL batch --report-dir <report 目录> --env prod --out trace_logs

# 通过 id 清单批量（推荐：几千条时用这个，--chunk 批量查 ES、--shards 并行解密）
python -X utf8 $TOOL fetch --ids-file ids.txt --env prod --out trace_logs --shards 8

# 按 session_id 拉（Cowork 会话只有 session_id 没有 trace_id 时用）：
# 先按会话反查 trace（一个会话多次请求会有多条），映射落 <out>/_sessions.json，再走正常拉取解密
python -X utf8 $TOOL fetch --sessions 12236536012472475 --env prod --out trace_logs
python -X utf8 $TOOL fetch --sessions-file sids.txt --env prod --out trace_logs --shards 8

# 需要「模型当时到底看到了什么」：解密后再回填完整 input.messages
python -X utf8 $TOOL fetch <trace_id> --env prod --hydrate

# test / gray 同样可用（test 一般是明文，不会触发解密）
python -X utf8 $TOOL fetch <trace_id> --env test --out trace_logs
```

成功时 stdout 是一段 JSON：`results[].output_file / span_count / encrypted / decrypted / residual`，
解密日志在 `<out>/_decrypt.log`，体检结果在 `<out>/_verify.log` 和 JSON 的 `verify` 字段。

**批量时**（>50 条）stdout 只给汇总（`total/ok/failed` + 前 20 条失败），完整结果落
`<out>/_results.json`，别再去终端里翻几千行 JSON。

## 第一次用：JWT + MFA（各一次）

**① JWT**（浏览器 Cookie `kso_jwt_token`，能撑几天）

```powershell
python -X utf8 $TOOL auth set-cookie "<JWT>"
python -X utf8 $TOOL auth status          # 确认登录人 + decrypt session 剩余时间
```

**② MFA**（解密专用，有效期约 4 天）

```powershell
python -X utf8 $TOOL auth mfa-send        # 验证码发到本人手机，一次会话只发一次
python -X utf8 $TOOL auth mfa-verify 123456
```

验证码只能用户自己看手机，**不要替用户猜或跳过**：没有 session 时脚本 exit `3`，
密文原样留在 `<out>/_raw`，过完 MFA 重跑同一条命令即可（不会重新拉）。
也可以一条命令带上：`fetch ... --mfa-code 123456`。

凭据存放在 `%USERPROFILE%\.dsh\state\kso-trace\`（`jwt.txt`、`decrypt_session.json`），
**不在技能目录内**，所以整个技能目录可以安全拷贝；`KSO_TRACE_STATE` 可改位置。

## 产物长什么样

```
<out>/
  <trace_id>.txt        ← 成品：span list JSON（明文），可直接喂下游分析脚本
  _raw/<trace_id>.json  ← ES 原始（含密文），解密对照 + 过期后可重解，--no-keep-raw 可删
  _decrypt.log / _verify.log / _hydrate.log
<out>_hydrated/<trace_id>.txt   ← 只有加 --hydrate 才有（体积约 10 倍）
```

解密只改 tag 的 `key` 和 `value`（`gen_ai.output.messages.z.s` → `gen_ai.output.messages`），
`traceID/spanID/operationName/duration/startTime/tags/logs/references/process` 原样保留。

| 想要 | tag key |
|---|---|
| 用户原话 | `gen_ai.input.messages` 里的 `<user_request>`；或 `gen_ai.input.message_defs` |
| 模型完整入参（含全部历史 + 工具返回） | `gen_ai.input.messages`（需 `--hydrate`） |
| 模型输出正文 / 思考过程 | `gen_ai.output.messages` 的 `parts[].type == "text"` / `"reasoning"` |
| 工具入参出参 | `gen_ai.tool.input` / `gen_ai.tool.output`（配 `gen_ai.tool.name`） |
| 模型与 token | `gen_ai.request.model` / `gen_ai.usage.*` |

## 其它命令

```powershell
# 已有 _raw，只想重解（比如 MFA 续期后）
python -X utf8 $TOOL decrypt --in trace_logs/_raw --out trace_logs/_dec --verify-raw trace_logs/_raw

# 补解残留（只处理还带 .s 的 tag，可反复跑）
python -X utf8 $TOOL decrypt --in trace_logs/_dec --fix

# 只存 ES 原始 hit
python -X utf8 $TOOL fetch <trace_id> --env prod --format raw-es --out ./traces

# 只要密文骨架（不触发 MFA）
python -X utf8 $TOOL fetch <trace_id> --env prod --decrypt never
```

## 批量参数怎么调（几千条时必看）

| 参数 | 默认 | 说明 |
|---|---|---|
| `--ids-file` | 无 | id 清单，每行一个/多个；空行与 `#` 忽略 |
| `--chunk` | 50 | 每批 `_msearch` 查多少条 trace；批量查比一条一查快一个量级 |
| `--workers` | 4 | 并发查询的批数（拉取卡在 ES 响应时间上，4–6 路基本打满） |
| `--shards` | 0（自动） | 解密并行进程数；按条数自动取 1/2/4/6，也可显式 `--shards 12` |

实测（prod，同一批 doccli trace）：

| 配置 | 用时 | 每条 |
|---|---|---|
| 拉取，1 线程串行 | ~150 条/分 | —— |
| 拉取，6 线程 + 紧凑 JSON | ~5,000 条/分 | 500 条 7.8s |
| 解密，1 片（60 条） | 177s | 2.9s |
| 解密，12 片（120 条） | 32.3s | 0.27s |
| 解密，16 片（120 条） | 29.6s | 0.25s（限流翻倍，不建议） |

瓶颈是 `record-key` 的 HTTPS 往返，所以分片近似线性加速。每个分片是**独立 node 进程 + 独立 wasm 实例**；
**不要**在同一进程里并发（wasm 里的 ECDH 私钥是单例，会互相覆盖）。分片多了会偶发 429，
node 侧自带退避重试，日志里 `限流 N` 属正常。

内存：分批「查完就落 `_raw`」，不把全部 span 攒在内存里（1.4 万条 ≈ 7 GB，会 OOM）。
中断了直接重跑同一条命令：已有成品跳过、已有 `_raw` 复用、只有没拉到的会补。

## 验收标准（别拿"失败 0"当结论）

1. `plaintext_ok: true` 且 `residual: 0`；有密文的环境（prod/gray）还要 `decrypted: true`；
   （test 环境本来就是明文，`encrypted/decrypted` 都是 `false`，只看 `plaintext_ok`）
2. `_verify.log` 末尾是 `✅ 零残留，结构与原始完全一致`；
3. 抽查 `gen_ai.tool.input` 的**唯一值个数**接近总数——全一样说明踩了「只按 tag 名存结果」的坑。

任何一条不满足都不算完成：`residual > 0` 就 `decrypt --fix`，`needs_mfa` 就重过 MFA。

## 常见问题

| 现象 | 处理 |
|---|---|
| exit `3` + `needs_jwt` | JWT 没了 → `auth set-cookie` |
| exit `3` + `needs_mfa` / 日志里有 `MFA 错误 N` | session 过期/被拒 → `auth mfa-send` + `auth mfa-verify` |
| exit `1` + `No spans in env 'xxx'` | trace 不在这个环境，换 `--env`（test/gray/prod） |
| exit `1` + `session 反查后没有任何 trace` | 会话不在这个环境，或会话建立前就失败（如冷启动网络异常）——换 `--env` 或确认 session_id；映射与 missing 清单见 `<out>/_sessions.json` |
| `_msearch HTTP 403` | 用了 `_search`；ES 只开 `_msearch` |
| 返回体乱码 | 服务端强制 gzip，脚本已按 `Content-Encoding` 解；自己在别的脚本里调要同样处理 |
| `找不到 node` | 装 Node.js 18+，或设 `NODE_EXE` 指向 `node.exe` |
| wasm 报错 / 解密行为变了 | 插件改版 → `python scripts/extract_wasm.py` 重新抽 wasm；或临时用 `--cdp-url` 兜底 |
| 残留 > 0 但"失败 0" | 偶发 429 限流丢 tag，跑 `decrypt --fix` 并复查 `residual` |

## Agent 检查清单

- [ ] 先问清是哪个环境；正式环境用 `--env prod`
- [ ] 只有 session_id 时走 `--sessions` / `--sessions-file`（先反查再拉，映射在 `<out>/_sessions.json`；反查不到的会话逐条报 missing）
- [ ] 已指定 `--out`；按轮次落 `analysis/traces/<轮次目录>/`（见仓库 AGENTS.md §9）
- [ ] 失败时如实报 `needs_jwt` / `needs_mfa` / `residual`，不要用密文骨架冒充明文
- [ ] 收尾回报 `output_file` 路径 + `span_count` + `residual=0`

## 退出码

| code | 含义 |
|---|---|
| 0 | 成功（含「本来就不需要解密」） |
| 1 | 失败（trace 不存在、解密残留、体检不过） |
| 2 | 参数错误 |
| 3 | 需要 JWT，或需要 MFA 验证码 |

## 参考

- [reference/env-mapping.md](reference/env-mapping.md) —— test/gray/prod 的数据源、索引与加密情况
- [reference/prod-decrypt.md](reference/prod-decrypt.md) —— 解密链路原理（wasm、record-key、三条铁律）
- [reference/jwt-refresh.md](reference/jwt-refresh.md) —— JWT / MFA 刷新
- [reference/cdp-browser.md](reference/cdp-browser.md) —— wasm 不可用时的浏览器兜底
