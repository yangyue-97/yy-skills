# `lingxiclaw` 真实 Trace 结构与清洗规范

## 1. 会话到 Trace 的一对多拓扑

- `session_id` 对应 tag `gen_ai.conversation.id`。
- 一个会话在 `_sessions.json` 中常映射为 `0..N` 条 `trace_id`：
  - **多轮业务 trace**：按首 span `startTime` 升序串联。
  - **伴生 1-span 空 trace**：仅含 1 个根 span（`invoke_agent lingxiclaw`，无 `chat <model>`、无 `execute_tool`），必须剔除，仅在 `_index.json` 记入 `companion_empty_traces`。
- **目录文件过滤**：严格按 `^[0-9a-f]{32}\.txt$` 匹配 trace 文件，免疫同目录下的 `ids.txt`、`_sids.txt` 等清单文件。

## 2. 单条业务 Trace 的两大统计陷阱

```text
invoke_agent lingxiclaw                      [根 span，duration 单位为微秒 μs]
 ├── chat                                    [⚠️ 陷阱1：外层会话包装 span，无 usage token，耗时≈整条 trace]
 ├── agent_turn 1
 │    ├── chat pro                           [真实 LLM 推理 span，带 gen_ai.usage.*]
 │    └── execute_tool client_run_command    [真实工具 span，call_id="call_*"，input 含 command + args]
 └── execute_tool client_run_command         [⚠️ 陷阱2：客户端桥接镜像 span，直挂根下，数字 call_id，input 仅 brief/reason]
```

**强制清洗规则**：
1. **剔除外层 `chat` 包装器**：只采集带 `gen_ai.usage.input_tokens`（或父节点为 `agent_turn *`）的 `chat <model>` span。
2. **剔除网关镜像与生命周期伪工具 `execute_tool`**：网关服务（`cowork-copilot-api-public-*`）直挂根 span（非 `agent_turn` 子节点）会产出 1:1 桥接镜像（如无 `"command"` 键的 `client_run_command` 及数字 `call_id` 的 `jsapi_wiki`/`memory`/`generate_image`）与生命周期伪工具（`run_end`/`sync_snapshot`/`source_resolve`），统计调用次数、错误与耗时前必须统一过滤。

## 3. `client_run_command` 二级子通道解包

| 判定条件 | 归一化通道标识 | 层级 |
|---|---|---|
| `command` 为 `wps_read`/`wps_text`/`wps_format`/`wps_object`/`wps_typeset`/`wps_ai_table_style`/`et_read_range`/`pdf_read` 且 `args.mode == "help"` | `<command>(help)` | L1 查帮助 |
| 同上 `command` 且 `args.action` 非空 | `<command>.<action>` | L1 预设动作 |
| 同上 `command` 但缺 `args.action` 且非 help | `<command>.<missing_action>` | L1 参数畸形 |
| `command == "wps_doc_js"`（仅读 `manuals` 记为 `wps_doc_js(manuals)`） | `wps_doc_js` | L2 OOXML 脚本 |
| `command` 为 `jsrunner`/`kwpsjsrunner`/`jsapisearch` | `<command>` | JSAPI 脚本 |
| `command` 为 `draftTool`/`everythingsearchcli` 等 | `client:<command>` | 客户端辅助 |
| `agent_turn` 内真实调用但漏传 `command` | `client:<missing_command>` | 参数畸形（记 `MISSING_COMMAND`） |
| `command` 为非标识符长串（如整行 PowerShell） | `client:<invalid_command>` | 模型幻觉（记 `INVALID_COMMAND`） |

## 4. 用户原话、结构化判错与双层解耦耗时模型

- **用户原话（防历史回放重复）**：每轮 `chat <model>` 的 `gen_ai.input.messages`（`parts[].content`）携带全量历史消息；首轮恢复前置历史后，后续每轮仅取该 `chat` 中**最后一条** `<user_request>` 并做相邻去重，同时剥离 `interrupted` 续跑前缀并记入 `USER_INTERRUPTED` 信号。
- **结构化工具判错与文档级错误分离**：
  - **工具层错误（`error_spans`）**：先执行最多 3 层 JSON 解包（兼容 ES 星号脱敏值修复），按 `ok == false`、`isError == true`、`exit_code != 0`、非空 `error`/`err`、`forward-exec-failed`、`stderr_output` 内层错误码判定；纯文本工具按各工具显式失败头（如 `加载技能...失败`、`退出码: 非0`、`等待超时`、`Python 执行异常`）判定，严禁对 `load_skill`/`file`/`wps_read` 返回的正文跑宽泛关键词正则。
  - **文档级错误文本（`doc_error_texts`）**：当工具调用本身返回成功（`ok: true` / `isError: false`），但观测到的文档内容仍含域错误文本（`!语法错误`、`错误！未定义书签`、`错误！未找到目录项` 等，排除 `load_skill`/`jsapi_wiki` 手册）时，单独记入 `doc_error_texts`、触发 `DOC_ERROR_TEXT` 信号并在摘要卡与轨迹 `[DOC_ERR: ...]` 高亮，不混入 `error_spans`。
- **双层耗时模型**（单位 ms，span 时间均为微秒 `/ 1000`）：
  - `active_turn_wall_ms`：各业务请求有效执行窗口总和；
  - `user_gap_ms`：多条业务 trace 之间的用户思考/离开间隔；
  - `tail_hang_ms`：传入 `reported_duration_s`（`_cases.json` 或 `--reported-duration-s`）时为 `max(0, reported_duration_ms - 会话总跨度)`，未传时为 `null`（摘要显示 `N/A(无上报耗时)`，导出表留空，不填假 `0`）；
  - **有效窗口五桶**（基于区间并集，不重叠双算）：`doccmd`（`client_run_command`）、`shell`（`bash` + `await`）、`python`（`python_cell_exec`）、`other_tool`（其余 `execute_tool`）、`llm_chat`（有效 `chat <model>`），剩余为 `framework_idle`。
