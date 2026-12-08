---
name: skill-authoring
description: 创建或修改 agent 技能（SKILL.md）时的存放位置与格式规范。当用户要求"写个技能/新建 skill/改 skill/整理技能目录/发布技能"，或当前任务涉及创建、编辑、移动任何 SKILL.md 时使用。
---

# 技能编写与存放规范

## 存放位置（先选对再动手）

| 范围 | 位置 | 说明 |
|---|---|---|
| 用户级（所有项目、Cursor/DSH/Antigravity 共用） | `~/.agents/skills/<name>/SKILL.md` | 该路径是 junction → `E:\yy-skills\kso`（git 仓库 `E:\yy-skills`）。改完需在该仓库 commit + push |
| 项目级（随仓库共享给团队） | `<repo>/.agents/skills/<name>/SKILL.md` | 随项目 VCS 提交；Cursor 也识别 `<repo>/.cursor/skills/`，必要时加 junction |
| 技能仓库型技能 | kso 里的 `cursor-cua`、`kos-exam-metrics`、`kos-exam-rootcause`、`wps-cpp-code-review` 是 junction，真实源在 `E:\repository\` 下对应仓库 | 修改请到真实源仓库改，不要在 junction 路径下直接改 |

用户级技能只写 `~/.agents/skills`（或等价的 `~/.cursor/skills`、`~/.dsh/skills`，三者指向同一目录），不要写到其它用户目录；也不要"三处各存一份"。

## 格式红线（违反则至少一家加载不了）

1. `SKILL.md` 第 1 行是 `---`，frontmatter 必含 `name` 和 `description`
2. `name`：kebab-case（`^[a-z0-9]+(-[a-z0-9]+)*$`）、≤64 字符、与目录名一致
3. `description`：≤500 字符，第三人称，写清 WHAT（做什么）+ WHEN（何时触发，含触发词）
4. 只扫一层：`skills/<name>/SKILL.md`；嵌套分组目录（如 `skills/group/<name>/`）不会被任何 agent 发现
5. 不要在多个技能根放同名技能——三家优先级不同，行为会不一致且难排查

## 完成后

```powershell
pwsh D:\DSHWorkSpace\agent-skills\sync.ps1 verify   # 重名 / frontmatter / 接线审计
cd E:\yy-skills; git add -A; git commit -m "..."; git push
```
