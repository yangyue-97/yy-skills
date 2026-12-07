---
name: kos-exam-rootcause
description: >-
  对 KOS 自动化考试（WPS Cowork / L2L1 分层）的某一轮结果做**逐子项根因分析**：从机评报告抽失败子项，
  对照同族/跨通道轮次，拉 trace 看模型实际调了什么接口，下载答卷用官方规则离线复算得到「实测 vs 期望」，
  再按固定类别/落点归因，产出归因报告 md + 明细 xlsx（+ 可选跨环境得分矩阵）。
  当用户说「分析一下 1016 / 这轮为什么掉分 / 这题为什么 0 分 / 对比两轮得分 / 出个失败子项分析 /
  哪些子项是所有环境都过不了的」，或给出某个 kos_auto_exam_* 轮次目录、paper_id、题号时触发。
  Use when the user asks for root-cause analysis of an exam round / question, round-to-round score
  regression, per-sub-item failure attribution, or a cross-environment score matrix.
---

# KOS 考试结果根因分析

> **已验证**：本流程在 L2L1_20261013 / 20261016 上复现出人工分析的全部关键数字
> （1016：407 个子项、72 个失败、丢 180.5 分；离线 72/72 求值、70/72 与机评一致），
> 并在 L2L1_20261012 上从零跑通（67 个失败、丢 144 分，见 `analysis/out/skill_validation_1012/`）。

目标：**每一个失败子项都要落成一句话结论**——模型哪一步做错了、错在哪一层、证据是什么、能不能修。

四条铁律：

> **一、先拿规则级事实（实测值 vs 期望值），再看 trace 的动作，最后才下类别判断。**
> 没有规则级事实的子项，必须在证据列注明「仅 trace 证据」。

> **二、规则级事实必须带「标答基线」。**
> 每条规则都要同时跑一遍 `exam_questions/<QID>/reference/` 里的标答。
> 标答都读不到的值，不是你测出来的「模型没做」，而是**读取路径的问题**；
> 拿它下结论，就会写出「拼音把文字吃掉了」这种看似有理、实际错判的结论。

> **三、报告是给人看的，不是给考据看的。**
> 分析可以挖到底层源码，但报告按下面的「语言纪律」写——机器只认 FAIL 不认辛苦。

> **四、通过了 ≠ 一切正常：得分题也要抽 trace 看思考过程与执行链路。**
> 自我纠错（改对了又改错）、绕路、重复插入后回补、无关工具报错，都算过程问题，单列「过程问题」；
> 只从失败子项出发会漏掉 Q11 型错误——接口插对了、模型自己又改错了，显示/更新都正常，功能性自检是盲的。

---

## 语言纪律（写报告前必读）

读者三层：**领导**只读《领导版》一页（6_render 自动生成）；**工程师**读明细版；
**溯源**（file:line、XML 片段、长考据）只进 xlsx「溯源」列，md 正文不出现。

### 字段契约（verdicts.items 每条，超限会被 verify_claims / 8_verify 判 FAIL）

| 字段 | 上限 | 写什么 | 不写什么 |
| --- | --- | --- | --- |
| `plain` | 60 字 | 给不看代码的人：它把什么做成了什么样 | 英文标识符、hex 色值、行号 |
| `cause` | 80 字（硬限 200） | 四句式前两拍：要什么 → 它做成了什么 | 调用链、file:line |
| `evidence` | 120 字（硬限 200） | `实测 X / 期望 Y`＋答卷文件名 | 三段以上堆叠、整段 XML |
| `fix` | 60 字 | 一句话修法：改哪个接口/常量/顺序 | 「注意」「应该」这类虚词 |
| `code` | 不限 | 溯源：file:line、XML 片段、代码链 | ——只进 xlsx，md 正文不出现 |

`cat` / `layer` 用固定词表（9 类 × 6 落点，见 taxonomy.md），**两列分开**，禁自造标签
（「模型机制或落点错」「客户端接口缺失」都是非法标签——1019 改判表的直接教训）。

### 四句式：每条结论读成四拍

**要什么 → 它做成了什么 → 差在哪 → 怎么修**（`plain` 承担第三拍，`fix` 承担第四拍）。

