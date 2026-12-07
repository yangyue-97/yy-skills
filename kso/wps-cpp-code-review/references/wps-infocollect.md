# WPS Office 埋点上报规范

本文件为 SKILL.md 中「埋点上报规范」模块提供可引用审查条款。

## 触发范围

仅当 diff 或已读取上下文中出现以下内容时检查本规范：

- `KDcInfoCInstance`、`KDcInfoC::instance()`、`postGeneralEvent`、`postGeneralEventByAppToken`
- `postCountEvent`、`postCountEventEx`、`KPostGeneralEvent`、`kPostEvent`
- `IKShellService::SendDcInfoCollect`、`CanSendDcInfoCollect`
- `KInfoCollUtil::SendInfo`、旧 `infcodec` 上报协议、手写 HTTP/CURL 上报
- `KDcProbability`、`SendMsgProbability`、`KDC_All`、`SendMsg_All` 等采样枚举
- 埋点事件名、事件属性 key、用户或设备标识、埋点调试配置

若现有上下文只能说明“代码看起来像埋点”，但不能直接证明违反具体条款，禁止输出审查意见。

## 详细规则

### DC-1 禁止新增旧 IC 直报路径

**级别：CRITICAL**

新增埋点禁止使用已废弃的旧 IC 直报路径，包括但不限于：

- `KInfoCollUtil::SendInfo(...)`
- 旧 `infcodec` 系列协议
- 业务代码自行拼 HTTP/CURL 请求直连上报服务

存量旧代码在重构或新增逻辑时，不应继续扩散旧链路。

### DC-2 调用前必须做空指针保护

**级别：WARNING；若可直接导致崩溃则 CRITICAL**

调用以下对象前必须有可核验的空指针保护：

- `KDcInfoCInstance`
- `KDcInfoC::instance()` 返回值
- `kcoreApp->getDcInfo()` 返回值
- `IKShellService*`

审查时应确认保护与调用处在同一控制流上。若调用点前已有统一初始化保证或封装保证，且能在上下文中直接证明，不应报告。

### DC-3 高频事件必须采样

**级别：CRITICAL**

高频事件禁止使用全量上报，例如：

- 渲染、滚动、鼠标移动、键盘输入
- 循环内触发的事件
- 格式刷、复制粘贴、视图切换等可能高频发生的功能行为
- diff 中可证明人均频率大于 1 次/天的事件

常规功能触发建议使用 `KDC_Millesimal`，高频操作建议使用 `KDC_Quinmillesimal`，超高频行为建议使用 `KDC_Myriadessimal`。

只有 diff 或上下文能直接证明事件位于高频路径时才报告；不得仅凭事件名推断高频。

### DC-4 普通业务埋点不得设置 retryCount / timeout

**级别：WARNING**

`retryCount` 和 `timeout` 仅限启动、退出、崩溃、启动失败等关键事件使用。

普通业务埋点应保持默认值。若普通点击、菜单、功能行为、性能采样等事件显式设置了重试次数或超时时间，应报告。

### DC-5 必须尊重全局采集和隐私开关

**级别：CRITICAL**

默认应保持 `checkGlobalInfoCollect = true`，不得在普通业务埋点中无明确依据地传 `false` 绕过全局采集或隐私控制。

若 diff 中能直接看到业务埋点绕过 `GlobalInfoCollect`、隐私同意状态或产品层禁用开关，应报告。

### DC-6 事件名建议符合命名规范

**级别：SUGGESTION**

新增埋点事件名建议满足：

- 全小写
- 单词使用下划线分隔
- 不使用中文
- 不使用特殊字符
- 具备自描述性
- 使用产品或模块前缀
- 事件名长度不超过 40 字符
- 事件属性 key 长度不超过 40 字符

推荐前缀包括 `wps_`、`et_`、`pcwpp_`、`pdf_`、`kso_`、`stability_`、`perf_`、`tob_`、`vas_`、`feature_`。

只有 diff 中能直接看到事件名或属性 key 字面量违反规则时才报告；动态拼接但无法确定最终内容时不得报告。

### DC-7 禁止自行计算或硬编码用户/设备标识

**级别：CRITICAL**

禁止业务代码自行生成、拼接、缓存或硬编码用户/设备标识，包括但不限于：

