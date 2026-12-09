# Phase 4：After 复跑、双轨门禁与交付卡

## 1. After 复跑与关联防退化

```powershell
python -X utf8 $FK run-case --bundle "<bundle_dir>" --tag after --verify-layer 2 --out "<work_dir>/after"
```

若改动涉及公共模块（如表格/域/段落格式），按影响面额外用同样方法跑 2~5 道关联防退化老题，汇总为 `regression_snapshots.json`：

```json
[
  {"case_id": "Q109", "before_score": 100.0, "after_score": 100.0, "after_fatal_signals": []},
  {"case_id": "Q158", "before_score": 90.0,  "after_score": 90.0,  "after_fatal_signals": []}
]
```

## 2. 双轨双维对比门禁（`fixkit.py diff`）

```powershell
python -X utf8 $FK diff `
  --before "<work_dir>/before/snapshot.json" `
  --after  "<work_dir>/after/snapshot.json" `
  --regression "<work_dir>/regression_snapshots.json" `
  --out    "<work_dir>/fix_report.md"
```

### 三重硬门禁口径（全部参数化、写入 `diff.json`）

1. **门禁 1：双轨结果分 + 终态文档无错**
   - **功能修复轨**（`before.total_score < 100` 或 `before.final_doc_errors` 非空）：要求 `after.total_score == 100`（原分 <100 时需严格提分）且 `after.final_doc_errors == []`；
   - **性能/稳定性修复轨**（`before.total_score == 100` 且终态无报错；对纯高耗时/高步数优化可显式传 `--track performance`）：要求 `after.total_score == 100`（不降分），且**必须提供有效 `after` trace**（禁止 `--allow-no-trace` 豁免）证明过程维度显著改善；
   - **终态文档无报错**：要求 `after.final_doc_errors == []`（直接扫描最终落盘 `.docx` 的 `word/document.xml`，绝不用全 trace 的 `DOC_ERROR_TEXT` 误杀“修复原文档已有报错”类任务）。

2. **门禁 2：过程健康度（贯彻“通过 ≠ 一切正常”）**
   - `after.trace_status != "ok"` 时门禁 2 标为 `DEGRADED` 并返回 exit `1`；仅显式 `--allow-no-trace` 时放行，且在 `fix_report.md` 首行醒目标注「过程健康度未核验」；
   - `after` 禁止出现真实过程故障信号：`HAS_RPC_32071_DEADLOCK`、`HAS_RPC_32073_TIMEOUT`、`SAME_ERROR_STREAK>=3`、`CANCELED_AFTER_COMMIT`；
   - 防绕路/报错暴涨参数（可按题覆写）：
     - `--max-error-increase 0`（默认不允许报错次数上升）；
     - `--max-tool-ratio 1.5`（工具调用次数不得超过 Before 的 1.5 倍，Before 为 0 时豁免）；
     - `--max-wall-ratio 1.5`（有效耗时不得超过 Before 的 1.5 倍）。

3. **门禁 3：关联防退化**
   - 若提供 `--regression`，所有关联老题必须 `after_score >= before_score` 且无新增严重故障信号。

## 3. 结项总检（`verify-fix`）

```powershell
python -X utf8 $FK verify-fix "<work_dir>"
```

校验 `before/snapshot.json`（确已复现）、`after/snapshot.json`（无运行后哈希还原）、`diff.json`（`passed == true`）、`fix_report.md`（存在且零凭据泄漏）。全部通过后，向用户展示 `fix_report.md` 摘要并等待确认是否本地提交/推送。
