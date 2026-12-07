# 环境对照

`--env` 必填。同一 trace_id 在不同环境可能不存在或内容不同。

| `--env` | ES datasource uid | ES index | Grafana eds 参数 | ES 里的样子 |
|---|---|---|---|---|
| `test` | `afo02miovk740a` | `test-jaeger-span-*` | `es-jaeger-test` | 明文（可能带 lz4 `.z`，自动解压） |
| `gray` | `afo04687idvr4f` | `gray-jaeger-span-*` | `cowork-es-jaeger-gray` | 常 E2E 加密（`.s` / `.z.s`）→ 本地 wasm 解密 |
| `prod` | `dfo04amsetlhca` | `prod-jaeger-span-*` | `cowork-es-jaeger-prod` | **正式环境，`gen_ai.*` 必然加密** → 本地 wasm 解密 |

## 怎么选

- **KOS 考试 / 线上问题复现**：`prod`（正式环境）。默认就会解密，不需要浏览器。
- **灵犀 cowork / doc-edit SDK 摩擦诊断**：优先 `test`（明文，最快）。
- **灰度验证**：`gray`。

判据：同一 id 在某个 env 返回 0 条 span 就是**不在这个环境**，换 `--env` 重试，
不要在这个环境继续找。

## 加密 tag 长什么样

```text
gen_ai.input.messages.z.s      ← 压缩 + 加密（生产最常见）
gen_ai.output.messages.s       ← 只加密
gen_ai.tool.input.z.s
```

脚本检测 `key.endsWith(".s") || key.endsWith(".z.s")`；有就说明必须解密，
解完 key 会变成去掉后缀的基名（`gen_ai.input.messages`），value 变明文。

## Grafana 详情页

```text
https://kae-gf.kso.net/a/kso-unified-tracing/trace/detail?traceID=<id>&eds=<eds>
```

`eds` 取上表最后一列前的参数。
