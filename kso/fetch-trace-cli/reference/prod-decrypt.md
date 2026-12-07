# 正式环境（prod）trace 怎么解密

`prod` 的 `gen_ai.*` tag 在 ES 里是密文：`gen_ai.input.messages.z.s`、`gen_ai.tool.input.z.s` …
服务端**没有**「返回明文」的接口——解密全在前端插件 `kso-unified-tracing` 的 wasm 里做，
所以本 skill 做的是复刻前端那套：`license → probe → record-key → ingest → decrypt`。

```
python trace_fetch.py fetch <id> --env prod
  └─ ES _msearch              ← 只拿骨架（密文原样），落 <out>/_raw/<id>.json
  └─ decrypt_traces.js        ← node + utosec.wasm，逐 tag 换成明文
  └─ verify.py                ← 残留必须 0、span 数与顺序必须与原始一致
  └─ <out>/<id>.txt           ← 成品明文
```

## 三条铁律（违反会拿到「看着完整、内容全错」的数据）

1. **`probe → record-key → ingest → decrypt` 必须严格串行。**
   wasm 里 ECDH 私钥是单例，并发会互相覆盖，报 `ecdh private key not found` /
   `ecdh decrypt: authentication failed`。插件里也是 `await` 顺序跑的。
   *要加速就多开进程分片（`--shard k/n`），不是在一个进程里并发。*

2. **解密结果必须按 `(span 下标, tag 名)` 存，不能只按 tag 名存。**
   一条 trace 里 `gen_ai.tool.input` 有上百个，按名字建 Map 会互相覆盖，
   最后所有工具入参都变成同一个值，**而且不报错**。
   自查：解完看 `tool.input` 的唯一值个数是否接近总数。

3. **`record-key` 会偶发 429，必须退避重试，跑完必须验残留。**
   漏掉的 tag 会保持密文原样留在 JSON 里，脚本却可能显示「失败 0」。
   收尾一定要看 `verify.py` 的「残留加密」是否为 0。

## 需要哪两个凭据

| 凭据 | 用途 | 拿法 |
|---|---|---|
| `jwt.txt`（kso_jwt_token） | `/license`、ES `_msearch` | `auth set-cookie <jwt>` |
| `decrypt_session.json` | `record-key` 换记录密钥（接口要 `X-Uto-Decrypt-Token`） | `auth mfa-send` + `auth mfa-verify <码>` |

`/license` 返回 172 字符的 token，喂给 `utosec_init_license_blinded`，不初始化就 probe 不出描述符。

## 相关接口

| 方法 | 路径 | 作用 |
|---|---|---|
| GET | `/kso-unified-tracing-server/api/v1/license` | license token |
| GET | `/kso-unified-tracing-server/api/v1/mfa/status` | `{"mfa_required": true}` |
| POST | `/kso-unified-tracing-server/api/v1/mfa/send-notice` | 发验证码 |
| POST | `/kso-unified-tracing-server/api/v1/mfa/verify` | 换 decrypt session（约 4 天） |
| POST | `/kso-unified-tracing-server/api/v1/keys/record-key` | 客户端公钥换记录密钥 |
| POST | `/api/datasources/proxy/uid/<uid>/_msearch` | ES 检索（唯一入口，`_search` 是 403） |

响应即使没请求压缩也会被 gzip，必须按 `Content-Encoding` 手动解。

## wasm 从哪来

插件前端 bundle（`/public/plugins/kso-unified-tracing/module.js`，约 2 MB）里内联了一个
802,026 字节的 wasm（Rust + wasm-bindgen）。本目录的 `utosec.wasm` + `wasm_imports.js`
就是从中抽出来的：

```powershell
python scripts/extract_wasm.py --check        # 只校验现有 wasm 能否实例化
python scripts/extract_wasm.py                # 插件升级后重新抽
```

`utosec.js` 把 wasm-bindgen 胶水函数（`Ac/Ad/AQ/Au/Ar/Aa/Al/Aw`）与 import 表放进同一作用域，
用 `eval("(" + src + ")")` 求值——直接 `eval(src)` 会把 `{...}` 当语句块而报
`SyntaxError: Unexpected token ':'`。

## `--hydrate` 在做什么

ES 里的 chat span **不存完整对话**，只存引用：

```
gen_ai.input.message_seq      = ["system:0","sha1:a1f7…","asst:tc:call_…","tool:call_…"]
gen_ai.storage.message_codec  = "seq_v1"
```

正文分散在 `input.message_defs`、`gen_ai.tool.result_message_def`、助手输出、
以及 `/prompt-snip`（按 40 位 hash 换系统提示词）里。`hydrate.py` 复刻插件的
`pN`（注册表展开）→ `pF`（取系统提示词）→ `pC`（注入 system 消息）：

| | 解密后 | 回填后 |
|---|---|---|
| `gen_ai.input.messages` 条数 | 只有少数 span 有 | 每个 chat span 都有完整上下文 |
| 单条最大 | 几十字 | 十几万到几十万字（含全部工具返回） |
| 体积 | 2 MB/条 | 17 MB/条 |

回填是**重建**不是原始记录，会照样打 `registry_incomplete` / `registry_id_conflict` /
`registry_mixed_codec` 三个可靠性标记——看到标记说明回填可能不完整。

## 排错

| 现象 | 原因 / 处理 |
|---|---|
| `mfa_required` / `No Permission To Use API` | decrypt session 缺失或过期 → `auth mfa-verify` |
| `ecdh private key not found` | 有人并发跑了解密，改串行 |
| `key_not_cached` | 漏了 ingest，检查 record-key 响应是否喂给引擎 |
| 解出的内容全一样 | 踩了铁律 2，按 span 下标重建结果 |
| 残留 > 0 但「失败 0」 | 踩了铁律 3，`decrypt --in <dir> --fix` |
| `wasm` 报错 / 解密行为变了 | 插件改版 → `extract_wasm.py` 重新抽；临时用 `--cdp-url` |
| 一条 trace 里有 1 个孤儿父引用 | 正常：入口 HTTP span 的父在另一条 trace 里 |