- ❌ bad（1019 真实单元格，273 字，全是考据没有结论）：
  「插行正路是 Rows.Add(BeforeRow)：api_bundle/…/KyWpsRows.cpp:515-532 -> getCoreObj()->Mso_Add；
  行数取值 KyWpsRows.h:28 get_Count。模型未调 Rows.Add，改用 wps_doc_js 把第 2 行
  template.clone() 五次并在各数据行末 b.field(' NEXT ')……」
- ✅ good（同一件事按契约拆开）：
  - `cause`：题面要在表头下插 1 行，它把模板行复制了 5 次凑成 7 行
  - `evidence`：Rows.Count 实测=7 期望=2（工资条_答卷.docx）
  - `plain`：给表头加一行本来没错，可为了凑每页六个人把表复制成七行，考官一数行数不对
  - `fix`：改用 Rows.Add(BeforeRow) 插单行，别在合并前复制行
  - `code`：KyWpsRows.cpp:515-532（正路接口）；答卷 w:tr=7

### md 正文禁则（违反 = 8_verify FAIL）

- 明细单元格 ≤ 200 字；
- 单元格禁出现 `xxx.cpp:123` / `xxx.h:45` 这类源码行号（进 xlsx「溯源」列）；
- 「人话结论」「修法」两列禁 2 个以上 hex（色值写人话：「标准红/绿/蓝」）；「实测 vs 期望」列的色值是本职数据，不受此限；
- 禁两层以上属性路径（`Sections.Item(1).Footers.Item(1).Drawings…` → 写「页脚文本框」）。

### 汇报口径

- 先给结论（降了多少、主要是什么类型、几条是规则问题），再给证据，最后给建议；
- 数字口径统一：`得分/满分`、`失败子项数/丢分`、`类别 × 子项数 × 丢分`；分母不同不比总分；
- 规则侧缺陷单独一节，明确「修模型修不回来」；该节每条必须有 L1 服务端复核，否则标「待复核」；
- **必须给「结论强度分布」**：L1/L2（确证）、L3（较强假设）、L4（推测）、未知 各多少条；
  推测占比 >30% 要在报告里自己写明「本轮分析不合格」；
- 不确定就写「未判出/无法比较」，不要用 0 分填补。

---

## 术语表

| 词 | 一句话 |
| --- | --- |
| 机评 / 判分 | 评测服务端按 scoring XML 给的分；只给分不给原因 |
| 子项 | 机评报告里一条带分值的检查点，key 形如 `Q16#3#0`（题号#子项号#出现序） |
| 未判出 | 该题没有机评结果（`?/?`、缺报告），**不是 0 分**，不入分母 |
| 离线复算 | 本地用官方规则引擎（`analysis/scripts` 的 ooxml_eval）对下载答卷求值 |
| 标答基线 | 同一套规则跑 `exam_questions/<QID>/reference/` 参考答案；标答也读空 = 读取器问题 |
| 生效版规则 | `wps_kos/.../rubric_overrides/<试卷>/<QID>/rubric.xml`，改判后随卷上传的生效标准；离线复算规则源第一优先 |
| 规则组对齐 | 机评子项文本 ↔ rubric 规则组的匹配；`index` 对齐 = 文本不一致靠序号兜底 |
| or_block | rubric.json 里嵌套的 or 逻辑组；扁平缓存（scoring_xml_cache）会丢它 → 假冲突 |
| 同族 / 异通道 | 同族 = 同 L2L1 家族轮次；通道 = 灵犀docx / 线上cowork / 纯jsapi 等另一条实现通道 |
| 落点 | 错在哪一层（L1工具 / L2_wps_doc_js / 高级API / 自写JSAPI / 非接口 / 工具链），与类别是两个维度 |
| 证据级别 | L1 服务端实测 / L2 官方引擎复算 / L3 读代码推断 / L4 读 trace 推断 |
| token 口径 | 本技能 3_traces 摘要 = 原始累加（仅 chat span）；metrics 报告 = 相邻轮次增量差——两边数字不可直接比 |

---

## 0. 环境准备（只做一次）

```powershell
$env:KOS_ROOT = "E:\repository\kos"      # 仓库根：含 analysis/ 与 kos_auto_exam_* 的目录
$S = "$env:USERPROFILE\.dsh\skills\kos-exam-rootcause\scripts"
pip install -r "$S\..\requirements.txt"
```

依赖清单与「缺了会怎样」的降级表、`paths.ROOT` 覆盖说明，见 **[reference/deps.md](reference/deps.md)**
（含规则源三级优先的依赖关系）。

