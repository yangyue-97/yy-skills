---
name: wps-code-wiki
description: 查询 WPS Office 内部代码 Wiki（http://10.160.21.87:28765/），获取 1011 个 C++ 模块的架构文档、核心类、依赖关系和 Mermaid 图。当需要了解 WPS 内部模块的架构、类定义、依赖关系、代码路径，或搜索特定功能/类/API 在哪个模块中实现时使用本 skill。
---

# WPS 内部代码 Wiki 查询

查询 WPS Office 内部代码 Wiki（`http://10.160.21.87:28765/`），获取 1011 个 C++ 模块的架构文档、核心类、依赖关系和 Mermaid 图。当需要了解 WPS 内部模块的架构、类定义、依赖关系、代码路径，或搜索特定功能/类/API 在哪个模块中实现时使用本 skill。

## Wiki 架构概览

### 站点结构

```
http://10.160.21.87:28765/
├── 主页                     → 模块列表（1011 个），支持按 bundle/domain/名称筛选
├── modules/{name}/
│   ├── README.md            → 模块定位、分层架构、子文档索引（可直接访问）
│   ├── overview.md          → 完整架构总览（可直接访问）
│   ├── core-classes.md      → 核心类速查卡（可直接访问）
│   ├── deps-analysis.md     → 依赖分析（可直接访问）
│   ├── diagrams.md          → Mermaid 架构图集（可直接访问）
│   ├── full-docs-viewer.html → 包含所有文档的交互式浏览器
│   └── architecture-viewer.html → 架构专用浏览器
└── (无后端搜索 API，纯静态站)
```

### 文档访问方式

| 文档类型 | URL 模式 | 可直接 GET? |
|----------|----------|-------------|
| README | `modules/{name}/README.md` | Yes |
| 架构总览 | `modules/{name}/overview.md` | Yes |
| 核心类 | `modules/{name}/core-classes.md` | Yes |
| 依赖分析 | `modules/{name}/deps-analysis.md` | Yes |
| 架构图 | `modules/{name}/diagrams.md` | Yes |
| architecture-overview.md | 仅在 `full-docs-viewer.html` 内 | No (需解析 viewer) |
| module-details/Pxx-*.md | 仅在 `full-docs-viewer.html` 内 | No (需解析 viewer) |

### Viewer HTML 内部结构

`full-docs-viewer.html` 包含一个 `<script>` 标签，内容为 JSON 对象，key 是文件名，value 是 **base64 编码的 Markdown**：

```json
{
  "architecture-overview.md": "base64...",
  "module-details/P1-xxx.md": "base64...",
  "core-classes.md": "base64...",
  ...
}
```

### 模块元数据字段

每个模块在主页 `var MODULES` 数组中包含：

| 字段 | 说明 | 示例 |
|------|------|------|
| `name` | 模块名（用于 URL） | `wpscore` |
| `bundle` | 所属 bundle | `core_bundle` |
| `path` | 代码路径 | `core_bundle/office/wps/wpscore` |
| `date` | 扫描日期 | `2026-05-23` |
| `mode` | 扫描模式（全部为 deep） | `deep` |
| `dependents` | 被依赖数 | `92` |
| `domains` | 功能域标签 | `["core"]` |
| `has_viewer` | 有交互式文档 | `true` |
| `has_arch` | 有架构图 | `true` |

### Bundle 分布（11 个）

| Bundle | 模块数 | 说明 |
|--------|--------|------|
| `plugin_bundle` | 643 | 插件类模块 |
| `core_bundle` | 92 | 核心引擎（wpscore、kso框架等） |
| `shell_bundle` | 85 | Shell/UI 层 |
| `plugin_support_bundle` | 69 | 插件支持库 |
| `misc_bundle` | 54 | 杂项 |
| `api_bundle` | 25 | JSAPI/COM API 层 |
| `unknown` | 27 | 未分类 |
| `master_kso_v12` | 9 | 主干特有 |
| `foundation_bundle` | 5 | 基础框架 |

### Domain 分布（15 个）

`plugin`(756), `core`(105), `cloud`(62), `shell`(55), `misc`(38), `api`(25), `ai`(22), `network`(21), `security`(13), `foundation`(10), `plugin-support`(9), `pdf`(7), `test`(6), `account`(3), `photo`(2)

## 高频查询场景

### 场景 1: 了解某模块架构

```bash
python wiki_tool.py arch wpscore        # 架构总览
python wiki_tool.py classes wpscore     # 核心类列表
python wiki_tool.py diagrams wpscore    # Mermaid 图
python wiki_tool.py deps wpscore        # 依赖关系
```

### 场景 2: 查找功能在哪个模块

