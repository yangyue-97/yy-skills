# Phase 0–1：环境初始化、分层路由与 Before 基线实跑

## 1. 跨机器共享配置初始化（Phase 0）

所有 cowork 技能共用同一份本机外置配置 `%USERPROFILE%\.config\cowork-skills\env.local.json`（不入 git；可用环境变量 `COWORK_SKILLS_CONFIG` 或 `--config` 覆盖）。

首次在新机器使用时运行：

```powershell
python -X utf8 $FK init-env --kos-repo "<本地 wps_kos 根目录>" --skills-src "<端内技能源码目录>" --kwpsapiex-src "<kwpsapiex 源码目录>"
```

`init-env` 会自动完成：
1. **WPS 安装目录探测**：依次检查 `HKLM\SOFTWARE\kingsoft\Office\6.0\Common`、`HKLM\SOFTWARE\WOW6432Node\kingsoft\Office\6.0\Common`、`HKCU\SOFTWARE\kingsoft\Office\6.0\Common` 及 `%LOCALAPPDATA%\Kingsoft\WPS Office` 下带 `office6\wps.exe` 的最高版本目录。
2. **相对路径自动派生**：填写 `kos_repo_root` 后，自动推导 `cowork_runner_dir`、`score_engine_dir`、`data_json_dir`。
3. **兄弟技能零配置发现**：自动按同级技能目录及常见客户端根（`~/.agents/skills`、`~/.cursor/skills`、`~/.codex/skills`、`~/.claude/skills`、`~/.dsh/skills`）发现 `tracekit.py`、`evalkit.py`、`trace_fetch.py`。
4. **Runner Python 环境预检**：检查 `tools.runner_python` 版本（推荐 Python 3.9–3.12）及跑测依赖可用性。

> 切换测试本地编译构建版时，将 `wps.target_mode` 改为 `"build"` 并填写 `wps.build_office6`（`<branch>\<debug|release>\wps_build\WPSOffice\office6`）；`run-case` 会自动向子进程注入 `WPS_ROOT=<目标 office6>`。

## 2. 修复分层路由

拿到已通过 `evalkit.py verify-bundle` 的复现包与根因结论后，先判定归属层：

| 层级 | 典型根因 | 源码配置键 |
|---|---|---|
| **Layer 1（端内技能/指引层）** | 模型选路错、缺防呆规则、不识内核限制（如公式行号上限 600） | `repos.skills_src` |
| **Layer 2（高级 JSAPI / L1 Action 层）** | `wps.js` 封装缺陷、`wps_agent` 帮助与路由不一致 | `repos.kwpsapiex_src` |
| **Layer 3（插件 DLL / C++ 内核层）** | `wps_doc_js` OOM/崩溃、RPC 死锁、原生组件缺陷 | `repos.cpp_branch_root` |

## 3. Before 基线实跑（Phase 1）

```powershell
# 可先用 --dry-run 验证隔离单题题库构造（不拉起 WPS）
python -X utf8 $FK run-case --bundle "<bundle_dir>" --tag before --out "<work_dir>/before" --dry-run

# 真实运行（会启动/复用本机 WPS 灵犀；支持 --repeat N 测偶现波动）
python -X utf8 $FK run-case --bundle "<bundle_dir>" --tag before --out "<work_dir>/before"
```

`run-case` 内部严格遵循 `cowork_runner` 契约：
- 在 `.resolve()` 临时目录实拷贝组装单题 `Q901` 题库（彻底消除 Windows 8.3 短路径与软链拒绝）；
- 自动生成完整三件套：`exam_questions.json`（含 `app_type`/`kind`/`scenario`）、`exam_config.json`（含 `paperIdList`）、`input_attachments.json`（无附件也写空数组 `[]`）；
- 显式传 `--scene all --force` 并注入 `WPS_ROOT` 与 `runner_python` PATH 前缀；
- **绝不轻信 `run.py` 退出码 `0`**：强校验报告正文无 `===== 错误 =====` / `===== 执行异常 =====` / `===== 输入文件失败 =====`；
- 扫描**终态答卷 `.docx`** 的 `word/document.xml` 生成 `final_doc_errors[]`；
- 解析多轮 `.traces.json` 全部 `trace_id`，按 `tools.trace_env` 调 `fetch-trace-cli`（含短退避重试应对 ES 索引延迟）并调用 `tracekit.analyze_session`；离线或无权限时写入 `trace_status: "skipped_offline" | "auth_required"`，绝不伪造 `0` 报错。

### Before 门禁
若 `before/snapshot.json` 满足 `total_score == 100` 且 `final_doc_errors == []` 且 `trace_status == "ok"` 且 `error_count == 0` 且无严重信号 → **说明当前环境未复现问题，立即停止**，优先核查分支版本、本机已部署库版本或样张触发条件。