---

## 1. 摸清数据（必做，1 分钟）

```powershell
python -X utf8 $S\1_inventory.py                       # 所有轮次 × 试卷：题数/未判出/得分
python -X utf8 $S\1_inventory.py --round <轮次目录名>    # 只看目标轮
```

看三件事，写进报告的「数据与口径」节：

1. **分母是否 768**：有题未判出时满分合计会变小，**别拿 428.5 和 636.0 直接比**。
2. **未判出成因**：`评分 API 失败` / `看门狗超时` / `结果未写入报告` / `无报告`——这四类都不是模型问题。
3. 目标轮的 `得分/满分`、`通过/子项总数`。

---

## 2. 抽失败子项 + 跨轮对照

```powershell
python -X utf8 $S\2_failures.py --round <轮次目录名> --out analysis/out/<轮次目录名>/failures.json
python -X utf8 $S\2_failures.py --round <轮次目录名> --q Q14,Q21 --out analysis/out/<轮次目录名>/fq.json   # 只分析某几题
```

产出 `failures.json`，每个失败子项带：`got/max`、`label`、`text`、`trace_id`、`urls`（答卷下载地址）、
`cross`（各轮 `got/max`）、`family`（`same`/`layered`/`channel`）、`rubric`+`group`。

- **必须看 `规则组对齐` 那行**：`index` 对齐意味着 rubric 文本与报告文本不一致（缓存写「橙色，着色4」、
  报告写「巧克力黄，着色4」），靠「序号 + full_score」兜底，抽查 1–2 条确认没串行。
- `family.same.ratio > 0` 是最强证据：**同族轮次拿到过 = 不是做不到**。
- `规则来源：rubric_override(生效版) N，rubric.json M，scoring_xml_cache K`——`K>0` 的子项离线结论要标「对齐待确认」；
  命中覆盖版的题号会在输出里列出（改判题必须用生效版规则复算，否则期望值是旧的）。
- 恒等式自检：`Σ(子项 max-got)` 必须等于 `满分 - 得分`，不等脚本会警告。

---

## 3. 拉 trace，看模型到底调了什么

```powershell
python -X utf8 $S\3_traces.py --failures <failures.json> --trace-dir analysis/traces/<轮次全名>
```

- 缺 JWT 时会 skip（不中断）：`trace_fetch.py fetch <tid> --env gray --jwt "<JWT>" --save-jwt`
- 输出 `<trace目录>/traces.json` + `_evidence/Qxx.md`（每题人读摘要：模型、工具分布、关键脚本片段），
  并自动写对账文件 `_index.json`（AGENTS §9 模板：round/paper/env/trace_ids/missing 分原因/batches，
  分批运行合并 batches 不覆盖历史）；trace 缺省目录 = `analysis/traces/<轮次全名>/`，别再散落仓库根
- 三个用法：**找动作**（script 里搜属性名，确认写没写、写的什么值）；
  **找机制**（工具名分布判定是否绕道）；**找模型**（`models` 字段——换模型是分数波动最常见的解释）。

---

## 4. 下载答卷，逐规则离线复算（本 skill 的核心价值）

```powershell
python -X utf8 $S\4_answers.py --failures failures.json --out out\bundle_<轮次后缀>
python -X utf8 $S\5_eval.py   --failures failures.json --bundle out\bundle_<轮次后缀> --out evidence.json
```

`5_eval.py` 打印两行关键统计：`求值成功 N；无规则组 …；与机评一致 x/y`。

- **与机评不一致的条目直接归「评分口径」**，报告 §5 单列，不算模型问题——这是本流程最容易做错的地方；
- 不一致率 >20% 先怀疑自己配错答卷文件（提示会列可疑题号），人工抽查再归因；
- 「无规则组 / 答卷缺失」退回 trace 归因，证据列注明；
- 规则源优先级：`rubric_overrides` 生效版（wps_kos 改判题，随卷上传的那份）> `analysis/data/rubric.json`（含 or_block）> `scoring_xml_cache`（扁平，假冲突）；
- 冲突条目分两档：**全部规则通过但机评 0 分** = 高（找评测侧核对）；`or/and` 组内有规则未过却判过 = 中，
  先怀疑口径或答卷选错。

### 4.5 标答基线（必做，30 秒）

```powershell
python -X utf8 $S\9_reference_diff.py --failures failures.json --q Q10
```

