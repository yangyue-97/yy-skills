---
name: cowork-fix-and-verify
description: 承接 cowork-trace-analysis 根因与 cowork-trace-to-eval 独立复现包，完成 WPS 端内灵犀（Cowork）问题的 Before 基线实跑、分层终态修复（端内技能/高级 JSAPI 与 Action/客户端插件）、跨机器全副本安全部署与 SHA256 防还原校验、以及 After 复跑与双轨双维（结果分 + Trace 健康度 + 防退化）验收，产出可审阅修复交付卡。当用户要求修复已复现的 Cowork 问题、部署并验证改前改后效果时使用。
---

# Cowork 问题修复与改前改后验证闭环

**只读本索引，按当前所处阶段按需读取 `references/*.md`，不要一次全读。**

| 任务阶段 | 参考文件 |
|---|---|
| 跨机器共享配置模板（`%USERPROFILE%\.config\cowork-skills\env.local.json`） | [references/env.example.json](references/env.example.json) |
| Phase 0–1：环境初始化、分层路由、隔离单题实跑、Before 门禁与离线降级 | [references/triage-and-before.md](references/triage-and-before.md) |
| Phase 2–3：三层终态修改规范、`fixkit deploy/rollback` 全副本部署与双次哈希核验 | [references/fix-and-deploy.md](references/fix-and-deploy.md) |
| Phase 4：双轨门禁（功能修复 vs 性能/稳定性）、终态文档无错检查、防退化与交付卡 | [references/verify-and-report.md](references/verify-and-report.md) |

## 铁律

1. **零硬编码、零私人依赖**：所有本机仓库与 WPS 路径统一通过 `%USERPROFILE%\.config\cowork-skills\env.local.json`（或 `COWORK_SKILLS_CONFIG` / `--config`）解析，首次使用必先跑 `fixkit.py init-env`。
2. **未复现禁止盲改**：必须先用 `fixkit.py run-case --tag before` 实跑复现包；若 Before 已满分且过程健康（0 报错、无严重信号），立即停止排查，禁止对着空气改代码。
3. **零侵入正式测评集**：`run-case` 仅在 `.resolve()` 临时隔离目录构造单题题库并自动清理运行目录，绝不改动正式题库；绝不信任 `run.py` 退出码 `0`，必须强校验报告正文无异常标记。
4. **全副本安全部署 + 防还原**：Layer 1 端内技能部署必须**同时覆盖** `wps.runtime_skills_dir` 与下发插件池 `addon_pool_root/<arch>/kcoworkdockskills_*/skills`（有下发插件时 WPS 实际优先加载后者）；下发插件含 `__attr.plg` 时必须先解锁；停 WPS 须显式确认 `--stop-wps`；每次部署自动生成 `deploy_manifest.json` 支持一键 `rollback`；部署后与跑测后均须通过 SHA256 核验（防 `.sandbox-skills-ok` 或 `download.7z` 还原）。
5. **双轨双维门禁（通过 ≠ 一切正常）**：功能修复要求 `after == 100` 且提分，性能/稳定性修复要求不降分且过程显著改善；终态 `.docx` 必无域报错文本（不以全 trace `DOC_ERROR_TEXT` 误杀）；禁止死锁/超时/连错≥3 与报错/绕路暴涨；关联老题零降分。
6. **严守仓库纪律**：只交付干净终态代码（无兼容层与过渡痕迹）；本地验证完结项报告前，绝不擅自 `git push`。

## 最短命令链

（将 `$FK` 指向本技能目录下的 `scripts/fixkit.py`。）

```powershell
python -X utf8 $FK init-env
python -X utf8 $FK run-case     --bundle "<bundle_dir>" --tag before --out "<work_dir>/before"
python -X utf8 $FK deploy       --layer 2 --stop-wps --backup-dir "<work_dir>/backup"
python -X utf8 $FK check-deploy --layer 2
python -X utf8 $FK run-case     --bundle "<bundle_dir>" --tag after  --out "<work_dir>/after"
python -X utf8 $FK diff         --before "<work_dir>/before/snapshot.json" --after "<work_dir>/after/snapshot.json" --out "<work_dir>/fix_report.md"
python -X utf8 $FK verify-fix   "<work_dir>"
```
