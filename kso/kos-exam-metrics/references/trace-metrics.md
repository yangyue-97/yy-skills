# trace 行为指标：口径与字段

`trace_metrics.py` 把 `_trace_tools/` 里散落的一次性脚本收敛成一条命令。本文件说明每个数字怎么算、哪些会用错。

## 输入

- 目录下 `*.txt`，每个文件 = 一条 trace 的 **span 数组**（`fetch-trace-cli` 导出的 Plaintext span-list JSON）；
- 也接受 `{"spans": [...]}` 包装；
- 文件名（去扩展名）作为 trace id / 题号。

解析不了的文件会跳过并在 stderr 报一行，不会中断整批。

## 指标定义

| 指标 | 定义 | 备注 |
| --- | --- | --- |
| `spans` | span 总数 | 含 LLM、工具、agent_turn 等 |
| `turns` | `operationName` 以 `agent_turn` 开头的数量 | 模型轮次 |
| `llm_calls` | `gen_ai.operation.name == chat` 且带 `gen_ai.usage.input_tokens` 的 span | 小模型（title_generation 等）也会计入，按需按模型过滤 |
| `in_tokens` / `out_tokens` | `gen_ai.usage.input_tokens` / `output_tokens` 之和 | |
| `cache_tokens` | `gen_ai.usage.cache_read.input_tokens` | **已包含在 `in_tokens` 里**，不是额外量 |
| `tool_calls` | 去重后的工具调用次数 | 去重键 `gen_ai.tool.call.id`；同一调用在多个 span 重复出现只算一次 |
| `tool_spans` / `dedup_skipped` | 去重前工具 span 数 / 被去掉的重复数 | 正常导出 `dedup_skipped=0`；非 0 说明导出里有重复（此前踩过，会虚高 2~3 倍） |
| `tool_errors` | 输出命中错误特征的调用数 | 启发式，见下 |
| `loop_signatures` | 相同 `(工具名, 入参)` 出现 ≥2 次的签名数 | 入参为空的不计（无法区分是否同一调用） |
| `loop_calls` | 落在循环签名里的调用总数 | |
| `total_s` | `max(start+duration) - min(start)` | 单条 trace 墙钟时长 |
| `cost` | `(in-cache)×单价 + cache×单价×0.1 + out×输出单价` | 仅在给了 `--price-in/--price-out` 时计算；缓存折扣 10% 是假设，改代码即可 |

## 错误判定（启发式）

`tool_errors` 命中以下任一即算错：

```
"error"    isSuccess":false    isSuccess: false    失败    Error    error:
```

**会误判**：工具输出里正常包含这些词（如搜索结果里出现 "Error"）也会计入。所以：

- 看**相对量**（两个环境/两轮的对比）而不是绝对值；
- 要精确错误率时，用 `otel.status_code`（`analyze()` 里的 `status_codes`）做交叉验证；
- 单题定责不要用这个指标，走 `kos-exam-rootcause` 的 trace 证据。

## 输出结构

```json
{
  "L2L1": {
    "summary": { "traces": 99, "tool_calls": 4881, "tool_errors": 673, "loop_signatures": 21, ... },
    "traces": {
      "<trace_id>": { "spans": 309, "turns": 18, "tool_calls": 49, "loops": {...}, "tools": {...}, ... }
    }
  }
}
```

Markdown 摘要（`--md`）给三样：跨环境对比表、工具分布 top10、模型分布。

## 与旧脚本的对应

| 旧脚本（`_trace_tools/`） | 现状 |
| --- | --- |
| `trace_metrics_local.py` / `_metrics.py` / `_metrics2.py` / `final_metrics.py` | 合并为 `trace_metrics.py` |
| `_categorize.py` / `_tool_ops*.py` / `_toolops_diff*.py` | 工具分布与调用序列已覆盖；差异分析仍需人工 |
| `_model_meta.py` / `_version_tags.py` | 模型分布已覆盖 |
| `_prompt_drift_1016.py` / `_token_probe.py` | token 已覆盖；prompt 级字节对比未收敛（需要原始请求体，不在 span 里） |

## 已知限制

| 限制 | 表现 | 处理 |
| --- | --- | --- |
| span 导出可能不含 `gen_ai.tool.call.id` | 去重失效、`dedup_skipped=0` | 用 `fetch-trace-cli` 的原始导出，不要用二次加工文件 |
| 入参截断 | 只取前 2KB 做签名 | 长脚本差异可能被抹平；看 `tool_seq` 与单题证据 |
| 小模型混入 | `llm_calls`/token 含 title_generation | 按 `models` 过滤，或在归因时排除 |
| 缓存语义 | 各版本 `cache_read` 含义可能不同 | 对比时先确认两轮导出格式一致 |
