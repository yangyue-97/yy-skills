---
name: kos-exam-metrics
description: >-
  统计 KOS 自动化评测各环境/轮次的分数与指标，并生成可校验的汇总报告：
  逐题得分、子项通过率、满分与未判出、token 用量，多环境横向对比、按题目类型分桶对比；
  以及 trace 行为指标（调用量/循环/模型/token/错误率）。
  两步走：取数（kos_env_stats）→ 出报告（kos_env_report）→ 逐格校验（verify_report）。
  当用户说「统计一下这几轮得分」「出个多环境对比表」「把 xx 轮的 token/通过率汇总」
  「报告里的数字核对一下」「按题型看哪类题差距最大」「这轮工具调用/循环/模型分布怎样」，
  或给出多个 bundle 目录、trace 目录时触发。
  Use when the user wants score/metric statistics across exam rounds or a verified summary report.
---

# KOS 评测统计与汇总报告

**边界**：本 skill 只做「总量 / 对比 / 趋势」——环境层面多少分、通过率、token、按题型差距。
单个子项为什么丢分，用 `kos-exam-rootcause`。两者共用同一批 bundle，不要互相重复劳动。

## 铁律

> **取数与出报告分离**：`kos_env_stats.py` 只解析原始文件、产出统计 JSON；
> `kos_env_report.py` 只读 JSON 出 md，不再碰原始文件。报告里的每个数字都要能被 `verify_report.py` 逐格复核。

## 三步走

```powershell
$S = "$env:USERPROFILE\.dsh\skills\kos-exam-metrics\scripts"
$R = "$env:USERPROFILE\.dsh\skills\kos-exam-metrics\references"
```

### 1. 取数

```powershell
python -X utf8 $S\kos_env_stats.py `
  --env "纯 jsapi=kos-result/res-jsapi-20260922" `
  --env "分层 cowork=kos_auto_exam_cowork_L2L1all_20261010/kos_exam_cowork" `
  --env "线上 cowork=kos-result/res-cowork-20260921" `
  --out analysis\data\env_stats.json
```

只看目录名时省略 `名称=`。常用口径参数：

| 参数 | 作用 |
| --- | --- |
| `--runtime 名称=目录` | 运行指标（trace/token）从别的目录取（如「另存后」轮没有 trace，借原始轮） |
| `--zero 名称=Q08,Q40` | 这些题得分与子项通过按失败计，但**满分/分母保留** |
| `--full 名称=Q53:4,Q64:20` | 显式指定题目满分（覆盖报告与题库） |
| `--include-missing` | 题库有、本轮无报告的题也纳入卷面（得分 0、未判出），保证分母是整卷 |
| `--drop-tokens 名称=Q15,Q28` | 剔除输入 token 异常题（会话中途上下文重算导致重复累加） |
| `--auto-drop-tokens` | 按「> 5×中位数」启发式剔除；报告口径建议显式指定 |
| `--note 名称=说明` | 写进报告环境表的说明列 |

运行时每个环境会在 stderr 打一行小结：得分/通过率/满分零分/未判出/token 异常/与官方对账是否一致。**这行必须看**。

### 2. 出报告

```powershell
python -X utf8 $S\kos_env_report.py analysis\data\env_stats.json `
  --buckets $R\buckets_exclusive.json `
  --out analysis\out\多环境_自动汇总.md
```

报告结构：环境表 → 自动生成的口径说明 → 总览 → 逐题胜负（按净差排序）→ 逐题详情 → 按题目类型对比 → 结论。
`--order a,b,c` 指定列序；不给 `--buckets` 则跳过按题型一节。

### 3. 校验（必做）

```powershell
python -X utf8 $S\verify_env_report.py <报告.md> --stats <env_stats.json> [--buckets $R\buckets_exclusive.json]
```

通用校验器：环境数不限，报告里**每个数字回查统计 JSON**——JSON 自洽、环境表、口径节说明
（--zero/token 异常/运行指标缺失：有数据必须有说明、没数据不许凭空出现）、总览六行、
逐题详情每格（含胜者/领先/†）、两两胜负、结论排序、分桶表，任一不符即 ✗ 退出码 1。

多环境合并报告时 `--stats` 给多个 json（与生成报告时一致）。验收记录：2026-11-03 对
10-29 两轮真实报告 115/115 全绿；人工篡改 3 处数字被抓 3 处、零误报。

> 旧的 `verify_report_table_4env.py` 只认识 2026-09 的四环境报告（写死 4 bundle/100 题），
> 仅作历史回归样例保留；`verify_report.py`（入口）默认已改跑通用校验器。


## 另一条线：trace 行为指标

评分之外，从 span 导出算「模型怎么干活」：调用量、循环、模型分布、token/成本、错误率。