同一套规则**同时跑答卷和标答**，逐条打印「期望 / 答卷实测 / 标答实测」：

| 判定 | 含义 | 下一步 |
| --- | --- | --- |
| `OK` | 两边都满足 | 无 |
| `ANSWER_ONLY` | 只有答卷不满足 | 这才是候选的「模型问题」 |
| `BOTH_EMPTY` | 标答也读空 | **本地读取器偏差**，不许据此下结论；改用线上评分复核 |
| `REF_EMPTY` | 标答读空、答卷有值 | 规则对齐/读取路径可疑，先查规则组有没有配错 |

**为什么强制**：本地 `ooxml_props.py` 只是线上引擎的近似实现，对形状、文本框、域、`w14:*`
经常整体读空——只看「答卷实测为空」就写「模型没写」，是 1019/1020 Q10 子项1 误判的根源。

### 4.6 最小变量实验（结论拿不准时必做）

线上评分接口可直连时（`评分文件_KS3测试\评分验证.py`），把「一句结论」变成「一个实验」：
从答卷出发，把可疑差异**一处一处**改成标答的写法（能直接得到修法），每改一处提交一次评分；
每次只动一个变量——分数变了，那一处就是原因；没变，假设就错了。
经验：真相往往在**一个属性、一个节点**上（Q09 缺 `w14:glow`；Q10 是 8 个 `w:fldChar` run 没带 `rPr`），
肉眼看 XML 很容易漏，「改一处 → 重评一次」一测就现形。

### 4.7 行为档案与思考过程深化（cowork 轮推荐，逐 case 归因的强化步骤）

数据源就是 §3 的 trace span list；与 §4/§4.5 的 XML 实测同读，重建每题「思考→动作→落盘」链
（开子代理并行，每题一份）：

1. **重建链条**：哪一步模型**自认完成但判 0**（过早宣称完成——self-check 盲区）；哪里自我怀疑
   把对的改错（Q11 型）；哪里停摆/放弃/绕路；脚本写入与答卷 XML 落盘的差在哪（写了没落盘→
   落盘丢失；值就写错→参数错误；调接口多次报错→工具能力缺失）。
2. **行为证据改变归因类别时更新** `cat/cause/evidence`，`code` 里注明 reasoning 摘引 + script 片段；
   归因不改的补 `behavior` 字段（≤120 字行为学解释：过早宣称完成/自我纠错失败/接口卡死/任务理解偏/漏项）；
   每题加 `thinking_profile`（≤150 字，回答"这题为什么丢分"）。
3. **证据级别纪律**：行为证据**单独 = L4**（"它当时以为…"）；与 XML 实证合并后才保持 L2。
   `plain` 仍是纯人话，行为细节只进 behavior/thinking_profile/code。
4. **通过 ≠ 一切正常**：得分题也要抽思考看过程问题（改对又改错、重复插入后回补、无关报错），
   单列「过程问题」，不占九类名额。

---

## 5. 归因：给每条写一句话

打开 `reference/taxonomy.md`（类别 × 落点判据 + **易混三对**）和 `reference/checklist.md`
（8 个高频坑 + 已知限制 + 流程坑），逐条填 `verdicts.json`（模板 `reference/verdicts.example.json`）：

```json
{
  "conclusions": ["§0 结论 3–5 条，每条带数字"],
  "patterns":    [{"name": "「标准色」当基本色（9.5 分）", "items": ["Q16#3#0"], "points": 9.5, "note": "…"}],
  "actions":     ["建议，每条标注能收回多少分"],
  "items": {
    "Q16#3#0": {"cat": "参数错误", "layer": "L2_wps_doc_js · doc.format",
                 "cause": "题面要标准绿，它写成基本色 wdColorGreen",
                 "evidence": "Font.Color.Val 实测=8000 期望=00B050（邀请函_答卷.docx）",
                 "plain": "绿色用成了老基本色，题目要的是标准绿。",
                 "fix": "「标准色→RGB」映射进工具层，绿=00B050，禁 wdColor* 枚举。",
                 "code": "wdColorGreen=0x8000；标答 XML <w:color w:val=\"00B050\"/>",
                 "evidence_level": "L2",
                 "falsifier": "若把标答提交评分该子项也 0 分，则本结论推翻、改判评分口径"}
  }
}
```

