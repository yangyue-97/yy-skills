---
name: delper-report
description: >-
  通过 delper-vibe (vibe-template) MCP 创建、预览、上传、执行数据看板/报告模板。模板为 YAML frontmatter + Jinja2 HTML，
  datasources 声明数据源（MCP 服务、HTTP 接口、数据库查询），支持 delper-dashboard 指标、delper-datamap 数据地图、
  delper-ams OLAP 事件分析、delper-ks KS 报表、任意 HTTP API、MYSQL 等数据库。
  当用户提到「生成报告/模板/周报」「创建/上传看板或/模板/周报」「预览/模板/周报」「触发/模板/周报执行」「查看执行记录」「定时生成报告/看板」「delper vibe」「数据看板」「定时报表」「HTTP/数据库看板/报告」等诉求时均可触发本技能，无论是做报告还是数据看板场景。
  Use when creating, previewing, uploading, triggering, or managing vibe-template HTML report/dashboard templates.

version: 1.0.10
---

# Delper Vibe (Vibe template) — 数据看板/报告模板引擎

通过 **delper-vibe** MCP 服务创建数据看板与报告的 HTML 模板，模板可绑定多种数据源（MCP 服务、HTTP 接口、数据库），按计划自动执行并生成可分享页面。

## 何时使用

- 用户说「生成看板模板」「做一个数据报告模板」「创建 vibe template」「上传模板」「预览模板」「触发执行」「查看执行记录」等。
- 用户需要**定时生成**数据看板 / 报告 HTML 页面，并希望绑定 delper 指标、数据地图、OLAP 事件分析、KingSight 报表等数据源。
- 用户需要从**HTTP 接口**拉取数据或从**数据库**查询数据，并定时生成看板/报告。
- 用户已有模板内容（YAML frontmatter + HTML）需要上传、预览或管理。

## 与其他 Skill 的边界

| 场景 | 使用本 Skill | 使用其他 Skill |
|------|-------------|---------------|
| 创建可定时执行的 HTML 看板模板 | **是** | — |
| 单次查数并返回表格/文本 | — | **delper-mcp-query**（看板指标；与 `delper-c`、`delper-bg` 等价，业务上仅需其一）/ `delper-olap`（事件分析） |
| 单次查数后生成 HTML 并上传短链 | — | **delper-mcp-query**（`ks3_short_link_upload_file`；与 `delper-c`、`delper-bg` 等价）或 `html-file-upload` |
| 查库表元数据（不生成模板） | — | `delper-mcp-datamap` |
| 手动上传一个已有 HTML 文件到托管 | — | `html-file-upload` |

**关键区分**：本 Skill 适用于用户需要**模板化、可复用、可定时执行**的数据看板场景；单次查数生成一次性报告则走对应数据 Skill + 短链上传。

**看板查数 Skill 等价说明**：`delper-mcp-query`、`delper-c`、`delper-bg` 面向同一套 delper-dashboard 看板/指标 MCP 能力（chartConfig、指标检索、短链上传等），文档与 reference 以 **delper-mcp-query** 为准；环境中已安装其中任意一个即可，不必重复配置多个。

## 总原则

下列原则按优先级排列。**澄清未获用户明确确认前，除澄清本身所需的元数据/指标检索外，不得执行鉴权注入、编写模板、上传、触发执行等任何后续步骤。**

1. **★ 先澄清再动手（最高执行优先级）**：接到看板创建/更新诉求后，**必须先完成需求澄清**并输出「需求澄清确认单」（见标准工作流 Step 1 模板）。**用户未明确回复「确认」「可以」「没问题」等肯定反馈前**，禁止编写/上传模板、禁止 `upload_template` / `update_template`、禁止 `trigger_template`、禁止配置调度。澄清阶段**允许且应当**通过 **delper-dashboard** / **delper-ks** / **delper-ams** MCP 调用 `query_indicator_metadata`、`query_dimension_metadata`、`searchForms`、`search_metadata` 等检索工具辅助消歧——但这**不等于**可以开始编写模板。

2. **模板优先**：凡是“可复用、可迭代、可定时”的报告/看板诉求，优先落到模板能力（upload/update/trigger/version）；**须在澄清确认后执行**。

3. **单次查数不强绑模板**：仅需一次性查数与导出时，转交 `delper-mcp-query` / `delper-olap` / `html-file-upload`

4. **先鉴权后编排**：澄清确认后，优先调用 `resolve_api_key_uid` 补齐基础身份，再在 `mcp.json` 存在时补充其余 headers，完成 datasource headers/env 注入。

5. **先 mock 预览再触发**：模板内容修改后，优先 `preview_template_mock` 验证结构，再 `trigger_template` 跑真实数据；**须在澄清确认且完成编写后执行**。

6. **运行态只做执行**：模板执行/渲染阶段不做指标元数据补充；元数据补充仅发生在模板生成对话阶段

7. **敏感信息仅走 env**：禁止把 API Key/Cookie/token 硬编码进模板正文，统一通过 `env` + `env_values_json`

8. **★ 禁止在 thinking 中写完整模板 / mock 数据 / Jinja2 内容**：模板正文（YAML frontmatter + Jinja2 HTML）、各 datasource 的完整 `mock` 数据块、Jinja2 循环/条件渲染逻辑等结构化内容较长，**严禁**在思考过程（thinking）中起草、展开或输出这些完整内容，否则模型会长时间持续思考甚至超时。thinking 中只允许讨论**简短的设计决策**（如模板分几个 datasource、每个用什么指标、字段映射关系、大致布局），**不得**输出可被直接复用的完整模板文本、完整 mock JSON 或完整 Jinja2 片段。必须先使用 `write` 工具将模板内容写入本地文件（如 `templates/xxx.html`），再执行后续的 preview / upload / update 等操作。

9. **★ 控制思考深度，分步迭代**：澄清确认后编写模板时，建议使用**较低的 reasoning_effort**，避免对整个模板做一次性深度推理。采用**分步迭代**策略：先 `write` 写入骨架（frontmatter + datasource 声明 + 基础 HTML 框架）→ 再逐步 `edit` 补充各 datasource 的 mock、response_mapping、HTML 渲染逻辑、样式。每步只聚焦一个局部，不贪多。

10. **数字与日期格式化规范**：数字展示必须用 `numfmt` 过滤器；动态日期参数写在 YAML datasource 配置的 `$[...]` 日期变量中，**禁止**在 Jinja2 的 `{% %}` / `{{ }}` 中使用日期变量（详见「模板日期变量」章节）。

## MCP 工具速查（delper-vibe）

### 模板生命周期

| 工具 | 用途 | 必填参数 | 可选参数 |
|------|------|----------|----------|
| `upload_template` | 上传模板内容并创建任务 | `content` | `owner_id`(可选，管理员代查/代管时传), `env_values_json`, `trigger_alert_config`(手动/定时双方案 JSON 对象), `password`, `expire_at`（`None`/不传时仅在创建场景自动生成 8 位复杂密码，有效期默认永久有效；显式传 `expire_at` 可设置短链有效期；显式传空字符串表示不设置密码或有效期；创建返回会带 `access_password` 与 `expire_at`） |
| `update_template` | 更新已有模板的内容、环境变量、调度与告警配置 | `template_id` | `owner_id`(可选，管理员代查/代管时传), `content`, `env_values_json`, `create_version`(默认true), `version_remark`, `comment`(兼容别名), `password`, `expire_at`, `cron`, `timezone`, `paused`, `max_attempts`, `retry_interval_seconds`, `trigger_alert_config` |
| `resolve_api_key_uid` | 解析当前登录态可用的 `apiKey` 与 `uid`（优先用于 env 补全） | — | `uid`(可选，平台 token 场景可显式传入) |
| `search_templates` | 搜索用户模板列表（关键词模糊 / ID 精确） | — | `owner_id`(可选，管理员代查/代管时传), `keyword`, `template_id` |
| `get_template_detail` | 获取模板详情（含完整模板内容与 env_values） | `template_id` | `owner_id`(可选，管理员代查/代管时传), `template_version_id`(按指定版本读取) |
| `trigger_template` | 手动触发模板执行 | `template_id` | `owner_id`(可选，管理员代查/代管时传), `template_version_id`(一次性执行指定版本), `bypass_cache`(本次全部数据源不走缓存), `refresh_datasource_ids`(逗号分隔，仅这些数据源强制刷新，其余仍走未过期缓存) |
| `list_template_executions` | 查询模板执行记录 | `template_id` | `owner_id`(可选，管理员代查/代管时传) |
| `list_template_versions` | 查询模板全部版本（含当前生效版本） | `template_id` | `owner_id`(可选，管理员代查/代管时传) |
| `switch_template_version` | 将模板切换到指定版本并生效 | `template_id`, `version_no` | `owner_id`(可选，管理员代查/代管时传) |
| `send_template_image_alert` | 手动发送截图告警（不触发重渲染） | `template_id`, `webhooks` | `owner_id`(可选，管理员代查/代管时传), `trigger_source`(`manual`/`scheduled`) |

### 预览

| 工具 | 用途 | 必填参数 | 可选参数 |
|------|------|----------|----------|
| `preview_template_mock` | 统一 mock 预览（未保存模板/已保存模板） | 二选一：`content` 或 `template_id` | `owner_id`(可选，管理员代查/代管时传), `mock_data_json`, `template_version_id`(按指定版本预览) |

预览工具返回的是**完整 HTML 内容**，需要获取预览工具的返回html内容保存到本地文件并在浏览器中打开，不要重新生成一份臆造的预览html！
- 预览未保存模板：传 `content`（可选 `mock_data_json`）。
- 预览已保存模板：传 `template_id`（可选 `owner_id`、`template_version_id`）。
- `mock_data_json` 格式为 `{"datasource_id": {...mock 数据...}}`，可覆盖模板中定义的 mock；若模板中每个 datasource 已定义 `mock` 字段，则可传空 `{}`。

### 公共参数说明

- **`owner_id`**：模板归属标识，通常为用户 ID。默认可不传，后端按鉴权身份收敛；管理员代查/代管时可显式传入覆盖。`uid_123` / `uid-123` 会被归一化为 `123`。
- **`env_values_json`**（可选）：JSON 字符串，覆盖模板 `env` 中的环境变量，如 `{"DASHBOARD_API_KEY":"xxx","DASHBOARD_COOKIE":"yyy"}`。
- **`template_id`**：模板唯一标识，由 `upload_template` 创建后返回，或通过 `search_templates` 查询获取。
- **`template_version_id`**（可选）：模板版本 ID。用于 `get_template_detail`、`trigger_template`、`preview_template_mock`（已保存模板模式）在不切换当前生效版本的前提下读取/执行/预览指定版本。
- **`webhooks`**（用于 `send_template_image_alert`）：逗号分隔 webhook 列表；可用临时值，不会覆盖已保存告警配置。
- **权限边界**：非管理员用户只能访问自己的模板。即使传入其他人的 `owner_id`，后端也会按当前登录用户收敛权限；仅管理员可通过 `owner_id` 做代查/代管。

