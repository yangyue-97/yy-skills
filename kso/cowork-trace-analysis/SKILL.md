---
name: cowork-trace-analysis
description: 对 WPS 端内灵犀（Cowork / lingxiclaw）线上会话或批量问题清单做深度 trace 根因分析。按 session_id 反查并拉取解密 trace，跨多条会话 trace 归并清洗双 span，还原用户原话、子通道工具链与双层耗时分布，对清单初判做证实-修正-补充核验，按 A 产品缺陷 / B 接口缺口 / C 模型行为 / D 任务基线全局聚类编号，产出根因总表、保序逐案文档与筛单明细表。当用户给出 session_id、trace_id、Grafana 个案包、联合排查清单，或要求分析线上会话为何报错/耗时慢/逐案归因时使用。
---

# Cowork 线上会话 Trace 根因分析

**只读本索引，按当前所处阶段按需读取 `references/*.md`，不要一次全读。**

| 任务阶段 | 参考文件 |
|---|---|
| 六阶段端到端流程、命令与门禁 | [references/workflow.md](references/workflow.md) |
| `lingxiclaw` span 树、双陷阱清洗、子通道解包与耗时模型 | [references/span-anatomy.md](references/span-anatomy.md) |
| 线上 L1~L4 证据定级、ABCD 归责与首阻断三步判定树 | [references/classification.md](references/classification.md) |
| 清单三态核验、子代理分片提示词与禁编子号红线 | [references/verification.md](references/verification.md) |
| 双/三交付物模板与 `_cases/_index/_digests/_verdicts` 契约 | [references/outputs.md](references/outputs.md) |
| 证据升级（`--hydrate` / 源码定位 / `wps-jsapi-live` / 新分支核查） | [references/escalation.md](references/escalation.md) |
| 闭环写作微范例（2 案对比） | [references/examples.md](references/examples.md) |

## 铁律

1. **取数只走 `fetch-trace-cli`**：落盘 `analysis/traces/<round>/`，必过 `tracekit.py index --check` 五项实质明文门禁；遇 `needs_jwt/needs_mfa` 立即停下请用户认证。
2. **禁止整读裸 `.txt`、禁止手写一次性解析脚本**：统一跑 `tracekit.py digest` 生成会话级摘要卡（已自动合并同会话多 trace、剔除 1-span 空 trace、外层 `chat` 包装器与无 `command` 桥接双 span）；疑难细节用 `tracekit.py inspect` 按 span 下钻。
3. **线上四级证据与可证伪条件必填**：L1（复现/同源源码）与 L2（trace 直接实证）进统计；L3（黑盒推断）与 L4（无 trace 外围异常）单列，严禁混入已确证统计。
4. **内核/工具边界必须主动升级到 L1**：凡归因为 `A`（产品/内核缺陷）或 `B`（接口/工具链缺口）且涉及报错边界、参数/行数阈值或未明异常，**不得止步于 `L2` 表面描述**——必须读取 `references/escalation.md`，优先通过同版本源码定位或 `wps-jsapi-live` 单变量二分实测坐实精确边界（如公式行号 600 vs 601）；若因无本机源码或环境受限无法升级，须在 `code_or_repro` 显式写明受限原因。
5. **三态核验不走过场**：判「证实」必挂具体 span 锚点；实测与清单矛盾直接判「修正」并在逐案文档高亮。
6. **子代理禁编子编号**：`>15` 案并行子代理只产出事实与 `A/B/C/D` 候选大类；`A1..Dn` 子编号由主代理全局一次性聚类回填 `_verdicts.json`。
7. **不过 `verify` 不交付**：结项必跑 `tracekit.py verify` 硬机检（确认 `1..N` 案号连续全覆盖、主报告/`_verdicts.json`/逐案三方双向闭合、单处代码块/引用 ≤200 字、零密钥泄漏，并对裸百分比做口径告警）；报告中一切数字必带口径。

## 最短命令链

```powershell
$TK = "$env:USERPROFILE\.agents\skills\cowork-trace-analysis\scripts\tracekit.py"
python -X utf8 $TK index  "analysis/traces/<round>" --cases "analysis/out/<round>/_cases.json" --check
python -X utf8 $TK digest "analysis/traces/<round>" --cases "analysis/out/<round>/_cases.json" --out "analysis/out/<round>/_digests"
python -X utf8 $TK verify --cases "analysis/out/<round>/_cases.json" --traces "analysis/traces/<round>" --verdicts "analysis/out/<round>/_verdicts.json" --main-md "<主报告.md>" --cases-md "<逐案.md>" --export-table "<明细前缀>"
```