key 规则：`Q题号#子项号#序号`，序号从 0 起。`6_render.py` 会打印还缺几条，缺的显示「待归因」。

**两个必填字段（防「看着分析了、其实在猜」）**：

| 字段 | 取值 | 说明 |
| --- | --- | --- |
| `evidence_level` | `L1` 服务端实测 / `L2` 官方引擎在真实文件复算 / `L3` 读代码推断 / `L4` 读 trace 推断 | L3/L4 只能算假设，报告里单列「推测」，**不进类别统计** |
| `falsifier` | 一句话："若……则本结论推翻" | 写不出可反证条件的条目 = 没分析，打回重做 |

机检：`python scripts\verify_claims.py verdicts.json [--cites --code-root <Coding 目录>]`
—— 四道闸门：两个字段是否齐、`评分口径` 是否有 L1、`file:line` 引用是否真实可达、
**文风是否违约**（plain 必填 ≤60 字无代码、cause ≤200、模型侧类别必填 fix、类别/落点词表）。
（拿 `reference/verdicts.example.json` 试跑会故意报出 1 条 `Q21#1#0 判「评分口径」但无 L1 服务端复核` ——
这就是该规则要拦的情况，示例没有真去提交标答评分。）

写 `cause` 的纪律：

- 必须包含**实测值 / 期望值**或**具体接口调用**，不许写「未正确设置」；
- 类别拿不准时按 taxonomy 顺序问：**环境/工具故障 → 评分口径 → 未实现 → 参数错误 → 机制不符 → 位置错 → 落盘丢失 → 工具能力缺失**；
- 易混三对先过 taxonomy「一·五」再下笔：同一条 API 只是值选错 = **参数错误**（不是机制不符）；
  写对了没存上 = **落盘丢失**；归「机制不符」必须写出「它用的机制 X vs 规则要的机制 Y」两个名词。

### 5.0 先跑环境诊断（必做）

```powershell
python scripts\diag_env.py "<机评报告目录>\<paper>_Qxx.txt"
```

输出 `session_state` / `command_count` / `created_files` / 工具报错关键词。任一项命中
「提前退出、命令数异常少、created_files 缺产物、python 沙箱报错、wps_read 读空」→
该题先挂「环境/工具故障·待复核」，**不许**写「未实现 / 模型机制错」。

三条纪律：

- **环境反证**：整块没动 + trace 有工具自伤时，必须在健康环境重跑同一题一次，用重跑分数决定是否算模型账；
- **规则侧结论以服务端为准**：本地 `ooxml_props.py` 有已知偏差，凡「按节 / 按对齐」类规则，
  判「规则 bug」前必须把**标答提交评分 API** 复核，本地复算只作参考；
- **区分「没评上」和「0 分」**：报告 `得分: ?/?` + 「评测提交失败」= 没评上（常见原因：答卷 >10 MB 被
  gitee raw 403），不是 0 分；换 KS3 public-read 托管同一文件可拿到真分。

---

## 6. 出报告与明细表（默认双产物）

```powershell
python -X utf8 $S\6_render.py --failures failures.json --evidence evidence.json `
    --verdicts verdicts.json --baseline <上一轮目录名> `
    --out-md 分层<轮次>失败子项根因分析报告.md --out-xlsx 分层<轮次>失败子项明细.xlsx
```

一次出三份：

| 产物 | 给谁看 | 内容 |
| --- | --- | --- |
| `<报告>_领导版.md`（自动生成） | 领导 | 一页：核心结论 / 三大类（A 整项没落实、B 做了但不一致、C 非模型问题）/ 模式与修法 / 结论强度 |
| `<报告>.md` 明细版 | 工程师 | §0 核心结论 / §1 口径 / §2 分布 / §3 明细（9 列）/ §4 模式 / §5 规则侧 / §6 对照 / §7 建议 |
| `<明细>.xlsx` | 溯源 | 16 列：正文不展示的 trace、同族对照、失败原因全文、**修法/溯源/证据级别/反证条件**都在这 |

出完必做一次自检（脚本化，别靠眼睛）：

```powershell
python -X utf8 $S\8_verify.py --failures failures.json --evidence evidence.json `
    --verdicts verdicts.json --baseline <上一轮目录名> --md 报告.md
