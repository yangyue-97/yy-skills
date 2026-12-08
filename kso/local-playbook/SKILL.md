---
name: local-playbook
description: 本机 WPS 开发与常用操作手册（索引式，细节在 references/ 按需读取）。覆盖：分支路径与初始化（E:\branch、krepo-ng）、WPS 编译（start-cmake/make/krepo-ng build）、运行与重启、替换客户端插件与加载项（webaddons/office6）、本机杂项（缓存清理/代理/TortoiseGit），以及 agent 技能编写规范。当任务涉及编译 WPS、找分支或 office6 路径、替换插件、配置本机环境、编写或修改技能时使用。
---

# 本机操作手册（local-playbook）

**只读本索引，按任务加载对应 references/*.md，不要一次全读。**

| 任务 | 参考文件 |
|---|---|
| WPS 分支初始化、编译、日常构建、运行/重启 | [references/wps-build.md](references/wps-build.md) |
| 替换客户端插件/加载项、web 前端调试 | [references/wps-plugin-replace.md](references/wps-plugin-replace.md) |
| 本机杂项：缓存清理、krepo 代理、TortoiseGit、机器人通知 | [references/machine-misc.md](references/machine-misc.md) |
| 编写/修改 agent 技能的位置与格式规范 | [references/skill-authoring.md](references/skill-authoring.md) |

## 铁律（任何任务都适用）

1. 大多数操作封装在 PowerShell profile 函数里（`C:\Users\yangyue\Documents\PowerShell\yy.ps1` 等），直接调函数，不要重复造轮子；函数行为以 references 里的说明为准。
2. 杀 WPS 进程前优先用 `Stop-Wps`（有确认逻辑），不要盲目 `taskkill`；替换/编译前必须先停进程，否则文件被占用。
3. `make` 有个易拼错的别名 `maek`，指的都是同一个函数。
4. 涉及编写技能时，遵守 skill-authoring 规范：手写技能直接写 `~/.agents/skills`（联合根，真实目录），写完跑 `pwsh D:\DSHWorkSpace\agent-skills\sync.ps1 apply` 自动折叠进 kso（git）并挂回 junction，再 commit + push + verify；外部安装器（REA 等）装联合根，其托管的技能不要折叠、不要手改。
