---
name: kdocs-prod-proxy
description: >-
  Helps Cursor Agent reach Kingsoft/kdocs production from a test-network machine
  by setting session HTTP(S)_PROXY for kdocs-cli. Use when calling kdocs-cli,
  exporting cloud docs, handling 400006 auth failures on test net, or when
  project-data-organize / kdocs skill requires production access. Read before
  kdocs-cli; on 400006 apply proxy and retry before auth login.
---

# kdocs-prod-proxy

测试网机器上，让 Agent 通过会话级代理访问金山**正式环境**的 `kdocs-cli`。

浏览器 SwitchyOmega PAC **不会**作用于 CLI；必须设置 `HTTP_PROXY` / `HTTPS_PROXY`。

## 何时启用

- 即将调用 `kdocs-cli`（含 `project-data-organize` 的导出/refresh）
- 返回 `400006` 或明显连错环境 / 鉴权失败
- 用户提到正式环境、测试网、方案 A、prod proxy

## 配置解析顺序

1. 若存在 `%USERPROFILE%\.cursor\kdocs-prod-proxy.env`（即 `~/.cursor/kdocs-prod-proxy.env`），读取其中的 `HTTP_PROXY` / `HTTPS_PROXY`（可只配一个，另一个取同值）
2. 否则使用默认：`http://54.222.136.100:37070`
3. 仅设置**当前 shell 会话**环境变量，不修改系统全局代理

PowerShell 示例：

```powershell
$env:HTTP_PROXY  = "http://54.222.136.100:37070"
$env:HTTPS_PROXY = "http://54.222.136.100:37070"
```

若使用 env 文件，先解析再赋值（可用 Python 读取 `KEY=VALUE` 行，忽略空行与 `#` 注释）。

## 半自动流程（必须）

1. 调用 `kdocs-cli` 前：Read 本 skill（及挂钩方要求的 `kdocs` skill）
2. 可先不设代理探测：`kdocs-cli auth status` 或轻量 `drive read-file`
3. 成功 → 继续业务
4. 失败且像正式环境/鉴权问题（尤其 `400006`）→ 按「配置解析顺序」设置代理 → **重试同一操作**
5. 向用户简短说明「已启用正式环境代理」；不要重复完整方案分析
6. 代理后仍失败 → 提示检查代理可达性；再建议 `kdocs-cli auth login`（浏览器需能访问正式环境，如已开 SwitchyOmega）
7. **禁止**打印完整 Token

## 与其它 skill

- `kdocs`：`400006` 应先按本 skill 套代理重试，再 `auth login`
- `project-data-organize`：云文档导出前须遵循本 skill

细节与排查见 [reference.md](reference.md)。