```

检查约 20 项（部分仅在给了 --baseline / --md / --evidence 时才跑），任一 FAIL 退出码 1：

| 检查 | 拦住什么 |
| --- | --- |
| 恒等式 `Σ(max-got) == 满分-得分` | 子项 max 与题满分不一致、漏算子项 |
| 失败数 == 明细条数 == md 表格行数 | 报告与数据脱节 |
| 集合划分相加 == 总数 | 共同/新增/未判出有重叠或漏 |
| `Q#label#occ` 唯一 | 同题同子项号串行 |
| 归因覆盖 / 原因 ≥12 字 | 漏归因、写「未正确设置」凑数 |
| **类别词表（9 类）/ 落点词表（6 落点）** | 自造标签、类别与落点混写成一列 |
| **plain 必填 ≤60 字且无代码/色值** | 人话版缺失或又写成考据 |
| **cause ≤200 字 / 模型侧类别必填 fix** | 四句式缺拍、没给修法 |
| trace 覆盖、规则级证据覆盖 | 该标「仅机评证据」的没标 |
| 报告无「待归因」残留 | 忘了回填 verdicts |
| **明细单元格 ≤200 字、无 `源码:行号`** | 考据倒进正文 |
| **领导版已生成** | 只有工程明细、没有一页摘要 |

`trace 覆盖` 缺个别题是 WARN（有的题本来就没有 trace_id）；`无多余归因条目` 也是 WARN
（复用上一轮 verdicts 很正常）。

---

## 7.（可选）跨环境得分矩阵

```powershell
python -X utf8 $S\7_matrix.py --out analysis/out/各环境子项得分矩阵.xlsx   # 默认：9 个分层轮 + 3 个通道快照
python -X utf8 $S\7_matrix.py --all --out 全量矩阵.xlsx                    # 含所有历史实验轮
```

5 个 sheet：子项得分矩阵 / 按题汇总 / 环境总览 / 未判出明细 / 说明。
**空白格 ≠ 0 分**：空白 = 该环境该题没有机评结果，去「未判出明细」看成因；比较总分前先看「子项满分合计」。

---

## 坑与限制速查

流程坑、已知限制、高频误判全部在 **[reference/checklist.md](reference/checklist.md)** 与
**[reference/taxonomy.md](reference/taxonomy.md)**；依赖与降级在 **[reference/deps.md](reference/deps.md)**。
规矩：**踩新坑记到 checklist，SKILL.md 只改流程**——指令文件靠加故事变胖，是模型跟随度下降的根源
（本文件 10/20 一天内从 14.9KB 涨到 21.4KB，就是教训）。

---

## 产物清单

| 文件 | 内容 |
| --- | --- |
| `analysis/out/<轮次>/failures.json` | 失败子项 + 跨轮对照 + 规则组 + key |
| `analysis/traces/<轮次>/traces.json` + `_evidence/` + `_index.json` | 每题 trace 摘要（工具调用 / 脚本片段）+ 对账 |
| verdicts（含 `behavior` / `thinking_profile` 字段） | §4.7 行为深化后的归因（思考→动作→落盘链） |
| `out/bundle_<轮次>/exam_questions/` | 下载的答卷 |
| `analysis/out/<轮次>/evidence.json` | 逐规则 `实测 vs 期望` + 与机评一致性 + rule_source |
| `verdicts.json` | 归因（类别、落点、四句式、证据级别、反证条件） |
| `分层<轮次>失败子项根因分析报告.md` | 明细版（9 列，正文只放人话结论） |
| `分层<轮次>失败子项根因分析报告_领导版.md` | 一页摘要（自动生成） |
| `分层<轮次>失败子项明细.xlsx` | 交付明细（16 列，含修法/溯源/证据级别/反证条件） |
| `各环境子项得分矩阵.xlsx` | 可选，跨环境逐子项得分 |

脚本：`1_inventory` / `2_failures` / `3_traces` / `4_answers` / `5_eval` / `6_render` / `7_matrix` / `8_verify` / `9_reference_diff`，
辅助：`diag_env.py`（环境/工具故障诊断）、`verify_claims.py`（结论体检：四道闸门），
公共库 `koslib.py`（含类别/落点词表与语言纪律上限，三处机检共用）；依赖见 `requirements.txt`。

一轮 100 题全量约 1–1.5 小时；只看某几题用 `--q`，3–5 分钟；
只要「哪类问题、能不能修」，跑到 §5 的统计即可（约 20 分钟）。