### 手动发送截图告警

- 适用场景：用户只想把当前短链页面截图推送到 webhook，不想重新触发模板渲染。
- 工具调用：`send_template_image_alert(template_id, webhooks, owner_id?, trigger_source?)`。
- 前置条件：模板必须已有短链（至少成功渲染过一次），且 `webhooks` 非空。
- 常见报错：`请先配置 webhook`、`当前模板暂无短链`、`截图发送失败，请稍后重试`。

### 版本字段约定（重要）

- `list_template_versions` 的 `items` 当前仅对外返回 `version_no`（以及 `is_active` 等展示字段），**不返回** `version_id`。
- 版本切换工具 `switch_template_version` 已按 `version_no` 切换（内部会映射到真实 `version_id`）。
- 读取/执行指定版本（如 `get_template_detail`、`trigger_template`、`preview_template_mock`）仍使用 `template_version_id`。

## 模板文件结构

模板为单个 `.html` 文件，由两部分组成：

```
---
(YAML frontmatter: manifest + datasources + actions + env)
---
(Jinja2 HTML: 使用 datasource id 引用数据)
```

### YAML Frontmatter 字段

```yaml
manifest:
  version: "1.0"
  name: "模板名称"
  description: "模板描述"

datasources:          # 数据源列表，每个数据源独立拉数
  # ── type: mcp（MCP 工具调用）──
  - id: trend         # Jinja2 中通过 {{ trend.rows }} 引用
    type: mcp         # mcp / http / db
    config:
      on_error: "fail_template"                  # 可选：fail_template(默认，失败即终止渲染) / continue_with_empty(失败返回空并继续)
      url: "http://delper-api.wps.cn/service/dashboard/api/v1/mcp"
      headers:
        X-Api-Key: "{{ env.DASHBOARD_API_KEY }}"
        Cookie: "{{ env.DASHBOARD_COOKIE }}"
      tool_name: "query_chart_table_data"   # MCP 工具名
      tool_arguments:                        # 工具参数
        chartConfig: |-
          { ... chartConfig JSON ... }
    response_mapping:  # 响应映射
      rows: { path: "$.data.data.data.records", transform: "raw" }
    mock:              # mock 数据，用于 preview_template_mock 预览
      rows:
        - { metric_time: "2026-05-01", some_metric: 12345 }

  # ── type: http（HTTP 接口调用）──
  - id: weather
    type: http
    config:
      on_error: "continue_with_empty"                        # 可选：数据源失败时返回空并继续渲染
      url: "https://api.open-meteo.com/v1/forecast"   # 请求 URL（必填）
      method: "GET"                                     # HTTP 方法（可选，默认 GET）
      headers:                                          # 请求头（可选）
        Authorization: "Bearer {{ env.API_TOKEN }}"
      params:                                           # URL 查询参数（可选，GET 场景常用）
        latitude: 39.9
        longitude: 116.4
        current: "temperature_2m,wind_speed_10m"
      timeout_seconds: 10                               # 超时秒数（可选）
    response_mapping:
      temp: { path: "$.current.temperature_2m", transform: "number" }
      wind: { path: "$.current.wind_speed_10m", transform: "number" }
    mock:
      temp: 25.3
      wind: 12.1

  # ── type: http（POST 请求示例）──
  - id: api_data
    type: http
    config:
      on_error: "fail_template"                              # 可选；默认 fail_template
      url: "http://127.0.0.1:8787/api/query"
      method: "POST"
      headers:
        Content-Type: "application/json"
      body:                                             # 请求体（可选，POST 场景使用）
        projectId: 1
        queryName: "示例查询"
      timeout_seconds: 30
    response_mapping:
      rows: { path: "$.data.rows", transform: "raw" }
    mock:
      rows:
        - { name: "示例", value: 100 }

  # ── type: ai（AI 数据总结）──
  - id: ai_summary
    type: ai
    config:
      on_error: "fail_template"                   # 可选：通用失败策略（默认 fail_template）
      prompt: |                              # 必填：创建模板时预先生成的总结 Prompt
        你是资深 BI 分析师。请基于 context 中的 JSON 数据生成简体中文 HTML 总结...
      source_ids:                           # 必填：待总结的数据源对象列表（须排在 ai 之前）
        - id: trend
          desc: "近7日活跃用户趋势（用户说明；可在模板对话生成阶段补充 metadata）"
        - id: metrics
          desc: ""
      provider: deepseek                      # 模型提供方
      model: deepseek-v4-flash               # 模型名称
      timeout_seconds: 300                  # HTTP 超时（可选）
      headers:                              # 鉴权（与 dashboard 接口一致）
        Cookie: "{{ env.DASHBOARD_COOKIE }}"
      base_llm_arguments:                   # 可选，透传 LLM 参数
        temperature: 0.2
        max_tokens: 2048
      retry_strategy:                       # 可选
        retry_count: 1
        timeout: 300
        on_error: continue_with_error       # 可选：continue_with_error(失败继续，默认) / fail_datasource(失败中断)
    response_mapping:
      summary: { path: "$.summary", transform: "raw" }
    mock:
      summary: "<p>预览用 mock 总结</p>"

  # ── type: db（数据库查询）──
  - id: metrics
    type: db
    config:
      on_error: "fail_template"                          # 可选；默认 fail_template
      driver: sqlite                                    # 数据库驱动（必填）
      database: "data/demo.db"                          # 数据库路径/连接串（必填）
      query: "SELECT name, val FROM metrics LIMIT 10"   # SQL 查询（必填）
    response_mapping:
      metric_name: { path: "$.rows.0.name", transform: "string" }
      metric_value: { path: "$.rows.0.val", transform: "number" }
    mock:
      metric_name: "DAU"
      metric_value: 12345

actions:
  on_complete:
    - type: save
      config:
        public: true          # 执行完成后保存并公开

env:                          # 环境变量占位，上传时通过 env_values_json 覆盖
  DASHBOARD_API_KEY: ""
  DASHBOARD_COOKIE: ""
```

### Jinja2 HTML 部分

- 通过 `{{ datasource_id.field }}` 引用数据源返回值。
- 支持 Jinja2 完整语法：`{% for %}`, `{% if %}`, `{% set %}`, `{% macro %}`, 过滤器等。
- **日期变量 `$[...]` 禁止用于本部分**：不得出现在 `{% set %}`、`{% if %}`、`{{ }}` 或 `head` / `tail` / `numfmt` 过滤器中；动态日期请写在 YAML frontmatter 的 datasource 配置里（见「模板日期变量」章节）。
- 内置变量 `{{ _generated_at }}` 为生成时间戳。
- `response_mapping` 的 `rows` 映射到数组时，用 `{% for row in trend.rows %}` 遍历。
- `response_mapping` 映射到标量时，用 `{{ summary.value }}` 直接引用。
- 请注意生成的模板中的运算逻辑符合Jinja2以及python的类型，不会产生类型冲突如用str 除以 int

> **⚠️ AI 总结 HTML 必须用 `| safe` 过滤器（高频踩坑）**
>
> 模板引擎使用 `SandboxedEnvironment(autoescape=True)` 渲染，**默认会对所有 `{{ }}` 变量做 HTML 转义**。AI 数据源（`type: ai`）返回的是 HTML 片段（如 `<p><strong>...</strong></p>`），若直接输出会被转义成页面上可见的 `<p>`、`<ul>` 等标签文字，而非渲染为加粗、列表等样式。
>
> ```jinja2
> {# ❌ 错误 — 标签会原样显示在页面上 #}
> {{ ai_summary.summary }}
>
> {# ✅ 正确 — 按 HTML 片段渲染 #}
> {% if ai_summary and ai_summary.summary %}
>   {{ ai_summary.summary | safe }}
> {% else %}
>   <p>AI 总结暂不可用。</p>
> {% endif %}
> ```
>
> **规则**：凡展示 `type: ai` 数据源的 HTML 字段（通常为 `summary`），**必须**加 `| safe`；`mock.summary` 预览时同样适用。仅对可信的 AI 服务输出使用 `| safe`，勿对用户可控输入滥用。

> **⚠️ Jinja2 嵌入 JavaScript 数据：`| tojson` 与 `or` 的运算符优先级（高频踩坑）**
>
> 在 `<script>` 内用 Jinja2 生成 ECharts / Chart.js 等图表数据时，**日期、维度名等字符串字段必须用 `| tojson` 输出**，否则 `2026-07-03` 会被 JavaScript 解析为减法 `2026 - 7 - 3 = 2016`，时间轴 X 轴会显示 `2010~2016` 等错误数字。
>
> **根因**：Jinja2 中 **`|` 过滤器优先级高于 `or`**，下列写法会被错误解析：
>
> ```jinja2
> {# ❌ 错误 — tojson 只作用在空字符串 '' 上 #}
> date: {{ row.metric_time__day or row.metric_time or row.metric_time__day__format or '' | tojson }},
> {# 实际解析为：row.metric_time__day or ... or ('' | tojson) #}
> {# 当 metric_time__day = "2026-07-03" 时，渲染为：date: 2026-07-03, （无引号，JS 当减法） #}
> ```
>
> **修复**：把整个 `or` fallback 链用括号包起来，再应用 `| tojson`：
>
> ```jinja2
> {# ✅ 正确 — 整个表达式经 tojson 序列化为带引号的 JS 字符串 #}
> date: {{ (row.metric_time__day or row.metric_time or row.metric_time__day__format or '') | tojson }},
> {# 渲染为：date: "2026-07-03", #}
> ```

### 内置自定义过滤器

| 过滤器 | 用法 | 说明 |
|--------|------|------|
| `head` | `{{ list \| head(10) }}` | 取前 N 个元素（默认 10） |
| `tail` | `{{ list \| tail(5) }}` | 跳过前 N 个元素取剩余 |
| `numfmt` | `{{ value \| numfmt }}` | 数字格式化，默认千分位整数 `:,.0f` |

**`numfmt` 过滤器详细用法**：

