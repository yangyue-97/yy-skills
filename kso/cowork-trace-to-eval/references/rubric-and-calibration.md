# Phase 3–4：评分标准编写与三态双向校准

## 1. OpenXML `PathValue` 评分标准（`scorer_files/Scoring.xml`）

### 1.1 路径必须以 `data-json` 为准（严禁编造）
`data-json` 导航图路径从共享配置 `%USERPROFILE%\.config\cowork-skills\env.local.json`（`kos_repo_root` 自动派生或 `tools.data_json_dir`）解析，也可用 `--data-json` 覆盖；缺失时 `check-path` / `verify-bundle` 默认报错（fail-loud），仅显式 `--allow-missing-data-json` 才降级跳过。
- `wps/DocumentFormat.OpenXml.Wordprocessing.<Class>.json` 中有效键为 **`data`**（属性表）与 **`supportedFunction`**（方法表，如 `FindParagraph`、`FindText`、`AllCells`）。
- 常用已验证路径模式：
  - 表格维度：`Tables.Count`、`Tables.Item(2).Rows.Count`、`Tables.Item(2).Rows.Item(703).Cells.Item(9).Text`
  - 域检查：`Tables.Item(2).Rows.Item(703).Cells.Item(9).Fields.Count`、`...Fields.Item(1).Code`
  - 段落与文字：`FindParagraph("关键词").ParagraphProperties.Justification`、`FindParagraph("关键词").FindText("(?s).+").RunProperties.RunFonts.EastAsia`、`...FontSize.Point`、`...Bold`
  - 页眉页脚：`Sections.Item(1).Footers.Item(1).Paragraphs.Item(1)...`、`...Fields.Item(1).Code`

### 1.2 `word_score` 支持的 `Operator` 精确表（来自 `operators.py`）
**严禁臆造运算符名**（如 `!contain`、`regex` 均无效！）：

| 运算符 | 语义 | 示例 |
|---|---|---|
| `=` / `==` / `""` | 相等（支持数值容差 1e-6、布尔 `true`/`false`） | `Tables.Count = 2` |
| `!=` | 不相等（可判非空 `Value=""`） | `...Text != ""` |
| `includes` | 字符串包含 / 集合包含元素 | `...Text includes 1,850.00` |
| `notIncludes` | 字符串不包含 / 集合不含元素 | `...Text notIncludes 语法错误` |
| `match` | Python `re.search` 正则匹配 | `...Code match (?i)^\s*=\s*sum\s*\(\s*above\s*\)` |
| `in` / `notIn` | 实测值是期望串的子串 / 非子串 | — |
| `<` / `<=` / `>` / `>=` | 数值或字符串比较 | `...Fields.Count >= 1` |
| `equals-0..5` / `round-0..3` | 数值精度容差比较 | `equals-1`（±0.1） |

### 1.3 规则防放水设计要点
- **百分制**：所有 `<MarkRuleGroup FullScore="...">` 之和必须严格等于 **`100`**。
- **既查正向目标，也查防退化**：
  - 正向目标：报错消除且非空、有效公式域/格式到位、计算结果精确；
  - 退化防护：原有表格数/行数/首尾数据未损毁；
  - **经典放水陷阱（真实踩过）**：仅检查“域代码匹配 `sum(...)`”会让未作答的原始坏域直接拿满分！必须在同一 `LogicOper="and"` 组内叠加“单元格 `notIncludes 语法错误`”，并且仅放行内核实际可求值的解法（如行号 >600 时只认 `SUM(ABOVE)`）。
- **复杂场景降级**：仅当 `PathValue` 确实无法表达（如大段文本润色/图片结构基线对照）时，才采用 `LocalEngine="case-checks"` / `rewrite-v2` + `Scoring.json`，并在 `README.md` 说明原因。

### 1.4 路径与语法静态门禁
```powershell
python -X utf8 $EK check-path "<out_dir>/scorer_files/Scoring.xml" --expected-file "<样张名>.docx"
```

