# 清单三态核验与子代理并行规范

## 1. 三态对照规则

每案对比 `_cases.json` 中的 `claim` 与 trace 实测，给出 `claim_status`：

| 状态 | 含义 | 必填约束 |
|---|---|---|
| `confirmed` | 实测与原清单判断一致 | `claim_anchor` 必填至少 1 个具体 trace 证据锚点，禁止裸填“一致” |
| `corrected` | 实测推翻或实质改写原清单判断 | `claim_diff` 必填「清单原判 X → 实测 Y」，逐案文档高亮渲染 |
| `supplemented` | 原清单仅写表象，实测补齐关键归因事实 | `claim_diff` 写明补充的关键机制 |
| `no_claim` | 输入为裸 `session_id` 或清单未给判断 | 单独统计，不计入修正/补充率分母 |

## 2. 规模分档与分组原则

| 有效案数 | 执行方式 | 说明 |
|---|---|---|
| `1 ~ 15` | 主代理直接通读 `_digests/case_*.md` 串行核验 | 单上下文零损耗，直接进阶段 4 |
| `16 ~ 40` | 并行 `2 ~ 3` 个子代理，按 `cat` 聚合分组 | 同类故障集中，便于横向比对 |
| `> 40` | 并行 `4 ~ 5` 个子代理，每组 `15 ~ 20` 案 | 组内按 `idx` 升序 |

## 3. 子代理职责红线

1. **只读 `_digests/case_<idx>.md`（及必要时 `case_<idx>.json`）起步**：严禁整读原始 `.txt` 或重写解析脚本；需看某条截断 span 原文时，仅调用 `tracekit.py inspect "analysis/traces/<round>" --tid <tid> --span <span_id>`。
2. **严禁子代理自编 `A1..Dn` 子编号**：子代理只输出候选大类（`primary_cat` / `secondary_cats`）与一句根因机制描述，全局子编号由主代理在阶段 4 统一聚类分配。

## 4. 子代理提示词模板

```text
你是 Cowork 线上 Trace 核验子代理。你的任务是核验 idx 为 [<idx 列表>] 的共 N 个案件，输出到 `analysis/out/<round>/_claims_part<K>.jsonl`。

必读输入：
- `analysis/out/<round>/_cases.json`（对应 idx 的原清单 claim）
- `analysis/out/<round>/_digests/case_<idx>.md`（已清洗的会话摘要卡）
- 判定规则：`references/classification.md`

工作红线：
1. 禁止整读原始 `.txt`，禁止自己写 python 解析 trace；摘要卡截断处需要看原文时，执行：
   `python -X utf8 <tracekit.py> inspect "analysis/traces/<round>" --tid <tid> --span <span_id>`
2. 严禁自编 `A1/B2` 等子编号！只填候选大类 `primary_cat`（A/B/C/D）和 `secondary_cats`。
3. 每案输出一行 JSON 到 `_claims_part<K>.jsonl`，字段必须包含：
   `idx`, `sid`, `primary_cat`, `secondary_cats`, `evidence_level` (L2/L3/L4), `claim_status`, `claim_anchor`, `claim_diff`, `plain_cause`, `falsifier`。
```