```jinja2
{{ 1385090 | numfmt }}              → 1,385,090      （默认 :,.0f）
{{ 1385.5 | numfmt(":,.1f") }}      → 1,385.5        （千分位+1位小数）
{{ 0.856 | numfmt(":.1f") }}        → 0.9            （无千分位+1位小数）
{{ value / 10000 | numfmt(":,.2f") }} → 138.51        （运算后格式化）
```

> **⚠️ 严禁使用 `str.format()` 方法**
>
> 模板使用 Jinja2 `SandboxedEnvironment` 渲染，**Jinja2 3.1+ 的沙箱明确禁止调用 `str.format()` 和 `str.format_map()` 方法**（防止沙箱逃逸攻击）。以下写法会导致 **400 渲染失败**：
>
> ```jinja2
> {# ❌ 错误 — 调用 str.format() 方法，SandboxedEnvironment 会抛出 SecurityError #}
> {{ "{:,.0f}".format(value) }}
> {{ "{:.1f}".format(pct) }}
>
> {# ✅ 正确 — 使用 numfmt 过滤器 #}
> {{ value | numfmt }}
> {{ pct | numfmt(":.1f") }}
>
> {# ✅ 正确 — Jinja2 内置 format 过滤器（%-style，无千分位） #}
> {{ "%.2f" | format(pct) }}
> ```
>
> **规则**：需要千分位用 `| numfmt`；不需要千分位可用 `| numfmt` 或 Jinja2 内置 `| format`（%-style）。**绝对不要写 `"...".format(...)`**。

## 可绑定的数据源

模板支持四种 datasource type：`mcp`（MCP 工具调用）、`http`（HTTP 接口请求）、`db`（数据库查询）、`ai`（AI 数据总结）。**每个 datasource 是一次独立的数据拉取**；`ai` 类型须放在其 `source_ids` 引用的数据源之后，用于将 MCP/HTTP/DB 等结果拼装为 context 并调用 大语言模型生成总结。

所有 datasource 都支持通用可选项 `config.on_error`：
- `fail_template`（默认）：当前数据源报错后，模板执行失败（保持原逻辑）。
- `continue_with_empty`：当前数据源报错后，返回空对象 `{}` 并继续后续数据源与模板渲染。
- 非法值会在模板解析阶段报错（仅支持上述两个值）。

## 数据源缓存（渲染拉数缓存）

模板渲染拉取数据时支持一层 **缓存**，按「模板 + 数据源」粒度缓存拉取结果，降低重复拉数开销。

- **开关与有效期**：每个模板可配置缓存开关与TTL，**默认开启、默认 4 小时**。通过 `PUT /v1/templates/{template_id}/cache-config`（`{"enabled": bool, "ttl_seconds": int}`）配置；`GET /v1/templates/{template_id}` 的返回中包含 `cache_config`。
- **命中条件**：缓存存在、config 未变、且未超过 TTL → 直接复用，不再实时拉取。否则实时拉取并回写缓存。
- **粒度独立**：某次渲染成功拉取的前若干个数据源会各自写入缓存，下次渲染这些数据源即可命中缓存。
- **仅缓存成功且非空结果**：失败或空结果不写缓存。
- **AI 总结类型（`type: ai`）数据源永远不走缓存**：每次都实时生成，并读取上游数据源（可能来自缓存）的结果。
- **按对话指定刷新**：触发时可通过 `refresh_datasource_ids` 仅强制刷新指定数据源（其余未过期数据源继续走缓存）；或用 `bypass_cache=true` 让本次全部数据源都不走缓存。定时调度默认走缓存。

### 1. delper-dashboard（指标平台）

**URL**: `http://delper-api.wps.cn/service/dashboard/api/v1/mcp`

| tool_name | 用途 | chartConfig 要点 |
|-----------|------|-----------------|
| `query_chart_table_data` | 同步查指标表格数据 | `metrics`, `dimensions`, `periods`, `page` 等 |
| `create_chart_job` | 异步提交大查询 | 同上，大数据量场景 |
| `query_chart_job_result` | 轮询异步任务结果 | 需传入 jobId |
| `query_indicator_metadata` | 查指标元数据 | `keyword` / `metricName` |
| `query_dimension_metadata` | 查维度元数据 | `metricNames`（必填） |

**chartConfig 核心字段**：`projectId`(1=国内/2=海外), `metrics`(指标英文名数组), `dimensions`(维度数组), `periods`(时间配置), `page`(分页), `ordersConfig`(排序), `filtersConfig`(过滤), `dimensionsConfig`(时间聚合)。

**response_mapping 常用路径**：`$.data.data.data.records`（记录数组）, `$.data.data.data.columns`（列定义）。

- delper指标mcp返回结构中，`metric_time` 列的 **key 会随 `periods` / `dimensionsConfig` 的 `timeUnit` 变化**（如日：`metric_time__day` / `metric_time__day__format`，月：`metric_time__month` / `metric_time__month__format`，年：`metric_time__year`）。**禁止硬编码单个字段名**，须用 fallback 链兼容（见下方「metric_time 字段防御式兼容」）。

- delper指标mcp请求结构示例（近 7 天）

```
{"projectId":1,"page":{"limit":50,"offset":0},"dimensions":["metric_time","YOUR_DIM_2"],"metrics":["YOUR_METRIC_1"],"chartType":"ai_table","source":"dataAsker","filtersConfig":{"YOUR_FILTER_DIM":[{"condition":"eq","value":["筛选值1"]}]},"periods":[{"type":"custom","timeUnit":"day","periodType":2,"dateConfigs":[{"timeUnit":"day","offset":7,"limitMinPeriod":false,"timeType":0},{"timeUnit":"day","offset":1,"limitMinPeriod":false,"timeType":0}]}],"option":{"refreshCache":false,"queryType":"hybrid"}}
```

#### 常见时间范围配置（chartConfig periods）

编写 delper-dashboard 数据源时，**periods 格式须与 delper-c Skill 第四节一致**（禁止自创简化写法）。**禁止在 thinking 中手算天数 offset** 凑 YTD / MTD / QTD 日历边界——优先用下方 **`timeUnit` + `periodType` + `offset`** 相对时间范式，**累加值场景禁止写死起止 `timestamp`**。

**periodType 仅两个合法值**：

| periodType | 含义 | 适用场景 |
|------------|------|----------|
| **1** | 单日绝对锚定 | 昨日快照、`_30d` 等快照类指标取最新一天 |
| **2** | 连续时间区间 | 近 N 天趋势、**YTD/MTD/QTD 累加值**、按月/按周趋势 |

**`dimensions` 与 `metric_time`（硬约束，对齐 delper-c）**：

| 用户意图 | `dimensions` | 原因 |
|----------|--------------|------|
| **总额 / 汇总 / 累计 / YTD / MTD / QTD** | **禁止**含 `metric_time`（仅放业务维度如 `dim_platform`，或无维度 `[]`） | 含 `metric_time` 会按天拆分返回，再本地求和会与平台区间累加结果不一致，且 `periodType: 1` 时往往只命中区间首日 |
| **趋势 / 按天 / 按月 / 按周展示** | **必须**含 `metric_time`；按月/周/年二次聚合时加 `dimensionsConfig` | 需要多行时间序列 |

**关键原则**：

1. **YTD / MTD / QTD 等日历累加值**：`periodType: 2` + `periods[0].timeUnit: "day"` + `dateConfigs` 两条——**首条**须加 **`offsetType: "begin"`**（`timeUnit` 分别为 `year` / `month` / `quarter` + `offset: 0`），**次条**锚定昨天（`timeUnit: "day"` + `offset: 1` + `offsetType: "none"`），**`dimensions` 不含 `metric_time`**。
2. **仅「近 N 天」滚动窗口**：`timeUnit: "day"` + `periodType: 2` + `offset: N → 1`，`dimensions` 含 `metric_time`。
3. **按月/按周趋势**：`periodType: 2` + `dimensions` 含 `metric_time` + `dimensionsConfig`；时间范围用相对 `timeUnit`/`offset`，**禁止**为日历边界手算或写死 `timestamp`。
4. **`periodType: 1` 仅用于单日快照**（昨日、`_30d` 取最新日），**不用于** YTD/MTD/QTD 区间累加。

| 业务场景 | 含义 | dimensions | 推荐写法 |
|---------|------|------------|---------|
| 近 7 天（按日趋势） | T-7 ~ T-1 | 含 `metric_time` | A. `day` + `periodType: 2` + `offset: 7→1` |
| 昨日汇总（单日） | 仅昨天 | 可选 `metric_time` | B. `day` + `periodType: 1` + `offset: 1` |
| **YTD 累加值** | 今年年初 ~ 昨天 | **不含** `metric_time` | C. `day` + `periodType: 2` + 首条 `year`/`offsetType:begin` → 次条 `day/offset:1` |
| **MTD 累加值** | 当月初 ~ 昨天 | **不含** `metric_time` | D. `day` + `periodType: 2` + 首条 `month`/`offsetType:begin` → 次条 `day/offset:1` |
| **QTD 累加值** | 当季度初 ~ 昨天 | **不含** `metric_time` | E. `day` + `periodType: 2` + 首条 `quarter`/`offsetType:begin` → 次条 `day/offset:1` |
| **当年按月趋势** | 当年各月折线/柱图 | 含 `metric_time` + `dimensionsConfig` | F. `year` + `periodType: 2` + `offset: 0→1` + 按月聚合 |
| **近 12 月按月趋势** | 滚动 12 个自然月 | 含 `metric_time` + `dimensionsConfig` | G. `month` + `periodType: 2` + `offset: 11→0` + 按月聚合 |

**A. 近 7 天（按日趋势）**

```json
"dimensions": ["metric_time"],
"periods": [{
  "type": "custom",
  "timeUnit": "day",
  "periodType": 2,
  "dateConfigs": [
    { "timeUnit": "day", "offset": 7, "limitMinPeriod": false, "timeType": 0 },
    { "timeUnit": "day", "offset": 1, "limitMinPeriod": false, "timeType": 0 }
  ]
}]
```

**B. 昨日（单日快照）**

```json
"periods": [{
  "type": "custom",
  "timeUnit": "day",
  "periodType": 1,
  "dateConfigs": [
    { "timeUnit": "day", "offset": 1, "limitMinPeriod": false, "timeType": 0 }
  ]
}]
```

**C. YTD 累加值（今年年初至昨天）— 推荐**

