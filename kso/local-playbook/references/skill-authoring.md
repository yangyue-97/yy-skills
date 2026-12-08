# 技能编写与存放规范

## 存放位置（先选对再动手）

| 范围 | 位置 | 说明 |
|---|---|---|
| 用户级（所有项目、Cursor/DSH/Antigravity 共用） | `~/.agents/skills/<name>/SKILL.md` | 该路径是 junction → `E:\yy-skills\kso`（git 仓库 `E:\yy-skills`）。改完需在该仓库 commit + push |
| 项目级（随仓库共享给团队） | `<repo>/.agents/skills/<name>/SKILL.md` | 随项目 VCS 提交；Cursor 也识别 `<repo>/.cursor/skills/`，必要时加 junction |
| 技能仓库型技能 | kso 里的 `cursor-cua`、`kos-exam-metrics`、`kos-exam-rootcause`、`wps-cpp-code-review` 是 junction，真实源在 `E:\repository\` 下对应仓库 | 修改请到真实源仓库改，不要在 junction 路径下直接改 |

用户级技能只写 `~/.agents/skills`（或等价的 `~/.cursor/skills`、`~/.dsh/skills`，三者指向同一目录），不要写到其它用户目录；也不要"三处各存一份"。

## 结构约定（本仓库的索引式写法）

- 主 `SKILL.md` 只放：frontmatter + 任务→参考文件索引表 + 少量铁律；一个技能注入目录的只有这一段，控制 token
- 细节放 `references/<主题>.md`，agent 按需读取；文件名用英文 kebab-case
- 大而全的"本机手册"类内容一律并入 `local-playbook`，不要另起零散技能

## 格式红线（违反则至少一家加载不了）

1. `SKILL.md` 第 1 行是 `---`，frontmatter 必含 `name` 和 `description`
2. `name`：kebab-case（`^[a-z0-9]+(-[a-z0-9]+)*$`）、≤64 字符、与目录名一致
3. `description`：≤500 字符，第三人称，写清 WHAT（做什么）+ WHEN（何时触发，含触发词）
4. 只扫一层：`skills/<name>/SKILL.md`；嵌套分组目录（如 `skills/group/<name>/`）不会被任何 agent 发现
5. 不要在多个技能根放同名技能——三家优先级不同，行为会不一致且难排查

## 外部安装器接入（如 REA）

部分安装器（REA 的 `rea setup` 等）会拒绝把技能装进符号链接目录，且其 uninstall/update 会跳过链接——若放任其写穿 junction，会把外部内容写进本仓库。约定：

1. **外部安装器一律装到真实根**（不在任何 git 仓库内的目录），如 `~/.claude/skills`、`~/.codex/skills`；绝不选中 `~/.agents/skills`、`~/.cursor/skills`、`~/.dsh/skills`（三者都是 junction）。
2. 需要三家可见时，在 kso 里建**反向 junction**：`kso/<skill-name>` → 真实根里的技能目录。
3. **必须在 `E:\yy-skills\.gitignore` 加 `kso/<skill-name>/`**——不加的话 git 会顺着 junction 把外部目录的内容提交进仓库（这是"污染 git 仓库"的第二种形态）。
4. 只要注册不装技能：`rea setup --skill=false --yes`。
5. 装完用 `rea doctor --client <client> --skill --json` 看 `identity.skill.state` 确认。

## 完成后

```powershell
pwsh D:\DSHWorkSpace\agent-skills\sync.ps1 verify   # 重名 / frontmatter / 接线审计
cd E:\yy-skills; git add -A; git commit -m "..."; git push
```
