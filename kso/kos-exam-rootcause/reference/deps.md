# 依赖与环境（kos-exam-rootcause）

> 从 SKILL.md §0 搬来（2026-11-03 瘦身），内容不变。装好一次就不用再看。

## 环境准备（只做一次）

```powershell
$env:KOS_ROOT = "E:\repository\kos"      # 仓库根：含 analysis/ 与 kos_auto_exam_* 的目录
$S = "$env:USERPROFILE\.dsh\skills\kos-exam-rootcause\scripts"
pip install -r "$env:USERPROFILE\.dsh\skills\kos-exam-rootcause\requirements.txt"
```

## 依赖与降级

| 依赖 | 用途 | 缺了会怎样 |
| --- | --- | --- |
| Python 3.10+ | 全部脚本 | 语法直接报错（`Path \| None`） |
| `openpyxl` | 明细 xlsx、得分矩阵 | 只有脚本 6/7 跑不了，md 报告不受影响 |
| `lxml` | 解析 docx（ooxml） | 脚本 5 求值失败，退回「仅 trace 证据」 |
| `<repo>/analysis/scripts/` | `ooxml_doc`/`ooxml_eval`/`validate_eval`/`rule_compare`/`answers`/`paths`/`parse_rubric` | **脚本 5 无法工作**，只能做报告层归因；生效版规则（rubric_overrides）解析也靠它 |
| `<repo>/analysis/data/rubric.json` | 第二优先规则源（保留 `or_block` 嵌套） | 退回 `scoring_xml_cache`（扁平 rules，会出现假冲突） |
| `wps_kos/.../rubric_overrides/<试卷>/<QID>/rubric.xml` | **第一优先**规则源（生效版，改判题） | 缺失时改判题退回旧快照 → 期望值错误（见 checklist） |
| `scoring_xml_cache/<paper>/Qxx.json` | 第三优先规则源 | 三个都没有 → 无法离线复算 |
| `fetch-trace-cli` skill + KSO JWT | 拉 trace | 脚本 3 跳过拉取，报告「关键证据」列只能写「仅机评」 |
| 内网可达 gitee 答卷地址 | 下载答卷 | 脚本 4 失败，脚本 5 报「答卷缺失」 |
| pytest（仅开发） | `tests/` 回归网 | 不影响分析流程；改脚本前建议装 |

## paths.ROOT 覆盖

`analysis/scripts/paths.py` 里的 `ROOT` 是硬编码的；仓库搬家后 `5_eval.py::load_evaluator`
会自动把 `paths.ROOT/DATA/...` 覆盖成 `$KOS_ROOT`，并在输出里打印一行 `· paths.ROOT 覆盖：…`。
若还需要改别的常量，就在 `5_eval.py::load_evaluator` 里加。