```json
{
  "projectId": 1,
  "dimensions": [],
  "metrics": ["YOUR_METRIC_1"],
  "chartType": "ai_table",
  "source": "dataAsker",
  "periods": [{
    "type": "custom",
    "timeUnit": "day",
    "periodType": 2,
    "dateConfigs": [
      { "timeUnit": "year", "offset": 0, "timeType": 0, "offsetType": "begin" },
      { "timeUnit": "day", "offset": 1, "timeType": 0, "offsetType": "none" }
    ]
  }],
  "page": { "limit": 400, "offset": 0 },
  "option": { "refreshCache": false, "queryType": "hybrid" }
}
```

> **`offsetType` 规则（YTD/MTD/QTD 累加值硬约束）**：首条 `dateConfig` **必须** `"offsetType": "begin"`，告知平台从日历边界起点（年初/月初/季初）起算区间累加；次条止点用 `"offsetType": "none"` 即可，**禁止**在次条加 `offsetType: "begin"`。缺 `offsetType: "begin"` 时平台往往只返回区间首日单日值，无法得到今年以来总和。

**D. MTD 累加值（当月初至昨天）— 推荐**

```json
"dimensions": [],
"metrics": ["YOUR_METRIC_1"],
"periods": [{
  "type": "custom",
  "timeUnit": "day",
  "periodType": 2,
  "dateConfigs": [
    { "timeUnit": "month", "offset": 0, "timeType": 0, "offsetType": "begin" },
    { "timeUnit": "day", "offset": 1, "timeType": 0, "offsetType": "none" }
  ]
}]
```

**E. QTD 累加值（当季度初至昨天）**

```json
"dimensions": [],
"metrics": ["YOUR_METRIC_1"],
"periods": [{
  "type": "custom",
  "timeUnit": "day",
  "periodType": 2,
  "dateConfigs": [
    { "timeUnit": "quarter", "offset": 0, "timeType": 0, "offsetType": "begin" },
    { "timeUnit": "day", "offset": 1, "timeType": 0, "offsetType": "none" }
  ]
}]
```

> **QTD 注意**：日频指标若 `quarter` 粒度不适用，首条仍用 `timeUnit: "quarter"` + `offsetType: "begin"` 试查；不行再改用 `timeUnit: "day"` 覆盖本季首日至 T-1（仍**禁止**手算季初距今天数、**禁止**写死 `timestamp`）。

**F. 当年按月趋势（日频指标二次按月聚合）**

```json
"dimensions": ["metric_time"],
"dimensionsConfig": { "metric_time": { "timeUnit": "month" } },
"periods": [{
  "type": "custom",
  "timeUnit": "year",
  "periodType": 2,
  "dateConfigs": [
    { "timeUnit": "year", "offset": 0, "limitMinPeriod": false, "timeType": 0 },
    { "timeUnit": "day", "offset": 1, "limitMinPeriod": false, "timeType": 0 }
  ]
}]
```

**G. 近 12 个月按月趋势（滚动窗口）**

```json
"dimensions": ["metric_time"],
"dimensionsConfig": { "metric_time": { "timeUnit": "month" } },
"periods": [{
  "type": "custom",
  "timeUnit": "month",
  "periodType": 2,
  "dateConfigs": [
    { "timeUnit": "month", "offset": 11, "limitMinPeriod": false, "timeType": 0 },
    { "timeUnit": "month", "offset": 0, "limitMinPeriod": false, "timeType": 0 }
  ]
}]
```

> **月频/年频原生指标**（metricName 含 `_m` / `_y` 或文档标注必须按月/年聚合）：在 `periods[0].timeUnit` 直接设为 `"month"` / `"year"`，**不要**用 `dimensionsConfig` 替代（语义不同，会导致数值偏差）。详见 delper-c / delper-bg `chart-config` 参考。

> **常见错误**：① YTD/MTD 用 `periodType: 1` → 只返回区间首日；② 累加值在 `dimensions` 中加 `metric_time` → 按天拆分后本地求和偏低；③ 累加值首条 `dateConfig` 缺 `offsetType: "begin"` → 只返回区间开头单日、无法得到今年以来总和；④ 为 YTD/MTD 写死起止 `timestamp` → 定时模板无法随运行日滚动（累加值应优先相对 `offset`）。

#### metric_time 字段防御式兼容（必须）

返回列名随聚合粒度变化，模板中**不得**只写 `row.metric_time`。表格与 JS 均使用 fallback 链：

```jinja2
{# 表格单元格 #}
{{ row.metric_time or row.metric_time__day or row.metric_time__day__format or row.metric_time__year or "—" }}

{# 推荐：模板顶部定义 macro 复用 #}
{% macro metric_date(row) -%}
{{- row.metric_time or row.metric_time__day or row.metric_time__day__format or row.metric_time__month or row.metric_time__month__format or row.metric_time__year or "" -}}
{%- endmacro %}
```

```javascript
// ❌ 禁止在 Jinja2 中裸输出日期到 JS（会触发减法 bug）：
// date: {{ row.metric_time__day or '' | tojson }},  // 错误写法

// ✅ 若必须在纯 JS 中做 fallback（数据已由 Jinja2 tojson 注入时）：
var d = r.metric_time || r.metric_time__day || r['metric_time__day__format']
  || r.metric_time__month || r['metric_time__month__format']
  || r.metric_time__year || '';
```

mock 数据建议同时带上 `metric_time` 与对应粒度的 key（如 `metric_time__day`），确保 `preview_template_mock` 与真实返回一致。

详细 chartConfig 规范请参阅 **delper-mcp-query** Skill（与 `delper-c`、`delper-bg` 等价）。

### 2. delper-datamap（数据地图）

**URL**: 数据地图 MCP 服务端点

| tool_name | 用途 |
|-----------|------|
| `list_datamap_databases` | 列出库 |
| `list_datamap_tables` | 列出某库下的表 |
| `get_datamap_table_info` | 表详情（字段、分区） |
| `search_datamap` | 分页检索元数据 |
| `get_datamap_table_lineage` | 表血缘 DAG |
| `query_ks_reports_by_table` | KS 报表元数据 |

### 3. delper-ams（OLAP 事件分析）

**URL**: AMS MCP 服务端点

| tool_name | 用途 |
|-----------|------|
| `search_metadata` | 搜索事件/维表/标签 |
| `execute_event_analytics` | 语义层事件分析 |
| `execute_raw_sql` | 原生只读 SQL |

- olap请求结构示例请严格参考templates/delper_olap_rich_dimensions_mcp.html中的定义，特别是response_mapping部分

```
- id: by_func
  type: mcp
  config:
    url: "http://delper-api.wps.cn/service/ams/mcp"
    headers:
      Cookie: "uid=xxx"
      X-Platform-Token: "xxx"
    tool_name: "execute_raw_sql"
    tool_arguments:
      datasource: "starrocks_k8s"
      sql: |
        SELECT func_name, COUNT(*) AS click_count
        FROM hive.edw_ai.dwd_ai_funcclick_i_d
        WHERE dt = '2026-04-24'
        GROUP BY func_name
        ORDER BY click_count DESC
        LIMIT 8
  response_mapping:
    rows: { path: "$.tableResult.rows" }
```

### 4. delper-ks（KS 报表查询）

**URL**: KingSight MCP 服务端统一点为 http://mcp-inner.ksord.com/mcp/kingsight-data-query, 请忽略本地mcp中配置的KingSight MCP服务端点

| tool_name | 用途 |
|-----------|------|
| `getFormData` | 获取表单数据 |
| `getFormMetaData` | 获取表单元数据 |
| `getReportInfo` | 获取报表信息 |
| `searchForms` | 搜索表单 |
| `getFormFieldCalcDetail` | 字段计算详情 |

- KingSight MCP请求结构生成时不要遗漏header，KingSight MCP支持两种鉴权方式: 

1. 权限平台个人token
```
headers:
    token: "{{ env.KS_TOKEN }}"
    authType: "personal_token"
```

2. Delper平台 X-Api-Key和 Cookie
```
headers:
    X-Api-Key: "{{ env.DASHBOARD_API_KEY }}"
    Cookie: "{{ env.DASHBOARD_COOKIE }}"   
```

### 5. HTTP 接口（通用，type: http）

适用于调用任意 HTTP API 获取数据，无需经过 MCP 协议。

**config 字段**：

| 字段 | 必填 | 说明 |
|------|------|------|
| `on_error` | 否 | 数据源失败策略：`fail_template`(默认) / `continue_with_empty` |
| `url` | 是 | 请求 URL |
| `method` | 否 | HTTP 方法，默认 `GET`。支持 `GET` / `POST` |
| `headers` | 否 | 请求头，键值对。可用 `{{ env.VAR }}` 引用环境变量 |
| `params` | 否 | URL 查询参数（GET 场景常用），键值对，自动拼接到 URL |
| `body` | 否 | 请求体（POST 场景使用），支持 JSON 对象 |
| `timeout_seconds` | 否 | 请求超时秒数 |

**response_mapping**：直接映射 HTTP 响应 JSON 的字段路径，如 `$.current.temperature_2m`、`$.data.rows` 等，路径取决于目标 API 的返回结构。

**GET 请求示例**（参考 `templates/weather_report.html`）：

```yaml
- id: weather
  type: http
  config:
    url: "https://api.open-meteo.com/v1/forecast"
    params:
      latitude: 39.9
      longitude: 116.4
      current: "temperature_2m,wind_speed_10m"
    timeout_seconds: 10
  response_mapping:
    temp: { path: "$.current.temperature_2m", transform: "number" }
    wind: { path: "$.current.wind_speed_10m", transform: "number" }
```

**POST 请求示例**（参考 `templates/delper_olap_click_users.html`）：

```yaml
- id: click_data
  type: http
  config:
    url: "http://127.0.0.1:8787/api/query"
    method: "POST"
    headers:
      Content-Type: "application/json"
    body:
      projectId: 1
      queryName: "点击用户数"
  response_mapping:
    rows: { path: "$.data.rows", transform: "raw" }
```

### 6. 数据库查询（type: db）

适用于直接连接数据库执行 SQL 查询获取数据。

**config 字段**：

| 字段 | 必填 | 说明 |
|------|------|------|
| `on_error` | 否 | 数据源失败策略：`fail_template`(默认) / `continue_with_empty` |
| `driver` | 是 | 数据库驱动，如 `sqlite` |
| `database` | 是 | 数据库路径或连接串，如 `data/demo.db` |
| `query` | 是 | SQL 查询语句 |

**response_mapping**：数据库查询结果以 `$.rows` 为根路径，每行是一个对象。

- 取整个结果集：`{ path: "$.rows", transform: "raw" }`
- 取第一行某字段：`{ path: "$.rows.0.field_name", transform: "number" }`

**示例**（参考 `templates/db_report.html`）：