```bash
python wiki_tool.py list --query "document"     # 按名称/路径搜索
python wiki_tool.py list --domain core          # 按功能域筛选
python wiki_tool.py search "ActiveDocument"     # 全文搜索（跨模块，较慢）
python wiki_tool.py search "Activate" --module wpscore  # 模块内搜索（快）
```

### 场景 3: 了解 JSAPI 调用链

```bash
python wiki_tool.py arch jsapihttpserver   # HTTP 网关架构
python wiki_tool.py arch jsapisubserver    # 子服务器执行逻辑
python wiki_tool.py arch jswpsapi          # WPS 文字 API 绑定层
python wiki_tool.py arch jsapiservice      # JSAPI 核心服务
```

### 场景 4: 深入某个子模块的详细文档

```bash
python wiki_tool.py read wpscore                                # 列出所有可用文档
python wiki_tool.py read wpscore architecture-overview.md       # 读取架构总览
python wiki_tool.py read wpscore module-details/P1-service-framework-root-1.md  # 读取分区精读
```

## 关键模块速查

### 文档核心引擎

| 模块 | 职责 |
|------|------|
| `wpscore` | WPS 文字核心引擎（COM/VBA 对象模型、编辑语义、IO） |
| `wpsmain` | WPS 主进程入口 |
| `wpsdata` | 文档数据模型 |
| `wpsio` | 文档 IO/Filter |
| `wpslayout` | 排版引擎 |

### JSAPI 调用链

| 模块 | 职责 |
|------|------|
| `jsapihttpserver` | HTTP/WebSocket 网关（Named Pipe / TCP） |
| `jsapisubserver` | 子服务器进程（路由、执行、WebNotify） |
| `jsapiservice` | JSAPI 核心服务（V8 引擎管理、扩展 API） |
| `jswpsapi` | WPS 文字 JSAPI 绑定（1552 文件） |
| `jsetapi` | ET 表格 JSAPI 绑定 |
| `jswppapi` | WPP 演示 JSAPI 绑定 |
| `v8proxy` | V8 引擎代理层 |
| `ksojscore` | JS 核心运行时 |

### 协同 / 在线

| 模块 | 职责 |
|------|------|
| `CoworkExecutor` | 协同命令执行器 |
| `kwpscowork` | WPS 协同核心 |
| `kwpslive` | WPS Live 在线编辑 |

### 框架 / 基础

| 模块 | 职责 |
|------|------|
| `ksomixd` | KSO 混合框架 |
| `ksolite` | KSO 精简框架 |
| `krt` | KSO 运行时 |
| `kpluginmgr_std_mt` | 插件管理器 |

## 工具使用方法

工具脚本位于: `scripts/wiki_tool.py`

### 命令列表

| 命令 | 说明 | 示例 |
|------|------|------|
| `list` | 列出/搜索模块 | `list --bundle core_bundle` |
| `info` | 模块 README | `info wpscore` |
| `read` | 读取指定文档 | `read wpscore architecture-overview.md` |
| `search` | 全文搜索 | `search "KWpsDocument" --module wpscore` |
| `classes` | 核心类速查 | `classes jswpsapi` |
| `deps` | 依赖分析 | `deps jsapihttpserver` |
| `arch` | 架构总览 | `arch jsapisubserver` |
| `diagrams` | 架构图集 | `diagrams wpscore` |

### 环境配置

```bash
# 默认 Wiki 地址（内网）
set WPS_WIKI_BASE=http://10.160.21.87:28765/

# 运行
python <skill_path>/scripts/wiki_tool.py <command> [args...]
```

### 执行方式

由于 Wiki 位于内网 (`10.160.21.87`)，无法通过 WebFetch 工具直接访问。必须通过 Shell 工具在本地执行 Python 脚本：

```bash
python "C:\Users\Administrator\.cursor\skills\wps-code-wiki\scripts\wiki_tool.py" <command> [args...]
```

### 搜索策略建议

1. **定位模块**: 先用 `list --query KEYWORD` 按名称/路径模糊搜索
2. **了解概况**: 用 `info MODULE` 或 `arch MODULE` 获取架构总览
3. **深入细节**: 用 `read MODULE` 列出所有子文档，然后 `read MODULE DOC_NAME` 阅读
4. **查找实现**: 用 `search KEYWORD --module MODULE` 在指定模块内全文搜索
5. **跨模块搜索**: 用 `search KEYWORD` 全局搜索（会遍历 README，较慢）

### 注意事项

- 全局搜索 (`search` 不带 `--module`) 会逐个请求模块 README，网络请求多，建议限制搜索范围
- `module-details/Pxx-*.md` 是大模块的分区精读文档，数量可达 50+ 个
- Mermaid 图在 `diagrams.md` 中以代码块形式存储，可直接复制使用
- 所有文档为 AI 生成的代码分析，扫描日期为 2026-05-23 前后
