# Phase 0：Trace 抽取、准入分级与触发边界坐实

## 1. 抽取结构化证据（复用上游 `tracekit.py`）

不要手工整读原始 `.txt` trace。运行：

```powershell
$EK = "$env:USERPROFILE\.agents\skills\cowork-trace-to-eval\scripts\evalkit.py"
python -X utf8 $EK extract "<trace_dir>" --sid <session_id> --out "<out_dir>/calibration/_spec.json"
# 或单条 trace_id：
python -X utf8 $EK extract "<trace_dir>" --tid <trace_id> --out "<out_dir>/calibration/_spec.json"
```

`_spec.json` 自动产出：
- 按时间排序的完整 `original_user_inputs`（保留每轮用户原话，过滤 `role != "user"` 与空伴生 trace）；
- 工具通道分布 `channel_counts`、报错样本 `error_spans_sample`（前 12 条）、`doc_error_texts`（如 `!语法错误，)`、`错误!未定义书签。`）、关键信号（`HAS_RPC_32071_DEADLOCK`、`HAS_RPC_32073_TIMEOUT` 等）；
- 自动识别的**文档结构线索** `structure_clues`（仅扫描真实文档读写工具 span，自动排除 `load_skill` / `jsapi_wiki` / `jsapisearch` 与 help 输出）及初判 `reproducibility_tier`（命中 `Tier C` 时退出码统一为 `1`）。

对关键报错 span 或文档读取输出，用 `cowork-trace-analysis/scripts/tracekit.py inspect <trace_dir> --tid <tid> --span <span_id>` 精确下钻。

## 2. 可复现性准入分级（Tier A / B / C）

| 级别 | 判定标准 | 处理动作 |
|---|---|---|
| **Tier A（直接制作）** | 明确由「特定文档结构 + 明确用户指令」触发的 L1/L2 工具、API、内核或模型缺陷（例：大表公式域行号 >600 报错、目录/书签更新损坏、样式/表格误覆写） | 直接进入边界坐实与 Phase 1 |
| **Tier B（补齐骨架后制作）** | trace 仅暴露部分文档片段，但报错与操作路径清晰，可合理补齐最小文档骨架 | 补齐并在 `README.md` 显式标注假设 |
| **Tier C（拦截不做）** | L4 无业务 trace、纯网关/网络超时、服务端 5xx、强依赖不可本地替代的外部私有云资源 | 停止造题，向用户报告拦截原因 |

## 3. 触发边界坐实（防止“假复现”与“伪解法”）

凡归因为内核限制、工具 OOM/崩溃或特定对象异常的案例，**造样张前必须把精确触发边界坐实到 L1**（不得凭印象拍脑袋）：

1. **先榨干 trace 内已有的实验证据**：检查模型在 trace 中是否已做过二分试探（例：Session `12236867450306714` span #35–#38 直接给出 `I3:I600`/`I561:I600` 成功 vs `I521:I610` 仅 90 行仍报 `!语法错误，)`，直接坐实**显式坐标行号 ≤ 600** 的硬边界）。
2. **源码定位（本机有对应仓库时）**：按线上版本核对主干分支，用 `Select-String` 定向检索错误文案、错误码或常量阈值，记录 `file:line`。
3. **`wps-jsapi-live` 本机最小单变量复现**：在真实 WPS 进程构造最小文档做单变量二分验证（如 600 行 vs 601 行），实验后关闭临时文档不留垃圾。
4. **环境受限时显式披露**：若本机无对应源码或无法启动 WPS，必须在 `_spec.json` 与 `README.md` 中写明边界依据（来自 trace 实证还是假设），严禁把猜测写成已验证事实。