```powershell
python -X utf8 $S\trace_metrics.py `
  --dir "L2L1=traces_L2L1" --dir "L2L1all=traces_L2L1all" `
  --out analysis\out\trace_metrics.json --md analysis\out\trace_metrics.md
```

- 输入：`fetch-trace-cli` 导出的 span-list `*.txt`（一条 trace 一个文件），支持 `名称=目录` 多组对比；
- 输出：`metrics.json`（逐 trace + 汇总）+ markdown 摘要（对比表 / 工具分布 / 模型分布）；
- 可选 `--price-in` / `--price-out`（元/百万 token）算成本，默认不算。

三条必须知道的口径：

1. **调用量按 `gen_ai.tool.call.id` 去重**，同时给出 `tool_spans` 与 `dedup_skipped`——不去重会虚高 2~3 倍；
   `kos_env_stats` 的 span 现算口径同此（`tool_calls` 已去重，`dedup` 记被跳过的重复 span 数）；
2. **循环 = 相同（工具名, 入参）出现 ≥2 次**；入参为空的不计（无法判断是否同一调用）；
3. **`tool_errors` 是启发式**（输出含 error/失败/isSuccess:false 等），只看相对量；要精确错误率用 `status_codes` 交叉验证。

字段定义、误判场景、与旧 `_trace_tools` 脚本的对应关系见 [references/trace-metrics.md](references/trace-metrics.md)。


## 口径规则（踩过坑，别改）

1. **`得分: 0.0/0.0` 不是 0 分**：是判分器没套出子项。先按题面「满分：x 分」补，再按题库 `ExamRequirements.txt` 补，仍补不到才认 0（stderr 会报「满分未知、未计入卷面」并给 `--full` 写法）。
2. **未判出单独列**：`zero_count` 是旧口径（未判出也算 0），`zero_count_judged` 是对齐用；报告里必须能区分。
3. **分母不同不能比总分**：先看「满分合计」，764 / 768 都出现过。
4. **token 异常题先剔除或显式说明**：会话中途上下文重算会让增量法重复累加。
5. **口径取舍写进 `--note`**：报告会自动把说明写进第 0 节，别让读者猜。

## 加一个新环境

1. bundle 里必须有 `report/<试卷号>/<试卷号>_Qxx.txt`（含 `得分: x/y 通过: a/b`）——这是唯一必需输入；
2. 运行指标自动取：`output/<试卷号>_trace_map.tsv` → `output/trace_logs/<trace_id>.txt` → `<bundle>/trace_logs/`（按 span 现算）→ 都没有则留空并记「运行指标缺失」，不阻塞；
3. 有口径取舍就加 `--zero` / `--full` / `--drop-tokens`，并在 `--note` 写清楚。

## 产物

| 文件 | 内容 |
| --- | --- |
| `env_stats.json` | 逐题评分 + 汇总 + 运行指标（取数结果，后续报告只读它） |
| `多环境_自动汇总.md` | 环境表 / 总览 / 逐题胜负 / 详情 / 按题型对比 / 结论 |
| `verify_report.py` 输出 | `[verify] ✗ N 项；PASS/FAIL`，退出码 0/1（默认跑通用校验器） |
| `trace_metrics.json` / `trace_metrics.md` | 行为指标：逐 trace + 汇总 + 跨环境对比表 |

脚本：`kos_env_stats.py`（取数）/ `kos_env_report.py`（出报告）/ `verify_env_report.py`（通用逐格校验）/
`verify_report.py`（校验入口，默认转发通用校验器）/ `verify_report_table_4env.py`（legacy，仅 2026-09 四环境）/
`trace_metrics.py`（行为指标）；
参考：`references/buckets_exclusive.json`（题型分桶）、`references/trace-metrics.md`（指标口径）。

## 常见坑

| 坑 | 后果 | 处理 |
| --- | --- | --- |
| 把 `0.0/0.0` 当满分 0 | 总分虚高 | 用 `--full` 或让脚本按题面/题库补 |
| 直接比 764 和 768 的总分 | 结论失真 | 先看满分合计 |
| token 异常题不声明 | 成本结论被单题带偏 | `--drop-tokens` 并在 `--note` 写明 |
| 手改报告后不校验 | 数字与数据脱节 | 每次改动重跑 `verify_report.py` |
| 用本 skill 追单题原因 | 越界、重复劳动 | 单子项归因走 `kos-exam-rootcause` |
| 工具调用不去重就报数 | 虚高 2~3 倍 | `trace_metrics.py` 已按 call id 去重，看 `dedup_skipped` |
| 把 `tool_errors` 当精确错误率 | 输出含 "Error" 字样误判 | 只看相对量，或看 `status_codes` |

## 相关 skill

- `kos-exam-rootcause`：单轮逐子项根因（消费同一批 bundle，方向相反：一个求总量，一个求原因）
- `fetch-trace-cli`：trace 原始数据获取（本 skill 的运行指标来源）