```yaml
- id: metrics
  type: db
  config:
    driver: sqlite
    database: "data/demo.db"
    query: "SELECT name, val FROM metrics LIMIT 1"
  response_mapping:
    metric_name: { path: "$.rows.0.name", transform: "string" }
    metric_value: { path: "$.rows.0.val", transform: "number" }
```

### 7. AI 数据总结（type: ai，同步）

将 MCP / HTTP / DB 等数据源的结果拼装为 `context` JSON，配合预生成的 `prompt` 生成AI总结（HTML片段用于嵌入html页面）。
`prompt` 在模板创建/编辑阶段生成并保存。

**硬性规范（必须遵守）**：
- 生成/修改 `type: ai` 数据源时，必须严格按照上文 `# ── type: ai（AI 数据总结）──` 示例结构输出，不得自行增删关键字段。
- `config.headers` 为必填项，不得省略；至少包含 `Cookie: "{{ env.DASHBOARD_COOKIE }}"`。
- `response_mapping` 必须与示例保持一致，固定为：
  - `summary: { path: "$.summary", transform: "raw" }`
- 若用户未特别要求，不得将 `response_mapping` 改为其他 key/path/transform，也不得省略 `transform: "raw"`。

**config 字段**：

| 字段 | 必填 | 说明                                                                                                |
|------|------|---------------------------------------------------------------------------------------------------|
| `on_error` | 否 | 通用失败策略：`fail_template`(默认) / `continue_with_empty`；若配置为 `continue_with_empty`，AI 数据源报错时返回空对象并继续渲染 |
| `prompt` | 是 | 创建模板时预先生成的总结指令（写入 messages）                                                                       |
| `source_ids` | 是 | 待总结的数据源对象数组（`[{id, desc}]`）；**ai 数据源必须排在被引用 id 之后**                                               |
| `provider` | 建议 | 模型提供方（受服务端白名单约束）                                                                                  |
| `model` | 建议 | 模型名称（需与 provider 组合命中白名单）                                                                         |
| `headers` | 是 | dashboard 登录态，如 `Cookie: "{{ env.DASHBOARD_COOKIE }}"`（严格按示例保留，不可缺省）                              |
| `timeout_seconds` | 否 | HTTP 超时，默认 300                                                                                    |
| `base_llm_arguments` | 否 | 透传 `temperature`、`max_tokens` 等                                                                   |
| `extended_llm_arguments` | 否 | 透传 `systemInstruction` 等扩展参数                                                                      |
| `retry_strategy` | 否 | `retry_count`（默认 `1`）、`timeout` 秒（默认 `300`）、`on_error`（`continue_with_error` 或 `fail_datasource`） |

**response_mapping（固定）**：必须使用 `summary: { path: "$.summary", transform: "raw" }`，不允许自定义为其他结构。

**HTML 嵌入规范（必须遵守）**：
- AI 返回的 `summary` 为 **HTML 片段**（非 Markdown），用于直接嵌入页面主体。
- 模板中展示时必须写 `{{ ai_summary.summary | safe }}`（或对应 datasource id），**禁止**省略 `| safe`，否则 `<p>`、`<strong>` 等标签会以纯文本显示。
- 推荐结构：

```html
<div class="ai-section">
  <div class="ai-title"><span class="icon">AI</span> 数据智能总结</div>
  <div class="ai-content">
    {% if ai_summary and ai_summary.summary %}
      {{ ai_summary.summary | safe }}
    {% else %}
      <p>AI 总结暂不可用。</p>
    {% endif %}
  </div>
</div>
```

- `mock.summary` 应使用 HTML 片段（如 `"<p>预览用 mock 总结</p>"`），与真实返回格式一致。

**provider/model 白名单**：
- `zhipu` -> `glm-5.1`
- `deepseek` -> `deepseek-v4-flash`
- `xiaomi` -> `mimo-v2.5-pro`

**运行时边界**：模板服务执行/渲染阶段不会调用 `query_indicator_metadata`、`query_dimension_metadata`；元数据补充仅允许发生在模板对话生成阶段。

**失败策略（retry_strategy.on_error）**：
- `continue_with_error`（默认）：AI 总结节点失败后返回错误信息并继续后续渲染；错误信息会写入该数据源结果（通常可通过 `{{ ai_summary.summary }}` 展示降级提示）。
- `fail_datasource`：AI 总结节点失败后按数据源失败处理，模板执行中断。
- 与通用 `config.on_error` 同时存在时，优先按 `config.on_error` 执行；仅当 `config.on_error=fail_template` 时，才继续按 `retry_strategy.on_error` 判断 AI 专属降级行为。

## 标准工作流

### A. 创建新模板

1. **★★明确需求与需求澄清（必须先完成）★★**：与用户完成需求澄清，**必须在用户确认澄清内容无误之前，不得开始编写/上传模板**。

   **澄清阶段必须做的检索（按数据源类型）**：

   | 数据源类型 | 澄清阶段必须调用的检索 | MCP Server | 说明 |
   |-----------|----------------------|------------|------|
   | delper-dashboard 指标 | `query_indicator_metadata` | delper-dashboard | 按用户描述的关键词/业务名检索候选指标，将返回的 `metricName`、中文名、口径摘要列出供用户选定；**禁止凭空编造指标英文名** |
   | delper-dashboard 指标（指标已选定后） | `query_dimension_metadata` | delper-dashboard | 传入已选 `metricNames`，检索可用维度及枚举，供用户确认拆分维度与过滤条件 |
   | delper-ks KingSight 报表 | `searchForms` | delper-ks | 按关键词检索候选报表，列出 `formId`、报表名供用户选定 |
   | delper-ams OLAP 事件 | `search_metadata` | delper-ams | 按事件名/关键词检索候选事件与维表 |
   | delper-ams 原生 SQL | — | delper-ams | 澄清 SQL 口径、库表、时间字段与筛选条件；必要时用 `describe_table` 核验字段 |

   **澄清项至少包含**：
   - 各数据源要展示的**指标**、**维度**（或执行的 **SQL**、**KingSight 报表/模板**及对应 `formId` 等）——指标/报表须来自上述检索结果或用户明确指定
   - **数据时间范围**（如近 7 天、昨日、自定义起止日期）
   - **过滤条件**（如产品线、渠道、版本、客户等维度筛选）
   - 看板布局/展示形式偏好（如有）

   **必须按下列「需求澄清确认单」模板输出**，逐项填写后请用户确认；**禁止**用模糊语句如“将按您的需求制作看板”代替确认单：

   ```markdown
   ## 需求澄清确认单

   **看板名称**：（待确认名称）
   **数据源类型**：☐ delper-dashboard 指标  ☐ delper-ams OLAP  ☐ delper-ams SQL  ☐ delper-ks KingSight  ☐ 其他：___

   ### 1. 指标与维度（delper-dashboard，如适用）

   | # | 用户描述 | 检索关键词 | 候选指标（metricName / 中文名） | **用户选定** | 维度 | 时间范围 | 过滤条件 |
   |---|---------|-----------|-------------------------------|-------------|------|---------|---------|
   | 1 | 如「日活」 | `活跃` | `active_user_num` / 活跃用户数；`dau` / … | **待确认** | metric_time | 近7天 | — |

   > 候选指标来自 `query_indicator_metadata` 返回；若检索无结果，须告知用户并请求更精确关键词或改用手动指定 metricName。

   ### 2. KingSight 报表（如适用）

   | # | 检索关键词 | 候选报表（formId / 名称） | **用户选定** | 时间范围 |
   |---|-----------|-------------------------|-------------|---------|
   | 1 | `活跃` | 30495 / xxx活跃报表 | **待确认** | 近30天 |

   ### 3. OLAP / SQL（如适用）

   | # | 类型 | 事件名/SQL 摘要 | 时间范围 | 过滤条件 |
   |---|------|----------------|---------|---------|
   | 1 | OLAP | `func_click` | 近7天 | — |

   ### 4. 展示与布局

   - 布局偏好：（如：顶部 KPI 卡片 + 趋势折线 + 维度拆分表）
   - 移动端：默认响应式 / 仅桌面

   ---

   **请确认以上内容。回复「确认」「可以」「没问题」后，我将开始编写模板。**
   ```

   **必须**待用户回复「没问题」「可以」「确认」等肯定反馈后，再进入下一步。

2. **补全鉴权基线（优先 MCP tool）**：先调用 `resolve_api_key_uid`，拿到 `apiKey` 与 `uid` 作为基础 env 值（例如 `DASHBOARD_API_KEY`、`*_COOKIE` 的 `uid=...` 片段）；再进入 mcp.json 可选补全（详见「MCP Header 自动注入」章节）。

3. **指标权限预检（delper-dashboard，指标数 ≤ 10）**：若澄清确认单中已选定 delper-dashboard 指标，且模板将配置的**不重复指标总数 ≤ 10**，在编写模板前，先按澄清阶段确定的 chartConfig（`page.limit` 可设为 1）对每个**用户已选定**的指标分别调用 `query_chart_table_data` 做试探查询。若任一指标返回无权限、权限不足或类似错误，**向用户明确列出无权限的指标名**，可辅以 `query_user_metric_permissions` 查权限状态，并提示通过 delper-pp 申请权限；**暂停模板创建**，待用户确认处理方案后再继续。若指标数 > 10，可跳过全量预检，但在 mock 预览或首次 `trigger_template` 失败时仍需排查权限问题。

4. **查元数据并补全 ai类型 desc（如需）**：若存在 `type=ai` 且其被引用 source 来自 `delper-dashboard MCP URL`，在模板对话生成阶段调用 `query_indicator_metadata`、`query_dimension_metadata` 补充 `source_ids[].desc`。拼接顺序必须是“用户说明在前，metadata 补充在后”；若查询不到 metadata，仅补充段留空。

5. **编写模板**：模板必须为「YAML frontmatter + Jinja2 HTML」单文件；敏感信息只用 `env` 占位，不得硬编码。参照 `templates/` 目录下的模板样例编写；datasource 的 `headers` 使用 `{{ env.VAR_NAME }}` 引用，`env:` 段声明所有变量。请严格参考对应 MCP 接口的参数结构，绝对不要凭空生成示例中本不存在的参数以及参数格式；模板 CSS、JS 等逻辑都要生成在一个文件里，不要引用外部文件。
   - **★ 必须先使用 `write` 工具将模板内容写入本地文件**（如 `templates/<name>.html`），再进行后续的 preview / upload / update 操作。
   - **★ 严禁在 thinking 中起草或输出完整模板正文、完整 mock 数据块、完整 Jinja2 渲染逻辑**——thinking 中只讨论简短的结构、数据源、字段映射等决策，避免模型长时间持续思考导致超时。
   - **★ 分步迭代策略**：建议先 `write` 写入骨架（frontmatter + datasource 声明 + 基础 HTML 框架），再逐步用 `edit` 补充各 datasource 的 mock、response_mapping、HTML 渲染逻辑与样式。每步只聚焦一个局部，使用较低 reasoning_effort。

