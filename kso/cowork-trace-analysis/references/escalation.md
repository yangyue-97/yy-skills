# 证据升级与新分支演进核查

当归因为 `A`（产品/内核缺陷）或 `B`（接口/工具链缺口）且涉及报错边界、参数/行数阈值或未明异常（**`L2 → L1` 强制升级**），或关键 `L3` 假设直接影响修复排期、`B` vs `C` 责任边界存疑时，按成本从低到高选用以下路径：

## 路径 1：单案 `--hydrate` 上下文回填（1 分钟，L3 → L2）

适用：怀疑「工具 schema / skill 未加载或误导」vs「模型看见规则仍违规」。

```powershell
$FETCH = "$env:USERPROFILE\.agents\skills\fetch-trace-cli\scripts\trace_fetch.py"
python -X utf8 $FETCH fetch <trace_id> --env prod --hydrate --out "analysis/traces/<round>"
```

读取 `<round>_hydrated/<trace_id>.txt`，核实当轮真实的 `system` 提示词、`gen_ai.tool.definitions` 与已加载 skill 原文。

## 路径 2：同版本源码定位（3~10 分钟，L2/L3 → L1）

1. **先核对线上版本对应的主干分支**（例：主干 `30310` → `master_kso_v12`），禁止拿 `func_v12_*` 特效分支 schema 充当主干结论。
2. 大型 C++ 仓库优先用 PowerShell `Select-String -Path ... -Pattern ...` 定向搜错误码或常量。
3. 记录精确 `file:line` 与常量/分支条件，写入 `_verdicts.json` 的 `code_or_repro` 字段（不堆进 MD 正文）。

## 路径 3：`wps-jsapi-live` 本机同源最小复现（5~15 分钟，L2/L3 → L1）

1. 通过 `wps-jsapi-live` 在本机真实 WPS 进程构造单变量二分实验（如表格行号 600 vs 601）。
2. 临时文档默认 `Close(0)` 不留垃圾；仅需交付样张时 `SaveAs` 存入 `analysis/out/<round>/samples/`。
3. 记录实验脚本、输入边界与实测输出，更新 `_verdicts.json` 级别为 `L1`。

> **环境受限约定**：若本机无对应版本源码或无法拉起 WPS，导致无法完成 `L2/L3 → L1` 升级，必须在 `_verdicts.json` 的 `code_or_repro` 字段显式写明原因（例如 `未升级L1：本机无 master_kso_v12 源码，边界 600 依据 trace span #35-#38 二分实证`），严禁将推测写成已验证事实。

## 可选收尾：目标开发分支演进核查

对高优 `B` 类接口缺口，顺手核查当前活跃开发分支（如 `func_v12_wps_advanced_jsapi_branch`）是否已修复或重构删除对应动作，在主报告末尾加「新分支演进对照」，避免研发重复排期。
