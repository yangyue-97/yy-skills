# 六阶段端到端流程与门禁

## 全局数据流

```text
用户输入（session_id / trace_id / 问题清单）
  │
  ▼ [阶段 0 · 输入规范化]
analysis/out/<round>/_cases.json + _sids.txt（或 _ids.txt）
  │
  ▼ [阶段 1 · 取数解密与五项实质体检]（fetch-trace-cli + tracekit.py index --check）
analysis/traces/<round>/<tid>.txt + _sessions.json + _results.json + _verify.log + _index.json
  │
  ▼ [阶段 2 · 会话级预解剖]（tracekit.py digest）
analysis/out/<round>/_digests/case_<idx>.json & case_<idx>.md
  │
  ▼ [阶段 3 · 逐案核验]（≤15 案单代理；>15 案分组子代理并行，只产事实与大类）
analysis/out/<round>/_claims_part*.jsonl
  │
  ▼ [阶段 4 · 全局聚类与编号]（主代理独占：收敛 A1..Dn 词表并回填）
analysis/out/<round>/_verdicts.json
  │
  ├─► [阶段 6 · 证据升级（按需对关键 L3 触发）]
  │     --hydrate 回填 │ 同分支源码定位 │ wps-jsapi-live 复现 │ 新分支演进核查
  │
  ▼ [阶段 5 · 交付渲染与硬机检]（tracekit.py verify 退出码 0 方可交付）
1. 根因分析_<YYYYMMDD>.md
2. 逐案根因_按清单错误顺序.md
3. 逐案根因明细_<YYYYMMDD>.csv（及 .xlsx，>15 案必出）
```

## 阶段 0 · 输入识别与规范化

1. **单个/多个 `session_id`**（10~64 位纯数字）：生成 `_cases.json`（`claim: null`）与 `_sids.txt`。
2. **单个/多个 `trace_id`**（32 位十六进制）：生成 `_cases.json`（填 `tid`）与 `_ids.txt`。
3. **问题清单**（云文档经 `kdocs` + `kdocs-prod-proxy` 读取、`.xlsx`/`.csv`/`.md`、或粘贴表格）：按**原清单错误出现先后顺序**从 `1` 连续编号写入 `_cases.json`，保留 `cat`、`reported_duration_s`、`claim`。重复 `sid` 保留独立 `idx` 并在 `dup_of_idx` 标注首次出现案号。

## 阶段 1 · 取数、解密与五项实质门禁

```powershell
$FETCH = "$env:USERPROFILE\.agents\skills\fetch-trace-cli\scripts\trace_fetch.py"
python -X utf8 $FETCH fetch --sessions-file "analysis/out/<round>/_sids.txt" `
  --env prod --out "analysis/traces/<round>" --shards 6

$TK = "$env:USERPROFILE\.agents\skills\cowork-trace-analysis\scripts\tracekit.py"
python -X utf8 $TK index "analysis/traces/<round>" `
  --cases "analysis/out/<round>/_cases.json" --check
```

- 遇到 exit `3`（`needs_jwt` / `needs_mfa`）立即中止并请用户刷新 Cookie 或提供手机 MFA 验证码。
- **`index --check` 五项硬门禁**（默认缺失体检产物直接 exit `1`；合成/历史无体检文件目录需显式传 `--allow-missing-artifacts` 并记入 `_index.json.gates_exempted`）：
  1. 读取 `_results.json`（`>50` 条必有），全部条目 `plaintext_ok == true`、`residual == 0`，`prod/gray` 密文必有 `decrypted == true`。
  2. `prod/gray` 环境必有 `_verify.log` 且末尾含 `✅ 零残留，结构与原始完全一致`。
  3. 扫描全部 `^[0-9a-f]{32}\.txt$`：无任何 `.s`/`.z.s` 结尾 tag；含 `chat <model>` 的业务 trace 必有非空明文 `gen_ai.input.messages` 或 `gen_ai.output.messages`；当 `≥5` 个文件且 `≥10` 次工具调用仍 `gen_ai.tool.input` 唯一值 `≤1` 时判 `error`（2~4 个文件小样本判 `warning`）。
  4. 按文件取末条 span 结束时刻，若距当前时间 `< 10 分钟`，单文件输出一条告警提示 ES 近实时索引可能未刷完。
  5. 对 `_sessions.json` 未命中的 `sid`，若需用 `--env gray` 反查，必须输出到独立临时子目录（`--out "analysis/traces/<round>/_probe_gray"`，**严禁直接写回 `<round>` 以免覆写主 `_sessions.json`**），再将 `_probe_gray/_sessions.json` 拷为 `analysis/traces/<round>/_sessions_gray.json` 后重跑 `index --check`；仍无 trace 且含冷启动/假 success/网络异常特征标 `pre_session`，否则标 `not_in_env`（记录 `probed_envs`）；原清单无 ID 标 `no_id_in_source`。

## 阶段 2 · 会话级预解剖

```powershell
python -X utf8 $TK digest "analysis/traces/<round>" `
  --cases "analysis/out/<round>/_cases.json" --out "analysis/out/<round>/_digests"
```

产出 `case_<idx>.json` 与 `case_<idx>.md`（每案 ≤60 行）。严禁跳过此步直接整读原始 `.txt`。

## 阶段 3 · 逐案核验

- `1~15` 案：主代理直接通读 `_digests/case_*.md` 核验。
- `>15` 案：按 `references/verification.md` 分组启动并行子代理，输出 `_claims_part*.jsonl`。
- 需要查看被摘要卡截断的某条具体 span 全文时，运行：
  `python -X utf8 $TK inspect "analysis/traces/<round>" --tid <tid> --span <span_id>`

## 阶段 4 · 全局聚类与编号

主代理收齐全部 `_claims_part*.jsonl`，校验 `1..N` 无遗漏后，全局聚类收敛为 `A1..An`、`B1..Bn`、`C1..Cn`、`D1..Dn`，回填每案 `primary_id` / `secondary_ids`，落盘 `_verdicts.json`。

## 阶段 5 · 交付渲染与硬机检

按 `references/outputs.md` 模板渲染主报告与逐案文档，运行 `tracekit.py verify`（含 `--export-table`），退出码 `0` 方可交付。

## 阶段 6 · 证据升级（按需）

对影响高优修复决策的 `L3` 项，按 `references/escalation.md` 执行 `--hydrate` / 同分支源码定位 / `wps-jsapi-live` 复现，升级为 `L1` 或 `L2` 后更新 `_verdicts.json` 并重跑 `verify`。
