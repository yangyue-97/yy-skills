---
name: project-data-organize
description: >-
  Organizes project working data under a user-chosen data root: registers cloud-doc
  links, exports them to local Markdown via kdocs, indexes materials without altering
  originals, and supports project closeout summary. Use only when explicitly invoked
  via /project-data-organize, /project-data-organize-init, /project-data-organize-refresh,
  /project-data-organize-closeout, /project-data-organize-status, or Chinese phrases
  整理项目数据 / 初始化项目资料 / 项目收尾 / 项目资料状态. Do not auto-apply.
disable-model-invocation: true
---

# Project Data Organize

显式整理项目过程资料。入口：Cursor slash commands，或手动 @ 本 skill。

**依赖**：云文档导出前必须先 Read 并遵循 `~/.cursor/skills/kdocs/SKILL.md`，并遵循 `~/.cursor/skills/kdocs-prod-proxy/SKILL.md`（测试网访问正式环境时的会话代理；见该 skill 半自动流程）。

## Quick Start — 命令路由

| 用户输入（slash 或手打） | 模式 |
|--------------------------|------|
| `/project-data-organize-init` 或 `/project-data-organize init` | `init` |
| `/project-data-organize`（可附粘贴内容） | `organize` |
| `/project-data-organize-refresh` 或 `... refresh` | `refresh` |
| `/project-data-organize-closeout` 或 `... closeout` | `closeout` |
| `/project-data-organize-status` 或 `... status` | `status` |

中文等价：初始化项目资料→`init`；整理项目数据→`organize`；刷新云文档导出→`refresh`；项目收尾/结项归档→`closeout`；项目资料状态→`status`。

解析顺序：slash 文件名模式 > 空格子命令 > 中文触发词。无法判定时询问用户。

## 资料根目录解析

优先级：

1. 用户本次消息明确给出的路径
2. 工作区内唯一的 `.project-data` 标记所在目录
3. 多个 `.project-data` → **列出全部路径并询问**，禁止猜测
4. 均无 → 询问用户要创建/使用的资料根目录路径

解析细节与命名规则见 [reference.md](reference.md)。

## 目录约定

```text
<data-root>/
  .project-data
  INDEX.md
  links/              # sidecar 备注，非真相源；文件名用 <原标题安全化>.md
  cloud-exports/      # <原标题安全化>.md，覆盖更新（须可读、贴近原名）
  raw/                # 原始材料，默认只读
  notes/              # 可写说明
  SUMMARY.md          # 仅 closeout 覆盖写入
```

模板：[templates/INDEX.md](templates/INDEX.md)、[templates/link-entry.md](templates/link-entry.md)、[templates/SUMMARY.md](templates/SUMMARY.md)。

## 不可变规则

**禁止**

- 修改 `raw/` 内文件内容
- 修改云端文档内容（本 skill 只读导出）
- 未询问用户就移动/复制/删除散落在资料根外的文件
- 用 `stable-id` / hash 作为 `cloud-exports/` 或 `links/` 的主文件名（`stable-id` 只作 INDEX 身份键与文件内元数据）

**必须**

- `cloud-exports/` 与 `links/` 文件名尽量保持云文档**原标题**（同一套安全化规则，见 reference）
- INDEX 的 `export_path` 与磁盘实际文件名一致；sidecar 路径与对应 export 的 stem 一致（`links/<与 export 相同的 stem>.md`）

**允许写入**

- `INDEX.md`、`links/`、`cloud-exports/`、`notes/`、`SUMMARY.md`、`.project-data`

**索引真相源**

- 以 `INDEX.md` 表格为准；先更新 INDEX，再同步 `links/<原标题安全化>.md` sidecar（可选长备注）

## 模式：init

```
Task Progress:
- [ ] Resolve data root (ask if needed)
- [ ] Create links/ cloud-exports/ raw/ notes/
- [ ] Write .project-data
- [ ] Write INDEX.md from template
- [ ] Report ready paths
```

`.project-data` 可为空文件，或一行说明（如项目名）。项目资料目录内新建 md 使用 UTF-8-BOM + CRLF（preserve-file-encoding）。

## 模式：organize

```
Task Progress:
- [ ] Ensure data root exists (else init or ask)
- [ ] Parse $ARGUMENTS / paste: kdocs URLs, other URLs, local paths, notes text
- [ ] For each cloud doc: register in INDEX + export md
- [ ] For loose local files: ASK user (register / copy / move) before acting
- [ ] Write free-form notes under notes/ if appropriate
- [ ] Sync sidecars; update INDEX timestamps
- [ ] Report change list
```

云文档步骤：

1. 计算 `stable-id`（见 reference；身份键，不用于 `cloud-exports/` / `links/` 主文件名）
2. 确定展示标题 `title`（用户粘贴标题优先；否则用云文档名）
3. 按 reference「标题安全化文件名」规则生成 stem，得到 `export_path` = `cloud-exports/<stem>.md`，`link_path` = `links/<stem>.md`
4. INDEX 登记：title、url、stable-id、export_path、export_status、updated
5. Read kdocs skill → `read_file`（url）取 markdown → 写入该 `export_path`（覆盖）；同步/写入 `link_path` sidecar；若标题变更导致新路径不同，写入新文件并删除旧 export / 旧 sidecar（先确认 INDEX 已指向新路径）
6. 失败：仍保留 INDEX 行，`export_status=failed`，仍应写/保留 `links/<stem>.md`；向用户说明（含未认证时提示 `kdocs-cli auth`）
7. **兼容旧布局**：若存在 `links/<stable-id>.md`，迁移为 `links/<stem>.md` 后删除旧文件

## 模式：refresh

```
Task Progress:
- [ ] Resolve data root
- [ ] Read all cloud links from INDEX
- [ ] Re-export each to INDEX 中的 export_path（原标题文件名，覆盖）
- [ ] 同步 `links/<stem>.md`；兼容迁移旧 `links/<stable-id>.md`
- [ ] 若云端标题变化：按规则重算文件名，重命名/迁移 export 与 sidecar，更新 INDEX
- [ ] Update export_status / updated in INDEX
- [ ] Report successes and failures
```

不写 `SUMMARY.md`。

## 模式：closeout

```
Task Progress:
- [ ] Run refresh
- [ ] Read INDEX, cloud-exports, notes, raw listing (do not rewrite raw)
- [ ] Draft summary in chat
- [ ] Overwrite SUMMARY.md from template structure
- [ ] Update INDEX last_organized / note closeout time
```

## 模式：status

只读。汇报：资料根路径、链接数、export 齐全/失败数、`SUMMARY.md` 是否存在、资料根外疑似散落文件（仅提示，不移动）。

## 完成后汇报格式

- 模式与资料根路径
- 新增/更新的链接与导出文件
- 询问中的散落文件（若有）
- 失败项与下一步（如认证）

## 自测清单（实现后人工点验）

1. `/project-data-organize-init` 能建目录与 INDEX
2. organize 粘贴一条说明性 URL（无真实导出也可）时 INDEX 有行，且 `cloud-exports/` 与 `links/` 文件名均贴近原标题（不是 stable-id）
3. `/project-data-organize-status` 只读不改文件
4. 手打 `/project-data-organize init` 路由到 init
