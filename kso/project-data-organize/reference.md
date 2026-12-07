# Project Data Organize — Reference

## 根目录发现

1. 若用户给出绝对/相对路径，规范化后使用。
2. 在工作区递归查找名为 `.project-data` 的文件（可跳过 `node_modules`、`.git`、大型 `output` 若明显无关；有疑义则列入候选）。
3. **0 个**：询问「请指定资料根目录路径」。
4. **1 个**：使用其所在目录。
5. **多个**：列出完整路径表，请用户选一个；禁止默认第一个。

标记文件：空文件即可。可选首行文本为人类可读项目名（不参与逻辑）。

## stable-id

身份键，用于 INDEX 行唯一标识；写入 sidecar / 导出文件头元数据。**不作为** `cloud-exports/` 或 `links/` 的主文件名。

优先级：

1. 金山文档分享链接中的 `link_id`（如 `https://www.kdocs.cn/l/XXXX` / `https://365.kdocs.cn/l/XXXX` → `XXXX`）
2. 其他 URL：去掉协议与尾部 `/` 后做短 hash（8–12 位小写 hex，同一 URL 必须稳定复现）
3. 无 URL 的本地登记：使用 `local-<短hash(相对路径)>`

## 标题安全化文件名（cloud-exports 与 links 共用）

**目标**：磁盘上的导出与 sidecar 尽量与云文档原标题一致，便于人读；`stable-id` 只写在 INDEX / 文件内元数据里。

1. **标题来源**（按优先级）：用户粘贴的文档名 → 云端返回的文件名/标题 → 不得已时用 `doc-<stable-id>`
2. **安全化**（仅去掉非法字符，尽量保持原样）：
   - 去掉或替换 Windows 非法字符：`\ / : * ? " < > |`（替换为全角或 `_`，优先全角：`：＊？＂＜＞｜`）
   - 去掉首尾空格与尾部 `.`
   - 保留中文、【】、『』、｜、下划线、短横线、空格等常见标题字符
   - 文件名过长（建议 stem ≤ 120 字符）时截断，但**不要**改成 hash
3. **路径**：
   - 导出：`cloud-exports/<安全化标题>.md`
   - sidecar：`links/<安全化标题>.md`（与对应 export **同一 stem**）
4. **重名**：同一资料根内若安全化后重名，后登记者在 stem 末追加 `-<stable-id>`（仅冲突时），并在 INDEX `notes`/备注说明；export 与 sidecar 同步使用带后缀的 stem
5. **标题变更（refresh/organize 更新）**：按新标题重算 stem；写入新 export / sidecar 后删除旧文件；同步更新 INDEX `title` 与 `export_path`
6. **兼容旧布局**：
   - 若发现 `cloud-exports/<stable-id>.md` 且 INDEX 仍指向它 → 迁移为标题文件名并更新 INDEX（删除旧 id 文件名）
   - 若发现 `links/<stable-id>.md` → 迁移为 `links/<stem>.md`（删除旧 id 文件名）；organize / refresh / 显式迁移时执行

## INDEX 表格列

| 列 | 说明 |
|----|------|
| stable_id | 见上（身份键，非磁盘主文件名） |
| title | 展示名 / 文件名来源；应与云文档原标题一致 |
| url | 云文档或外链；本地可为空 |
| kind | `kdocs` / `url` / `local` |
| export_path | 相对资料根，如 `cloud-exports/<原标题>.md`；local 可空 |
| export_status | `ok` / `failed` / `skipped` / `pending` |
| local_path | 散落或 raw 内路径（若有） |
| updated | ISO 日期时间 |

sidecar 约定路径不单独占一列：由 `export_path` 的 basename 推导为 `links/<basename>`；无 export 时按 title 安全化得到 stem。

本地文件登记另可有「本地登记」附表（路径、说明、处置：indexed/copied/moved）。

## INDEX 与 sidecar 同步

1. 先改 `INDEX.md`
2. 若有长备注，写/更新 `links/<原标题安全化>.md`（用 [templates/link-entry.md](templates/link-entry.md)）
3. 删除链接时：先从 INDEX 删行，再删对应 sidecar 与（可选，询问后）export 文件
4. 禁止只更新 sidecar 不改 INDEX
5. 定位已有 sidecar：优先 `links/<export stem>.md`；若无则查找旧布局 `links/<stable-id>.md` 并迁移

## 云文档导出

1. Read `~/.cursor/skills/kdocs/SKILL.md`
2. 确认 CLI/认证；失败则提示 `kdocs-cli auth login` 或 `auth set-token`（勿在对话打印 token）
3. `read_file` 传 `url`，目标 format 为 markdown
4. 按「标题安全化文件名」规则得到路径，将正文写入 `cloud-exports/<原标题安全化>.md`，**覆盖**同名文件；同步 `links/<同 stem>.md`
5. 文件头可加 3–5 行 HTML 注释元数据：`url`、`stable_id`、`title`、`exported_at`（可选）；其后为导出正文。不要改写正文语义。

## 散落文件

资料根**之外**、看起来像项目资料的文件（需求 md、纪要、表格等）：

- 默认只在 status/organize 中列出
- 处置前必须询问：仅登记 / 复制到 `raw/` / 移动到 `raw/`
- 用户未答复前不得操作

## status 检查项

- 资料根与 `.project-data` 是否存在
- INDEX 是否可读
- 链接行数；`export_status=ok` / `failed` 计数
- INDEX 声明的 export_path 是否存在于磁盘
- 对应 `links/<stem>.md` 是否存在（若仍为旧 `links/<stable-id>.md`，在 status 中提示待迁移）
- `SUMMARY.md` 是否存在
- 工作区疑似散落文件（启发式，仅提示）

## 项目资料目录编码

在 `<data-root>` 内新建/改写的 md、标记文件：UTF-8-BOM + CRLF（用户 preserve-file-encoding）。

本 skill 仓库内的 `SKILL.md` / templates / commands：保持 UTF-8（无 BOM）即可。
