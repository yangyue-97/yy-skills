# 云配置开关生命周期（preload / 非 preload）

> 触发条件见 [wps-logic-correctness.md](../wps-logic-correctness.md)「云配置开关生命周期（preload / 非 preload）」。

**背景**：WPS 云配置体系存在两类开关读取接口，生命周期语义不同：

- **预读开关（preload）**：`GeneralPreloadBoolSwitch` / `GeneralPreloadU32Switch`（`ICloudSettings`，定义见 `office/et/include/etcore/et_core_param.h`）。值在 `KAppCloudSettings` **构造时**从 KCC 蜂巢缓存一次性加载进 `std::array` 成员（`loadGeneralPreloadValueFromConfig`，kcloudsettings.cpp），后续任何时刻读取均安全。
- **非预读开关**：`GeneralBoolSwitch` / `GeneralU32Switch`。由 `KWorkspace` 侧访问器（如 `IsEnableCalcTBBTaskPool`）以 `static bool enable = [](..){..}(this);` **进程级缓存**首次读取结果。首次读取发生在 KCC 初始化之前时，取到 defaultValue 并**永久固化**，云端配置永不生效。

**违规判定**：

1. **语义无关复用**：新功能守卫复用语义不相关的既有开关 key。应新增独立 key。判定依据：开关 key 的 KCC 路径/名称与守卫的功能目的无对应关系，且 commit message 中功能目的与被复用开关名指向不同功能。
2. **早期路径读取非预读开关**：在 KCC 初始化时序未确认的早期路径（设置加载、对象构造期、静态初始化）调用非 preload 的 `GeneralBoolSwitch`/`GeneralU32Switch`，且结果被 static/进程级缓存。表现：开关「云端配置了但一直不生效」，且连带污染该开关的其它消费方（原本应生效的场景也读到固化的 false）。应改用 preload 系列 + 在 ConfigItem 数组登记。

**审查执行要求**：当触发条件满足时，必须完成以下核验步骤，不得仅凭判定条文的字面匹配下结论：

1. **违规 1 核验（语义比对 + 消费方枚举）**：
   a. 读取 commit message 中的功能目的；
   b. 在 kcloudsettings.cpp 的 ConfigItem 数组中找到被复用开关的条目，取其 KCC key / KCC 路径，与功能目的做语义比对（名称指向的功能 vs 守卫要控制的功能）；
   c. 搜索该开关访问器（或 `GeneralBoolSwitch(该key)`）的**全部既有调用点**，列出消费方清单。只要存在「属于被复用开关原功能、需要独立生效」的其它消费方，即构成连带污染证据，须在问题详情中列出（文件+行号）。
   d. 仅当被复用开关与本功能语义同源、或本功能是其原功能的从属行为时才可放过；「碰巧默认值相同」「云端一起开」不构成放过理由。
2. **违规 2 核验（时序举证方向）**：
   a. 沿新调用点向上追调用链（谁、在什么阶段首次触发该读取）；
   b. 与 `KAppCloudSettings` 构造 / KCC 初始化时序对照。**举证责任在放过方**：只有当调用链能够闭环证明「首次读取必然发生在 KCC 就绪之后」时才可放过；
   c. 调用链无法闭环证明时序的（如触发点在设置加载期、文档导入期、对象构造期等早期阶段，或依赖运行时事件顺序），**必须**按 WARNING 报出「早期固化风险，时序未确认」，要求合入方补充时序证明或改用 preload 开关；不得以「查不到证据」为由沉默放过。

**分级**：

- 命中违规 1 或 2，证据链完整（连带污染消费方可列出，或固化时序可证明）→ **CRITICAL**
- 违规模式命中但时序/消费方证据无法闭环 → **WARNING**（须写明缺口，要求合入方举证）
- 被守卫功能为崩溃缓解 / 数据保护类（失效导致线上崩溃回归或数据损失）→ 就高报出，不得降级