6. **先做 mock 预览**：新模板用 `preview_template_mock(content=...)`；已存模板用 `preview_template_mock(template_id=...)`（可选 `template_version_id`）。预览返回的 HTML 需直接保存本地后打开，**不要手写替代预览页面**。若模板含趋势图/折线图，预览后须在生成的 `<script>` 中检查日期字段是否为 **带引号的 JSON 字符串**（如 `"2026-07-03"`）；若出现无引号的 `2026-07-03`，说明 `| tojson` 与 `or` 优先级写错，须按「Jinja2 嵌入 JavaScript 数据」章节修复后再上传。

7. **上传模板**：调用 `upload_template`（传 `content`；`owner_id` 可选，管理员代查/代管时传），**必须**传 `env_values_json`（先来自 `resolve_api_key_uid`，再叠加 mcp.json 中可用 headers）；告警统一通过 `trigger_alert_config` 对象配置。若未传 `password`，仅在新建模板时服务端会自动补 8 位复杂密码；`expire_at` 默认永久有效，需要限时分享时可显式传入。上传成功后返回 `template_id`，并在创建响应中返回本次可告知用户的 `access_password` 与 `expire_at`（永久有效时为 `null`）；随后提示用户可以在https://delper.wps.cn/system/vibe-template 找到上传的看板并通过mock预览看板样式。

8. **触发执行**：（这一步可选，询问用户是否需要）调用 `trigger_template`（传 `template_id`；`owner_id` 可选）手动运行一次，验证真实数据渲染。调用 `list_template_executions` 查看执行记录，确认执行状态。

9. **配置定时**：不需要为模板自动配置开启定时调度，可以询问用户是否要开启定时调度，**必须先手动触发且至少成功一次**，再进行定时配置（`cron/timezone/...`）。若手动触发尚未成功，不允许该模板开启定时调度。

### 调度配置来源

- 模板文件 frontmatter 不再持久化 `schedule` 配置。
- 调度相关字段（`cron/timezone/paused/max_attempts/retry_interval_seconds`）统一通过 API 管理：
  - `PUT /v1/templates/{template_id}/schedule` 更新
  - `GET /v1/templates/{template_id}` 返回当前生效 schedule
- 编写模板时无需再在 frontmatter 中添加 `schedule` 段。
- `cron` 仅支持按天：`分 时 * * *`（每天 `HH:mm`），不支持小时/分钟/周维度表达式。
- **调度上线门槛**：必须在手动触发成功后才能配置定时。
- **失败下线策略**：若模板定时任务出现多次连续失败，应下线定时（可通过 `paused=true` 暂停调度），待人工排查并手动触发验证成功后再恢复。

### 告警参数（trigger_alert_config）

- 告警仅通过 `trigger_alert_config` 传入，结构为：
  - 顶层：`manual` / `scheduled`
  - 子字段：`enabled`、`alert_on_success`、`alert_on_failure`、`notify_content_text`、`notify_content_image`、`notify_target_owner`、`notify_target_emails`、`notify_target_webhooks`、`success_notify_mode`、`success_notify_time`
- 字段规则：
  - `success_notify_mode`：`immediate` 或 `daily_hhmm`
  - `success_notify_time`：`HH:mm`，仅 `daily_hhmm` 时必填
  - `enabled=false` 表示该触发类型告警方案关闭
- 示例（直接对象传参）：
  - `{"manual":{"enabled":true,"alert_on_success":true,"alert_on_failure":true,"notify_content_text":true,"notify_content_image":false,"notify_target_owner":true,"notify_target_emails":"a@wps.cn","notify_target_webhooks":"","success_notify_mode":"immediate","success_notify_time":""},"scheduled":{"enabled":true,"alert_on_success":true,"alert_on_failure":true,"notify_content_text":true,"notify_content_image":false,"notify_target_owner":true,"notify_target_emails":"a@wps.cn","notify_target_webhooks":"","success_notify_mode":"daily_hhmm","success_notify_time":"11:00"}}`
- 注意：`robot_id` 为服务端托管字段，不要在 `trigger_alert_config` 中传入。

### B. 管理已有模板

- **搜索模板**：`search_templates`（`owner_id` 可选，可选 `keyword` 或 `template_id`）→ 返回模板列表（含 id、名称、状态、短链接、KS3 URL、最近执行状态）。
- **查模板详情**：`get_template_detail`（传 `template_id`，`owner_id` 可选，可选 `template_version_id`）→ 返回完整模板信息（含 `content`、`env_values`、`schedule`、`alert_config`、`cache_config`）。
- **更新模板**：`update_template`（传 `template_id`，`owner_id` 可选；可选 `content`、`env_values_json`、`create_version`、`version_remark`、调度字段、告警字段）→ 一次性更新模板内容/环境变量/调度配置/告警配置。
- **版本管理**：`list_template_versions` 查看版本号列表（`version_no` + `is_active`）；`switch_template_version` 传 `version_no` 即可切换生效版本。
- **查执行记录**：`list_template_executions` → 获取执行历史与状态。
- **再次预览**：`preview_template_mock` 传 `template_id`（`owner_id` 可选；可选 `template_version_id`）预览已保存模板，返回 HTML 内容写入本地文件打开。
- **重新触发**：`trigger_template` 手动执行，支持传 `template_version_id` 一次性执行指定版本。

## MCP Header 自动注入（优先 MCP tool，其次 mcp.json）

生成模板时，按“**先 MCP tool，后 mcp.json**”注入：先通过 `resolve_api_key_uid` 解析当前登录态的 `apiKey/uid`，再在 `mcp.json` 存在时补充其余 headers（如 `token`、`authType`、完整 `Cookie`）。

### 配置文件位置

按优先级依次查找（找到即停）。若两处都不存在，直接跳过该步骤，不报错：

1. 项目级：`<workspace>/.cursor/mcp.json`
2. 用户级：`~/.cursor/mcp.json`（Windows: `%USERPROFILE%\.cursor\mcp.json`）

### mcp.json 结构示例

```json
{
  "mcpServers": {
    "delper-dashboard": {
      "url": "http://delper-api.wps.cn/service/dashboard/api/v1/mcp",
      "headers": {
        "X-Api-Key": "{{ env.DASHBOARD_API_KEY }}",
        "Cookie": "{{ env.DASHBOARD_COOKIE }}"
      }
    },
    "delper-ks": {
      "url": "http://mcp-inner.ksord.com/mcp/kingsight-data-query",
      "headers": {
        "token": "yuhAYZgwpjc...",
        "authType": "personal_token"
      }
    }
  }
}
```

### MCP Server → URL + Env 变量映射表

| MCP Server 名称 | datasource URL | Header Key | Env 变量名 |
|---|---|---|---|
| `delper-dashboard` | `http://delper-api.wps.cn/service/dashboard/api/v1/mcp` | `X-Api-Key` | `DASHBOARD_API_KEY` |
| `delper-dashboard` | 同上 | `Cookie` | `DASHBOARD_COOKIE` |
| `delper-datamap` | `http://delper-api.wps.cn/service/datamap/api/v1/mcp` | `X-Api-Key` | `DATAMAP_API_KEY` |
| `delper-datamap` | 同上 | `Cookie` | `DATAMAP_COOKIE` |
| `delper-ams` | `http://delper-api.wps.cn/service/ams/mcp` | `X-Api-Key` | `AMS_API_KEY` |
| `delper-ams` | 同上 | `Cookie` | `AMS_COOKIE` |
| `delper-ks` | `http://mcp-inner.ksord.com/mcp/kingsight-data-query` | `token` | `KS_TOKEN` |
| `delper-ks` | 同上 | `authType` | `KS_AUTH_TYPE` |

> **命名规则**：`{SERVER_PREFIX}_{HEADER_KEY_UPPER}`，其中 `SERVER_PREFIX` 取 MCP server 名称的语义缩写（`DASHBOARD` / `DATAMAP` / `AMS` / `KS`），`HEADER_KEY_UPPER` 为 header key 的大写蛇形（`X-Api-Key` → `API_KEY`，`Cookie` → `COOKIE`，`token` → `TOKEN`，`authType` → `AUTH_TYPE`）。
> 若同一模板用到了多个不同 MCP 服务且 header key 相同但值不同（如 dashboard 和 ams 的 `X-Api-Key` 不同），**必须**使用不同前缀区分。

### 操作流程

生成或更新模板时，按以下步骤自动注入 headers：

1. **先调用 MCP tool**：调用 `resolve_api_key_uid` 获取 `data.apiKey` 与 `data.uid`，先写入基础 env（如 `DASHBOARD_API_KEY`，以及按需生成 `DASHBOARD_COOKIE=uid=<uid>` / `AMS_COOKIE=uid=<uid>`）。
2. **可选读取 mcp.json**：若项目级/用户级 `mcp.json` 存在，使用 Read 工具读取并继续补全。
3. **识别所需 MCP 服务**：根据模板中各 datasource 的 `config.url`，在 `mcp.json.mcpServers` 中匹配对应 server 条目。
4. **提取 headers 并生成 env 映射**：
   - 从匹配条目读取 `headers` 的每个 key-value。
   - 按映射表（或命名规则）生成 env 变量名。
   - 用 mcp.json 的值覆盖同名基础 env（若存在）。
5. **写入模板 YAML**：
   - 在 datasource 的 `config.headers` 中使用 `{{ env.VAR_NAME }}` 引用。
   - 在模板底部 `env:` 段声明所有变量（值留空）。
6. **组装 env_values_json**：上传/更新模板时，将“tool 结果 + mcp.json 补全结果”的最终值组装为 `env_values_json`，传入 `upload_template` / `update_template`。

### 示例

假设 mcp.json 中 `delper-dashboard` 配置如下：

```json
"delper-dashboard": {
  "url": "http://delper-api.wps.cn/service/dashboard/api/v1/mcp",
  "headers": { "X-Api-Key": "ak_real_key", "Cookie": "uid=999" }
}
```

则模板中：