## 2. 三态双向校准硬门禁（Phase 4）

运行 `evalkit.py calibrate`（只读加载 `cowork_scorer/score_engine/word_score`，自动将各对照文档按 `<ScorePointGroup FileName>` 暂存到临时目录后再调用 `score_docx(..., backend="python")`）：

```powershell
python -X utf8 $EK calibrate `
  --xml "<out_dir>/scorer_files/Scoring.xml" `
  --baseline "<out_dir>/runner_files/<样张名>.docx" `
  --negative "<out_dir>/calibration/negative.docx" `
  --extra-negative "static:<out_dir>/calibration/negative_static.docx" `
  --golden "<out_dir>/calibration/golden.docx" `
  --out "<out_dir>/calibration/calibration_report.json"
```

**必须同时满足以下 3 条红线（否则退出码 1，禁止交付；阈值可通过 `--max-baseline-score` / `--max-negative-score` 按题调整）**：
1. **`golden` 满分且零错误**：`golden.total_score == 100` 且所有评分点 `passed=True`、`error_msg is None`；
2. **`negative`（含所有 `--extra-negative name:path`）必须显著扣分**：`total_score < 100` 且 `<= --max-negative-score`（默认 `85`）；
3. **`baseline` 必须低分**：`baseline.total_score < golden.total_score` 且 `<= --max-baseline-score`（默认 `50`，防止“未作答也能拿高分”）。
4. **防过期防篡改**：`calibration_report.json` 会记录 `xml_sha256` 与各文档 `sha256`，修改 `Scoring.xml` 或主样张后必须重跑 `calibrate`，否则 `verify-bundle` 会直接拦截。

## 3. 交付前整包审计

```powershell
python -X utf8 $EK verify-bundle "<out_dir>"
```

检查全部 7 项：`runner_files/` 无任何 `Scoring*` 泄漏、主样张与 `case_meta.json` / `Scoring.xml` `FileName` 一致、`ExamRequirements.txt` 切分合法且无凭据、`Scoring.xml` 通过 `check-path`、`calibration_report.json` 通过三态红线、`README.md` 存在且完整、且 `README.md` 已逐项覆盖 `Scoring.xml` 中的全部 `ScoreId` 评分说明。

## 4. 评分标准说明与交付规范（必写明“评价了什么点、怎么评”）

输出复现样张与评分标准时，**复现包内的 `README.md` 与面向用户的最终回复都必须包含清晰的评分细则说明**，让审阅人无需翻读原始 XML 就能一眼看懂每个点怎么判分：

1. **逐项评分细则表（必填）**：按 `Scoring.xml` 的每个 `<MarkRuleGroup>` 列出：

   | 评分点 ID | 分值 | 评价什么点（业务含义） | 具体怎么评（判分路径 / 运算符 / 条件逻辑） | 设计意图（防放水 / 防退化） |
   |---|:---:|---|---|---|
   | `P1` | 25 | 示例：目标格报错消除且非空 | `Tables.Item(2)...Text` 同时满足 `notIncludes 语法错误`、`notIncludes 异常` 且 `!= ""`（`and`） | 防止保留原坏域或把单元格清空混分 |
   | `P2` | 30 | 示例：保留有效公式域 | `...Fields.Count >= 1` 且 `...Fields.Item(1).Code match (?i)sum\s*\(\s*above\s*\)`（`and`） | 防止删掉公式域改写静态数字作弊 |

2. **三态对照得分表（必填）**：将 `baseline / negative（含作弊反例）/ golden` 在各评分点上的实测得分并排展示，证明每个评分点都能真实区分“未修复 / 错误修复 / 作弊修复 / 正确修复”。
3. **回复口径**：向用户交付复现包时，直接在回复中给出**复现样张结构要点 + 复现 Query + 评分标准逐项说明（评价了什么点、怎么评） + 三态校准得分**，不要只给 `Scoring.xml` 文件链接。
