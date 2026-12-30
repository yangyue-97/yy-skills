# 技能编写与存放规范

## 拓扑（2026-12-08 起：联合根模型）

```
E:\yy-skills\kso            真实目录 + git 仓库：手写技能的唯一源
~/.agents/skills            真实目录（联合根）：外部安装器（REA 等）直接安装于此；
                            手写技能以【每技能一条 junction】挂进来
~/.cursor/skills            junction → ~/.agents/skills
~/.dsh/skills               junction → ~/.agents/skills
~/.gemini/config/skills.json  entries 指向 ~/.agents/skills
```

## 存放位置（先选对再动手）

| 来源 | 写到哪 | 之后 |
|---|---|---|
| 手写技能 | `~/.agents/skills/<name>/SKILL.md`（联合根，直接写） | 跑 `pwsh D:\DSHWorkSpace\agent-skills\sync.ps1 apply`：脚本会把它**自动移入 kso** 并换成 junction；然后在 `E:\yy-skills` commit + push |
| 外部安装器（REA 等） | 不干预，让它装 `~/.agents/skills` | 它自己的 update/uninstall 管理；**不要**把它折叠进 kso（脚本已按名单豁免 `reverse-engineer-anything`） |
| 项目级（随仓库共享） | `<repo>/.agents/skills/<name>/SKILL.md` | 随项目 VCS 提交；Cursor 也识别 `<repo>/.cursor/skills/` |
| 技能仓库型技能 | kso 里的 `cursor-cua`、`kos-exam-metrics`、`kos-exam-rootcause`、`wps-cpp-code-review` 是 junction，真实源在 `E:\repository\` 下对应仓库 | 修改请到真实源仓库改，不要在 junction 路径下直接改 |

`sync.ps1 apply` 幂等，可反复跑；它会做三件事：折叠联合根里的新真实技能进 kso、为 kso 每个技能补 junction、保证 cursor/dsh 根指向联合根。

## 铁律（防止污染与安装器拒绝）

1. **`~/.agents/skills` 必须保持真实目录**，不得建成 junction/链接，也不得指向 git 仓库内部——否则外部安装器（REA `setup`）要么拒绝安装，要么写穿链接污染 `E:\yy-skills`。
2. **外部安装器托管的技能不要手工改、不要折叠进 kso**：它们的 update/uninstall 以安装器清单为准，搬走会留下孤儿状态。
3. git 仓库（`E:\yy-skills`）只收手写内容；如果某个安装器坚持要往 git 仓库里装，拒绝它并改装联合根。
4. 不要在联合根里手改 kso 挂进来的技能（那是 junction，改动会写进 kso——如果这正是本意，改完记得 commit+push）。

## 结构约定（本仓库的索引式写法）

- 主 `SKILL.md` 只放：frontmatter + 任务→参考文件索引表 + 少量铁律；一个技能注入目录的只有这一段，控制 token
- 细节放 `references/<主题>.md`，agent 按需读取；文件名用英文 kebab-case
- 大而全的"本机手册"类内容一律并入 `local-playbook`，不要另起零散技能
- 设计或压缩技能时，关于入口选择、可组合示例和删减验证，参见 `design-guardrails` 的 `references/agent-surface-and-skill.md`

## 格式红线（违反则至少一家加载不了）

1. `SKILL.md` 第 1 行是 `---`，frontmatter 必含 `name` 和 `description`
2. `name`：kebab-case（`^[a-z0-9]+(-[a-z0-9]+)*$`）、≤64 字符、与目录名一致
3. `description`：≤500 字符，第三人称，写清 WHAT（做什么）+ WHEN（何时触发，含触发词）
4. 只扫一层：`skills/<name>/SKILL.md`；嵌套分组目录（如 `skills/group/<name>/`）不会被任何 agent 发现
5. 不要在多个技能根放同名技能——三家优先级不同，行为会不一致且难排查

## 外部安装器接入（如 REA）

REA 的 `rea setup` 会把捆绑技能装进所选 client 的个人技能根（无 client 时默认 `~/.agents/skills`），并**拒绝符号链接目录**（上游 #3108，防止写穿链接污染 git 仓库）。在本机拓扑下的处理：

1. **什么都不用做**：联合根 `~/.agents/skills` 是真实目录且不在 git 仓库内，REA 直接装即可通过检查，三家经 cursor/dsh 根都能看到。
2. 安装后跑 `pwsh D:\DSHWorkSpace\agent-skills\sync.ps1 verify`：`reverse-engineer-anything` 应显示为 "installer-owned (kept)"，不会被折叠进 kso。
3. 如需装到特定 client 根，选真实目录的（`~/.claude/skills`、`~/.codex/skills`），不要选 junction 根（`~/.cursor/skills`、`~/.dsh/skills`）。
4. 状态确认：`rea doctor --client <client> --skill --json` 看 `identity.skill.state`。
5. 卸载（`rea uninstall`）后联合根里的目录随之消失，无需清理；若留下死链 junction，`sync.ps1 verify` 会报，`cmd /c rmdir` 删链接即可。

## 完成后

```powershell
pwsh D:\DSHWorkSpace\agent-skills\sync.ps1 verify   # 重名 / frontmatter / 接线审计
cd E:\yy-skills; git add -A; git commit -m "..."; git push
```