```yaml
datasources:
  - id: trend
    type: mcp
    config:
      url: "http://delper-api.wps.cn/service/dashboard/api/v1/mcp"
      headers:
        X-Api-Key: "{{ env.DASHBOARD_API_KEY }}"
        Cookie: "{{ env.DASHBOARD_COOKIE }}"
      # ...
env:
  DASHBOARD_API_KEY: ""
  DASHBOARD_COOKIE: ""
```

上传时 `env_values_json` 为：

```json
{"DASHBOARD_API_KEY":"ak_real_key","DASHBOARD_COOKIE":"uid=999"}
```

## 模板日期变量（运行时动态日期）

模板支持 **`$[...]`** 格式的日期变量，在每次执行时自动替换为当前运行日期/时间。适用于需要传递具体日期参数的数据源（如 `execute_raw_sql` 的 SQL 中需要指定日期范围），使模板在定时执行时数据随运行日期自动变化。

### 语法格式

| 变量写法 | 含义 | 示例输出（假设运行时间 2026-05-06 14:30） |
|---------|------|----------------------------------------|
| `$[yyyy-MM-dd]` | 当天日期 | `2026-05-06` |
| `$[yyyy-MM]` | 当前年月 | `2026-05` |
| `$[yyyy]` | 当前年份 | `2026` |
| `$[yyyy-MM-dd-HH]` | 当天日期+小时 | `2026-05-06-14` |
| `$[yyyyMMdd]` | 当天日期（无分隔符） | `20260506` |
| `$[yyyy-MM-dd-1]` | 昨天日期 | `2026-05-05` |
| `$[yyyy-MM-dd-7]` | 7天前日期 | `2026-04-29` |
| `$[yyyy-MM-dd+1]` | 明天日期 | `2026-05-07` |
| `$[add_months(yyyy-MM,-1)]` | 上个月年月 | `2026-04` |
| `$[add_months(yyyy,-12)]` | 去年年份 | `2025` |

### 何时使用

- **需要使用**：当 MCP 接口需要传递**具体日期字符串**时。典型场景：
  - `delper-ams` 的 `execute_raw_sql`：SQL 中需要 `WHERE dt = '...'` 或 `WHERE dt BETWEEN '...' AND '...'`
  - `delper-ams` 的 `execute_event_analytics`：`startDate` / `endDate` 参数
  - 任何需要在 `tool_arguments` 中写死日期的场景
- **不需要使用**：当 MCP 接口自身支持相对时间配置时。典型场景：
  - `delper-dashboard` 的 `query_chart_table_data`：`periods` 已支持 `timeUnit: day/month/year/quarter` 等相对时间（见上文「常见时间范围配置」），YTD/MTD/QTD 累加值用相对 `offset` + `offsetType: "begin"` 即可，**禁止**写死 `timestamp` 或手算天数 offset

### 使用位置

日期变量**仅**应写在 YAML frontmatter 中会被模板引擎做纯文本替换的配置位置（最常见的是 `tool_arguments`、`sql`、`body`、`params` 等），**不要**写入 Jinja2 控制语句或过滤器管道中（见下方 ⚠️ 警告）。

典型用法 — `tool_arguments` 内：

```yaml
datasources:
  - id: daily_sql
    type: mcp
    config:
      url: "http://delper-api.wps.cn/service/ams/mcp"
      headers:
        X-Api-Key: "{{ env.AMS_API_KEY }}"
        Cookie: "{{ env.AMS_COOKIE }}"
      tool_name: "execute_raw_sql"
      tool_arguments:
        datasource: "starrocks-prod"
        sql: |
          SELECT dt, count(1) as cnt
          FROM some_table
          WHERE dt BETWEEN '$[yyyy-MM-dd-7]' AND '$[yyyy-MM-dd-1]'
          GROUP BY dt ORDER BY dt
    response_mapping:
      rows: { path: "$.tableResult.rows" }
    mock:
      rows:
        - { dt: "2026-04-29", cnt: 1000 }
        - { dt: "2026-05-05", cnt: 1200 }
```

上述模板每天执行时，`$[yyyy-MM-dd-7]` 和 `$[yyyy-MM-dd-1]` 会分别替换为运行日 7 天前和 1 天前的日期，实现「最近 7 天」数据的滚动查询。

### 注意事项

- 日期变量 `$[...]` 由模板引擎在**数据拉取前**对 YAML 配置等纯文本做占位符替换；与 Jinja2 的 `{{ }}` 变量体系**无关**，二者语法不可混用。
- 偏移量写在格式串末尾：`-N` 表示往前推 N 天，`+N` 表示往后推 N 天；按月/年偏移请用 `$[add_months(...)]`。
- 模板预览（`preview_template_mock`）时日期变量可能不被替换（使用 mock 数据），仅在实际执行（`trigger_template` 或定时调度）时生效。

> **⚠️ 严禁在 Jinja2 渲染逻辑中使用日期变量**
>
> `$[yyyy-MM-dd]`、`$[yyyy-MM]`、`$[yyyy]` 等日期变量**不是** Jinja2 变量，**不能**参与 Jinja2 表达式求值，也**不能**作为内置自定义过滤器（`head` / `tail` / `numfmt`）的输入或参数。
>
> 若需在 HTML 中展示日期，应使用数据源返回的日期字段或 `{{ _generated_at }}`，**不要**在 `{% %}` / `{{ }}` 中写 `$[...]`。


## 模板编写要点

1. **每个 datasource 即对应一次数据拉取动作**（MCP 调用 / HTTP 请求 / DB 查询）：不同维度、不同时间窗口拆分为独立 datasource。
2. **必须提供 mock 数据**：mock 用于预览，格式与真实返回一致，特别注意 delper 指标 `metric_time` 的多 key 变体（见「metric_time 字段防御式兼容」）。**★ 严禁在 thinking 中展开完整 mock JSON**——mock 数据随模板正文一起 `write` 到本地文件，不在思考过程中输出。
3. **response_mapping**：
   - MCP 数据源：`rows` 用 `{ path: "$.data.data.data.records", transform: "raw" }` 取记录数组；标量用 `{ path: "$.data.data.data.records.0.field_name", transform: "number" }` 取单值。
   - HTTP 数据源：路径取决于目标 API 的返回 JSON 结构，如 `{ path: "$.current.temperature_2m" }`。
   - DB 数据源：结果以 `$.rows` 为根，如 `{ path: "$.rows", transform: "raw" }` 取全部行，`{ path: "$.rows.0.name" }` 取第一行某字段。
   - AI 数据源：必须固定为 `summary: { path: "$.summary", transform: "raw" }`，严格与 `# ── type: ai（AI 数据总结）──` 示例一致。
4. **HTML 设计**：首先严格遵循用户的设计需求；如果用户没有特别说明，**必须默认生成兼容移动端的响应式布局**，并可结合深色/浅色主题与适当图表可视化（CSS bar chart）。
5. **env 变量**：敏感信息（API Key、Cookie）通过 `env` + `env_values_json` 注入，不硬编码。**必须按「MCP Header 自动注入」章节流程执行：先 `resolve_api_key_uid`，再在 mcp.json 存在时补全**，不要求用户手动提供。
6. **日期变量**：当数据源接口需要传递具体日期时（如 SQL 中的日期条件），使用 `$[yyyy-MM-dd]` 系列模板变量代替硬编码日期，确保定时执行时数据随运行日期自动滚动。不要对已支持相对时间的接口（如 delper-dashboard 的 `periods`）多此一举地使用日期变量。
7. **口径明细附录（必选）**：每个模板底部必须包含可折叠的「口径明细 / 元素 → 指标对照」区块，列出所有 datasource 的用途、指标、chartConfig 全文，并提供口径详细信息（数据源类型、指标名、SQL、指标配置等），不得简化。详见下方「口径明细 / 元素 → 指标对照（必选附录）」章节。
8. **数字格式化必须用 `numfmt` 过滤器**：禁止在模板中写 `"{:,.0f}".format(x)`，必须用 `{{ x | numfmt }}` 替代。详见上方「内置自定义过滤器」章节中的 ⚠️ 警告说明。
9. **页面引擎标识（必选）**：每个生成的模板页面最底部必须增加“由 delper-report 模板引擎生成”的标识，默认放在 `</body>` 前的最后一个可见区块（通常在 `footer` 内或 `footer` 后）。

## 移动端兼容（默认必选）

**硬性要求**：在生成或更新模板时，若用户未明确声明“仅桌面端”或提供与移动端冲突的限制，必须输出可以“桌面 + 移动端兼容”的模板，不能只做 PC 固定宽度页面。

### 默认实现要求

1. **必须包含 viewport**：在 `<head>` 中包含 `<meta name="viewport" content="width=device-width, initial-scale=1.0">`。
2. **布局默认响应式**：优先使用相对单位（`%` / `rem` / `vw`）、`flex` / `grid`、`max-width`，避免固定大宽度容器导致横向滚动。
3. **小屏断点适配**：至少提供一组针对手机宽度（建议 `max-width: 768px`）的样式，处理卡片、表格、图表、间距和字号。
4. **可读可点**：移动端正文最小字号建议不低于 `12px`，交互元素（按钮/链接）需保证可点击区域，不要过密堆叠。
5. **表格与长内容降级**：宽表格应提供横向滚动容器或卡片化展示，避免内容被截断。

## 页面底部引擎标识（必选）

**硬性要求**：所有新生成或更新的模板，必须在页面最底部包含引擎来源标识，明确说明当前页面由 delper-report 模板引擎生成。

### 推荐文案

- `本页面由 delper-report 模板引擎生成`
- 或英文：`Generated by delper-report template engine`

### 推荐 HTML 片段

```html
<div class="vt-engine-badge">本页面由 delper-report 模板引擎生成</div>
```

### 推荐样式（可按主题微调）

```css
.vt-engine-badge {
  margin: 20px 0 8px;
  text-align: center;
  font-size: 12px;
  color: var(--muted, #8a8a8a);
  opacity: 0.9;
}
```

### 放置位置规范

1. 标识必须是**页面最底部可见内容**（在主内容和附录之后）。
2. 如页面已有 `footer`，优先放入 `footer` 的末尾；若无 `footer`，放在 `</body>` 前最后一段。
3. 不得通过 `display: none`、`visibility: hidden`、极端透明度等方式隐藏。
4. 不得省略“delper-report”关键词，确保来源可识别。

## 口径明细 / 元素 → 指标对照（必选附录）

**每个生成的模板都必须**在页面主体内容的最底部（`footer` 之前）包含一个**默认收起**的可折叠区块，用于展示：

