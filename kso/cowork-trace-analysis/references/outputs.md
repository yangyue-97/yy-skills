# 交付物模板与数据契约

## 1. 主报告模板（`根因分析_<YYYYMMDD>.md`）

1. **文档头**：分析日 / 数据口径（含案数、trace 数、残留 0、missing 分类）/ 核验方式 / 证据落盘路径。
2. **根因结论总表**：分 `A / B / C / D` 四张表，列为 `编号 | 根因 | 案号 | 证据级别`。
3. **量化锚点**：如首调猜参率、自纠成功率、同错连发分布、峰值 token 等。
4. **修复优先级**：按收益排序，引用 `A1..Dn` 编号与覆盖案号，不重复讲故事。
5. **证据强度与遗留**：统计 `L1 / L2 / L3 / L4` 各多少项（L3/L4 单列），列出未定性项与下一步查法（及可选的新分支演进对照）。

## 2. 逐案文档模板（`逐案根因_按清单错误顺序.md`）

严格按 `idx = 1..N` 原清单出现顺序排列（相邻同质无 trace 冷启动案可合并标题如 `11~14` 但逐个列出 `idx` 与原话）。**主报告与逐案文档均禁止粘贴 >200 字符的代码块（` ``` `）或行内反引号长引用**（超长报错堆栈、脚本、XML 一律落盘给路径链接，`verify` 会自动拦截）。每案格式：

```markdown
### <idx>. <label>（<sid>，<轮次与耗时口径>）
- **用户原始输入**：<原文，多轮用「 ｜ 后续输入：」分隔>
- **现象**：<trace 实际过程，含关键数字与 ≤200 字报错原文>
- **根因（大白话）**：<谁对什么文档干了什么、为什么卡住> → 分类：<A1（主因）＋C2>
- **核验修正**：<仅当 claim_status 为 corrected 或重要 supplemented 时输出：清单原判 X → 实测 Y>
```

## 3. 筛单明细表（`>15` 案必出，`tracekit.py verify --export-table` 自动生成 `.csv` + `.xlsx`）

固定 16 列：`idx`, `cat`, `sid`, `label`, `轮次`, `有效耗时s`, `尾部空转s`（无上报耗时留空）, `峰值Token`, `主因大类`, `主因编号`, `次因编号`, `三态结果`, `证据级别`, `一句话根因`, `可证伪条件`, `源码与实验溯源`。

## 4. 四份核心 JSON 契约

- `_cases.json`：`{round, env, source_doc, cases: [{idx, cat, sid, tid, label, reported_duration_s, claim, dup_of_idx, missing_category?}]}`
- `_index.json`：`{round, paper, env, fetched_at, unique_trace_files, companion_empty_traces, shared_traces, gates_exempted, trace_ids, missing: [{idx, sid, category, probed_envs, reason}], batches}`
- `_digests/case_<idx>.json`：由 `tracekit.py digest` 生成（含 `no_trace`, `business_traces`, `dropped_empty_traces`, `dropped_bridge_spans`, `dropped_wrapper_chats`, `timing`, `tokens`, `channel_counts`, `signals`, `error_spans`, `doc_error_texts`, `timeline_compact`）。
- `_verdicts.json`：`{round, root_causes: {"A1": {cat, title, evidence_level, cases, priority}}, cases: [{idx, sid, primary_id, secondary_ids, evidence_level, claim_status, claim_anchor, claim_diff, plain_cause, falsifier, code_or_repro}]}`
