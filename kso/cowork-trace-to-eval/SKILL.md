---
name: cowork-trace-to-eval
description: 从 WPS 端内灵犀（Cowork / lingxiclaw）线上会话 trace 复现真实问题，产出独立、已脱敏、通过本地评分引擎三态双向校准的单题复现包（脱敏样张 .docx、单轮/多轮复现 Query ExamRequirements.txt、OpenXML Scoring.xml 评分标准与审阅卡），不直接修改任何正式测评集目录。当用户给出 session_id 或 trace，要求复现线上问题、构造测试样张与 query、编写并校准评分标准时使用。
---

# Cowork 线上 Trace 复现造题与评分校准

**只读本索引，按当前所处阶段按需读取 `references/*.md`，不要一次全读。**

| 任务阶段 | 参考文件 |
|---|---|
| Phase 0：Trace 抽取、Tier A/B/C 准入分级与源码/`wps-jsapi-live` 坐实触发边界 | [references/intake-and-extraction.md](references/intake-and-extraction.md) |
| Phase 1–2：结构保真脱敏样张、三态对照文档、`ExamRequirements.txt` 多轮切分规范 | [references/fixture-and-query.md](references/fixture-and-query.md) |
| Phase 3–4：`Scoring.xml` 编写、`data-json` 查图、`word_score` 运算符、三态校准与整包审计 | [references/rubric-and-calibration.md](references/rubric-and-calibration.md) |

## 铁律

1. **绝不直接修改正式测评集仓库**：只向用户指定的独立输出目录（`<output_dir>/`）落盘自包含单题复现包；`runner_files/` 内禁止出现任何 `Scoring*` 文件。
2. **先坐实触发边界再造样张**：涉及内核/工具报错边界（如公式行号上限 600、OOM 阈值、合并单元格行为），必须结合 trace 实证、同版本源码定位或 `wps-jsapi-live` 单变量实测坐实精确边界；无法离线复现的 `Tier C` 案例直接拦截并说明原因。
3. **结构保真、内容彻底脱敏**：样张必须保留触发故障的 OOXML 结构（表数、合并行、复杂域、样式、书签等），同时将真实单位/人名/文件名/金额/凭据全部替换为虚构内容，并通过 `build_fixtures.py` 确定性生成 `baseline / negative / golden`（按需追加作弊反例）。
4. **Query 必须客观可判分且不泄题**：保留原 trace 触发问题的核心路径，不提示具体技术解法；多轮指令严格按 `（1）...（2）...` 编排并过 `evalkit.py check-query` 切分与敏感词校验。
5. **评分路径必查 `data-json`，严禁拍脑袋**：`Scoring.xml` 所有 `Para` 路径与 `FullScore == 100` 必过 `evalkit.py check-path`。
6. **不过三态双向校准不交付**：必过 `evalkit.py calibrate`（调用本地 `word_score` 引擎实测：`golden == 100` 且零引擎错误，`negative` 与 `baseline` 在任务项上必须失分）与 `evalkit.py verify-bundle` 整包审计。
7. **交付必写明评分细则（评价了什么点、怎么评）**：无论在复现包 `README.md` 还是面向用户的交付回复中，都必须逐项写清 `Scoring.xml` 的评分逻辑——每个评分点的 **ID、分值、评价什么点（业务目标/防退化意图）、具体怎么评（判分路径、运算符、期望值与与/或逻辑）**，禁止只丢 `Scoring.xml` 文件路径或只报总分。

## 最短命令链

（将 `$EK` 指向本技能目录下的 `scripts/evalkit.py`；首次使用前可用 `cowork-fix-and-verify` 的 `fixkit.py init-env` 生成共享配置 `%USERPROFILE%\.config\cowork-skills\env.local.json`，或直接传 `--data-json` / `--score-engine`。）

```powershell
python -X utf8 $EK extract       "<trace_dir>" --sid <session_id> --out "<out_dir>/calibration/_spec.json"
python -X utf8 $EK check-query   "<out_dir>/runner_files/ExamRequirements.txt" --expected-turns 1
python -X utf8 $EK check-path    "<out_dir>/scorer_files/Scoring.xml" --expected-file "<样张名>.docx"
python -X utf8 $EK calibrate     --xml "<out_dir>/scorer_files/Scoring.xml" --baseline "<out_dir>/runner_files/<样张名>.docx" --negative "<out_dir>/calibration/negative.docx" --golden "<out_dir>/calibration/golden.docx" --out "<out_dir>/calibration/calibration_report.json"
python -X utf8 $EK verify-bundle "<out_dir>"
```