1. **页面元素 → 指标对照**：页面上每个可视区块（卡片、图表、表格）分别用了哪个 `datasource`、查询了哪些指标（`metrics`）、哪些维度（`dimensions`）、什么时间范围。
2. **chartConfig 全文**：每个 datasource 对应的完整 `chartConfig` JSON（或 `sql` / `tool_arguments`），方便运营人员据此直接向 delper-dashboard MCP 复查数据。
3. **口径简述**：每个指标的中文含义与统计口径摘要（如有）。

### 硬性完整性要求（禁止简化）

生成「口径明细附录」时，必须输出**完整口径详情**，严禁使用省略式写法（如 `...`、`同上`、`略`、`见配置`）替代关键信息：

1. **必须覆盖全部 datasource**，且逐条展开，不得合并省略。
2. **必须明确数据源类型**：`mcp` / `http` / `db`，并写明对应服务与工具名（如 `query_chart_table_data` / `execute_raw_sql`）。
3. **必须写出指标名**：至少包含指标英文名（`metrics`），如有中文名/别名也应同时给出。
4. **必须写出完整配置**：
   - `delper-dashboard`：完整 `chartConfig` JSON（含 `projectId`、`metrics`、`dimensions`、`periods`、`filtersConfig`、`ordersConfig`、`page` 等实际使用字段）；
   - `delper-ams` 或其他 SQL 场景：完整 SQL 原文（不可截断）以及必要执行参数（如 `datasource`）；
   - `http`：完整请求信息（`url`、`method`、`headers`、`params/body`）；
   - `db`：完整连接与查询信息（`driver`、`database`、`query`）。
5. **必须写出口径信息**：指标定义/统计口径来源；若确无可用定义，仅可写“口径详见指标平台定义”，但其他字段仍必须完整展示。

若用户要求“精简版附录”或“只保留摘要”，也不得降低上述完整性要求。

### HTML 结构规范

使用 `<details>` / `<summary>` 标签实现原生折叠，不依赖额外 JS。整体结构如下：

```html
{# ═══ 口径明细 / 元素 → 指标对照 ═══ #}
<details class="appendix-caliber">
  <summary>口径明细 / 元素 → 指标对照（点击展开）</summary>
  <p class="appendix-gen-note">生成于 {{ _generated_at }}。每个区块对应一个 datasource，下方列出 chartConfig 全文，运营人员可据此向 delper-dashboard MCP 复查数据。</p>

  {# —— 按页面区域分组 —— #}
  <h4 class="appendix-group">顶部汇总（2）</h4>

  <div class="appendix-item">
    <details>
      <summary><code>summary</code> &nbsp; 昨日汇总值</summary>
      <p>用途：顶部汇总卡片展示的昨日指标数值。</p>
      <p>数据源：<code>delper-dashboard</code> · 指标 <code>YOUR_METRIC_NAME</code> · 聚合 sum</p>
      <p>口径：xxxxxx（指标中文含义与统计口径说明）</p>
      <details class="appendix-chartconfig">
        <summary>chartConfig（点击展开）</summary>
        <pre><code>{
  "projectId": 1,
  "metrics": ["YOUR_METRIC_NAME"],
  "dimensions": ["metric_time"],
  ...完整 chartConfig JSON...
}</code></pre>
      </details>
    </details>
  </div>

  <div class="appendix-item">
    <details>
      <summary><code>prev_day</code> &nbsp; 前日值（环比基准）</summary>
      <p>用途：用于计算日环比的前日基准值。</p>
      <p>数据源：<code>delper-dashboard</code> · 指标 <code>YOUR_METRIC_NAME</code> · 聚合 sum</p>
      <details class="appendix-chartconfig">
        <summary>chartConfig（点击展开）</summary>
        <pre><code>{ ... }</code></pre>
      </details>
    </details>
  </div>

  {# 更多分组和 item... #}

</details>
```

### 样式规范

在模板的 `<style>` 中加入以下附录样式（可根据模板整体主题微调配色，但结构不变）：

```css
/* ── 口径明细附录 ── */
.appendix-caliber { margin: 32px 0 16px; border: 1px solid var(--border, #e0e0e0); border-radius: 8px; font-size: 13px; }
.appendix-caliber > summary { cursor: pointer; padding: 12px 16px; font-weight: 700; font-size: 14px; color: var(--accent, #c0392b); }
.appendix-gen-note { padding: 4px 16px 8px; color: var(--muted, #888); font-size: 12px; }
.appendix-group { padding: 10px 16px 4px; font-size: 13px; font-weight: 700; color: var(--accent, #c0392b); border-top: 1px solid var(--border, #eee); margin-top: 8px; }
.appendix-item { padding: 0 16px 6px; }
.appendix-item > details > summary { cursor: pointer; padding: 6px 0; font-size: 13px; }
.appendix-item > details > summary code { background: rgba(0,0,0,0.06); padding: 1px 5px; border-radius: 3px; font-size: 12px; }
.appendix-item p { margin: 4px 0 4px 12px; font-size: 12px; color: var(--muted, #666); }
.appendix-chartconfig { margin: 4px 0 8px 12px; }
.appendix-chartconfig > summary { cursor: pointer; font-size: 12px; color: var(--muted, #888); }
.appendix-chartconfig pre { background: var(--card, #f5f5f5); border: 1px solid var(--border, #ddd); border-radius: 6px; padding: 10px 14px; overflow-x: auto; font-size: 11px; line-height: 1.5; margin-top: 4px; }
```

### 编写要求

1. **必须包含所有 datasource**：模板 `datasources` 中的每一个 datasource 都必须在附录中出现，不遗漏。
2. **按页面区域分组**：将 datasource 按其在页面中的可视位置分组（如「顶部汇总」「趋势图」「维度拆分表」「客户明细」等），组标题后标注本组包含的 datasource 数量。
3. **每个 datasource 条目包含（均为必填，不得省略）**：
   - **ID**（即 datasource 的 `id`，用 `<code>` 标签高亮）
   - **用途简述**：该 datasource 在页面上驱动哪个可视元素
   - **数据源类型与指标**：MCP 服务名、指标英文名、聚合方式
   - **口径说明**（如已知）：指标的中文含义、统计口径简述；若当前不确定口径可标注"详见指标平台"
   - **chartConfig / sql 全文**：嵌套在可折叠 `<details>` 中，展示完整 JSON（`chartConfig`）或 SQL（`execute_raw_sql` 场景），保持格式化缩进便于阅读，禁止截断或以 `...` 代替
4. **对于 AMS SQL 数据源**：展示完整 SQL 语句而非 chartConfig。
5. **对于 KingSight 数据源**：展示 `formId`、`fieldId` 等关键查询参数。
6. **口径信息来源**：
   - 如果在创建模板过程中已通过 `query_indicator_metadata` 查询过指标元数据，将返回的口径描述填入。
   - 如果使用了 **delper-mcp-query**（或等价的 `delper-c` / `delper-bg`）Skill 中 `reference/domestic.md` 或 `reference/international.md` 的业务同义词与口径说明，也应引用。
   - 若无明确口径信息，标注"口径详见指标平台定义"即可。

### 示例：完整附录片段

以 `simple-metric-report.html` 模板为例，附录应类似：

```html
<details class="appendix-caliber">
  <summary>口径明细 / 元素 → 指标对照（点击展开）</summary>
  <p class="appendix-gen-note">生成于 {{ _generated_at }}。每个区块对应一个 datasource，下方列出 chartConfig 全文，运营人员可据此向 delper-dashboard MCP 复查数据。</p>

  <h4 class="appendix-group">顶部汇总（2）</h4>
  <div class="appendix-item">
    <details>
      <summary><code>summary</code> &nbsp; 昨日汇总卡片</summary>
      <p>用途：页面顶部主指标卡片，展示昨日数据值。</p>
      <p>数据源：<code>delper-dashboard</code> · query_chart_table_data · 指标 <code>YOUR_METRIC_NAME</code></p>
      <p>口径：（指标含义描述，如"日活跃用户去重数"）</p>
      <details class="appendix-chartconfig">
        <summary>chartConfig（点击展开）</summary>
        <pre><code>{"projectId":1,"page":{"limit":1,"offset":0},"dimensions":["metric_time"],"metrics":["YOUR_METRIC_NAME"],...}</code></pre>
      </details>
    </details>
  </div>
  <div class="appendix-item">
    <details>
      <summary><code>prev_day</code> &nbsp; 前日基准值</summary>
      <p>用途：用于计算日环比变化率的前日参照值。</p>
      <p>数据源：<code>delper-dashboard</code> · query_chart_table_data · 指标 <code>YOUR_METRIC_NAME</code></p>
      <details class="appendix-chartconfig">
        <summary>chartConfig（点击展开）</summary>
        <pre><code>{"projectId":1,...}</code></pre>
      </details>
    </details>
  </div>

  <h4 class="appendix-group">趋势图（1）</h4>
  <div class="appendix-item">
    <details>
      <summary><code>trend</code> &nbsp; 近 7 天趋势柱状图</summary>
      <p>用途：页面中部趋势柱状图的数据来源，按天展示近 7 天指标变化。</p>
      <p>数据源：<code>delper-dashboard</code> · query_chart_table_data · 指标 <code>YOUR_METRIC_NAME</code> · 维度 <code>metric_time</code></p>
      <details class="appendix-chartconfig">
        <summary>chartConfig（点击展开）</summary>
        <pre><code>{"projectId":1,...}</code></pre>
      </details>
    </details>
  </div>

  <h4 class="appendix-group">维度拆分（1）</h4>
  <div class="appendix-item">
    <details>
      <summary><code>by_dim_a</code> &nbsp; 按维度拆分表格</summary>
      <p>用途：维度拆分表格，展示各维度取值下的指标分布。</p>
      <p>数据源：<code>delper-dashboard</code> · query_chart_table_data · 指标 <code>YOUR_METRIC_NAME</code> · 维度 <code>YOUR_DIM_NAME</code></p>
      <details class="appendix-chartconfig">
        <summary>chartConfig（点击展开）</summary>
        <pre><code>{"projectId":1,...}</code></pre>
      </details>
    </details>
  </div>
</details>
```

## 模板样例

详细模板样例见同目录下 `templates/` 文件夹：

- [simple-metric-report.html](templates/simple-metric-report.html) — 单指标趋势+维度拆分报告（暗色主题）
- [multi-datasource-dashboard.html](templates/multi-datasource-dashboard.html) — 多数据源综合看板（浅色主题，多 Tab）
- [weather_report.html](templates/weather_report.html) — HTTP GET 接口示例（天气报告）
- [db_report.html](templates/db_report.html) — SQLite 数据库查询示例

阅读样例文件获取完整的 frontmatter 配置与 Jinja2 HTML 写法参考。
