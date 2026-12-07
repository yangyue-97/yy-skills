# 环境评分统计 → 汇总报告（两步走）

针对「每个工作目录（考试产物 bundle）」先统计出一份数据，再由数据生成汇总报告。两步解耦：
取数只做解析与复算，出报告只读 JSON，不再碰原始文件。

| 文件 | 作用 |
|---|---|
| `kos_env_stats.py` | **第一步：取数**。遍历各 bundle，输出统计 JSON（逐题评分 + 汇总 + 运行指标） |
| `kos_env_report.py` | **第二步：出报告**。只读统计 JSON，生成 Markdown 汇总报告 |
| `verify_report_table.py` | 独立校验器：把报告里的每个数字与一手数据逐格比对（100 行详情 + 总览 + 胜负 + 分类表） |
| `../data/buckets_exclusive.json` | 「按题目类型对比」的 12 个互斥考察点分桶（100 题不重不漏） |

## 1. 取数

```bash
python analysis/scripts/kos_env_stats.py \
  --env "纯 jsapi=kos-result/res-jsapi-20260922" \
  --env "分层 cowork=kos_auto_exam_cowork_L2L1all_20261010/kos_exam_cowork" \
  --env "线上 cowork=kos-result/res-cowork-20260921" \
  --env "docx 另存后=kos-result/res-docx-resave-20260923" \
  --runtime "docx 另存后=kos-result/res-docx-20260921" \
  --zero "docx 另存后=Q08,Q40" \
  --drop-tokens "分层 cowork=Q15,Q28" \
  --out analysis/data/env_stats_4env.json
```

- `--env 名称=目录`：`名称` 即报告里的列名（可含空格，用引号包住），可重复；不写 `名称=` 时取目录名。
- `--runtime 名称=目录`：运行指标改从别的目录读（如「另存后」是纯重评轮、没有 trace，借用原始轮）。
- `--zero 名称=Q08,Q40`：口径覆盖 —— 这些题的**得分与子项通过都按失败计**，但**满分/分母仍留在卷面**。
- `--full 名称=Q53:4,Q64:20`：显式指定某些题的满分（覆盖报告与题库）；缺报告的题也可借此纳入卷面。
- `--questions-root <目录>`：题库根（含 `Qxx/ExamRequirements.txt`）；缺省自动尝试 `<bundle>/exam_questions` 与 `<root>/exam_questions`。
- `--include-missing`：把题库里有、本轮没有报告的题也纳入卷面（得分 0、未判出），分母才是整卷。
- `--drop-tokens 名称=Q15,Q28`：剔除输入 token 异常题（会话中途上下文重算导致增量法重复累加）。
  缺省**不做任何剔除**；`--auto-drop-tokens` 可按「> 5×中位数」启发式识别，但报告口径建议显式指定。
- `--note 名称=说明`：写进报告环境表的说明列。`--paper` 改试卷号，`--out` 省略则打到 stdout。

**满分口径（2026-10-20 修）**：`得分: 0.0/0.0` 不再把满分记 0 —— 0/0 是「判分器没套出子项」，不是题目没有分值。
先按题面「满分：x 分」补，再按题库 `ExamRequirements.txt` 补，仍补不到才认 0（stderr 会报
`满分未知、未计入卷面` 并给出 `--full` 写法）。没有 `得分:` 行（如跳过 submit）的题同样走这条路。
`zero_count` 保持旧口径（未判出也算 0 分，便于对齐历史报告），另给 `zero_count_judged`。

运行时每个环境往 stderr 打一行小结（得分/通过率/满分零分/未判出/token 异常/与官方对账是否一致），
JSON 落在 `--out`（本次四环境约 33 KB）。

## 2. 出报告

```bash
python analysis/scripts/kos_env_report.py analysis/data/env_stats_4env.json \
  --buckets analysis/data/buckets_exclusive.json --out analysis/out/四环境_自动汇总.md
```

生成：环境表 → 口径（按数据自动生成）→ 一、总览 → 二、逐题胜负（按净差从小到大排）→
三、逐题详情（含胜者/领先，四者全同才写「平」）→ 四、按题目类型对比（加粗 = 该指标最高）→ 五、结论。
`--order a,b,c` 指定列顺序，缺省按总分降序；不给 `--buckets` 则跳过第四节。

## 3. 校验

```bash
python analysis/scripts/verify_report_table.py analysis/out/四环境_自动汇总.md
```

逐格复核（100 行 × 4 分数 + 胜者 + 领先、合计行、胜者分布、总览 9 项、两两胜负、分类表数值与加粗规则），
全绿才算通过。报告被人工改动后也应重跑此校验。

## 4. 加一个新环境

1. 确认 bundle 目录里有 `report/<试卷号>/<试卷号>_Qxx.txt`（`得分: x/y 通过: a/b` 行）——
   这是**唯一必需**的输入；低于 100 题或题目缺失会在 stderr 报警。
2. 运行指标按优先级自动取：`output/<试卷号>_trace_map.tsv` → `output/trace_logs/<trace_id>.txt`
   （或 `<bundle>/trace_logs/`，按 span 现算）→ 都没有则记「运行指标缺失」并留空，不阻塞报告。
3. 有口径取舍就加 `--zero` / `--drop-tokens`，并在 `--note` 里写清楚，报告会自动把口径写进第 0 节。