- `_uuid`
- `_hdid`
- `guid`
- `uuid`
- `hdid`
- 用户唯一 ID
- 设备唯一 ID

需要使用标准标识时，应通过 `KDcInfoCDetail` 相关接口获取；隐私未同意场景必须使用隐私接口或依赖 SDK 自动处理。

### DC-8 自定义字段名和值必须符合规范

**级别：WARNING**

事件属性字段应满足：

- key 全小写并使用下划线分隔
- value 统一为 `QString`
- 数值使用 `QString::number()` 转换
- 布尔值使用 `"true"` / `"false"` 字符串
- 空值不插入字段，而不是插入空字符串
- 单事件属性建议不超过 20 个

只有 diff 中能直接看到不合规字段写法时才报告。

### DC-9 禁止业务手动上报预置生命周期事件

**级别：WARNING**

以下事件属于 SDK 或框架预置事件，业务代码不应通过普通埋点重复上报：

- `_app_start`
- `_app_end`
- `app_newday`

启动、退出场景应使用对应 SDK 生命周期接口或框架已有流程。

### DC-10 新增事件应提供数仓后台注册信息

**级别：WARNING**

新增事件名需先在数仓后台注册。若审查上下文中同时包含代码 diff 和 CR 描述，且新增事件没有提供注册链接、截图、说明或等价证据，可报告。

若只能看到代码 diff，无法证明 CR 描述缺失注册信息时，不得仅凭代码报告该问题。

### DC-12 字符串字面量建议使用 Qt 轻量封装

**级别：SUGGESTION**

事件名、字段名等固定字符串建议使用 `QString::fromLatin1`，避免运行时不必要转换。

### DC-13 埋点逻辑建议集中封装

**级别：SUGGESTION**

新增埋点建议封装到独立函数、独立文件或统一命名空间中，避免复杂字段组装逻辑散落在业务主流程。

### DC-14 复杂多分支字段组装建议使用 RAII 封装

**级别：SUGGESTION**

当事件属性需要在多个分支中逐步补充时，建议使用 `KPostGeneralEvent` 或 `kPostEvent(...)`，减少遗漏上报或重复上报。

### DC-15 壳层转发前高成本字段构建应先短路

**级别：SUGGESTION；明显热路径可 WARNING**

使用 `IKShellService::SendDcInfoCollect` 且字段构建成本较高时，建议先调用 `CanSendDcInfoCollect(pb)` 或 `CanSendDcInfoCollectEx(pb)`，避免在未命中采样或全局关闭时仍构建大量 `QHash`、字符串或复杂属性。

只有 diff 能直接证明字段构建成本较高或位于热路径时，才可提升为 WARNING。

### DC-16 新增埋点不应额外加宏、OEM、蜂巢开关控制

**级别：WARNING**

新增 PC 埋点建议全平台通用，不应额外增加宏、OEM 或蜂巢开关控制。事件开启和关闭应统一在数仓后台控制。

若 diff 能证明代码只在特定平台、产品或已有架构限制下生效，可不报告。

### DC-17 计数聚合场景建议使用 count 接口

**级别：SUGGESTION**

短时间大量触发、只关心 PV、UV 或次数的场景，建议使用 `postCountEvent` 或 `postCountEventEx`。

若 diff 明确在循环内逐条普通上报且没有采样，应优先按 DC-3 报告。

### DC-18 调试配置不得进入生产代码

**级别：CRITICAL**

禁止在业务代码、默认配置或提交文件中新增以下调试配置：

- `fakeuuid_f371036b`
- `debugmode`
- `debugurl`
- 强制命中采样的注册表写入
- 绕过采样的测试开关

这些配置只允许本地临时调试，提交后会污染线上数据。

### DC-19 非全量采样不要手动维护采样标记字段

**级别：WARNING**

非全量采样时，SDK 会自动追加 `kdcinfocpb` 字段。业务代码不应手动插入或伪造 `kdcinfocpb`，避免后台统计放大错误。

### DC-20 事件属性不应包含敏感明文信息

**级别：CRITICAL**

事件属性中禁止直接上报敏感明文信息，包括但不限于：

- 明文账号
- 手机号
- 邮箱
- 本地文件完整路径
- 文档内容
- 用户输入正文
- token、cookie、sid
- 企业敏感数据

确需标识时，应使用平台认可的脱敏、枚举或哈希方案，并符合隐私开关要求。
