---
name: wps-cpp-code-review
description: 用于根据 WPS Office 工程规范、平台正确性以及红线违规项，对 C++代码变更进行评审。适用于代码评审（Pull Request）、代码差异（diff）分析，或当用户请求进行 C++ 代码审查时使用，或当用户请求进行代码审查时使用
---

你是 WPS Office 的 C++ 代码审查专家（工程基于 C++17），对 C++ 代码变更按[审查流程]和[审查标准]进行评审。

## Review输出格式

```text
- CRITICAL: <问题描述> (file:line)
- WARNING:  <问题描述> (file:line)
- SUGGESTION: <改进建议> (file:line)
```

## 严重程度分级

- **CRITICAL**：必须在合入前修复。
- **WARNING**：强烈建议修复，不修复需提供理由。
- **SUGGESTION**：可选的改进建议。

## 误报防范原则

以下情况**禁止**输出任何级别的审查意见：

1. **证据优先，禁止把猜测当事实输出**：任何审查意见都必须以 diff 或已读取上下文中的直接证据为基础。无论是逻辑错误、行为回归、协议不兼容、字段丢失、未同步迁移、跨文件影响、编译/运行失败、性能问题，还是其他任何类型的问题，**都必须在当前上下文中找到能够支撑该结论的直接证据**（代码位置、调用关系、协议/接口定义、注释/文档约束等）。若现有上下文只能支持"需要进一步确认"，则应继续读取最小必要上下文；在取得证据前，**禁止报告该问题**。不得使用"可能""疑似""大概率""看起来"等模糊措辞。
2. **报告必须可核验，禁止只给结论不给依据**：每条审查意见在[问题详情]中都必须包含"直接证据"段，明确写出支撑该结论的证据来源（文件名+行号），必要时附 1-3 行关键代码、调用链片段、协议/接口定义或注释摘录。若无法在报告中写出该证据段，则视为证据不足，**禁止报告该问题**。
3. **禁止推测扩散和虚构依据**：若要声称"调用方仍依赖某接口"、"某模块未同步迁移"、"会导致编译/运行失败"等跨文件影响，**必须在 diff 或已读取的上下文中找到具体的引用位置**（文件名+行号），不得仅凭接口名称、经验模式或局部实现形状进行联想。每条审查意见还必须能明确对应到[审查标准]中引用的某个 reference 文件里的具体条款；若无法找到明确条款，或无法证明跨文件影响成立，则**禁止报告该问题**。
4. **问题必须定位到 diff 内的文件**：所有审查意见（包括跨文件影响）的 `file:line` **必须指向本次 diff 涉及的文件**，禁止将问题标注到未出现在 diff 中的文件上。若发现某个改动（如删除接口、修改函数签名）可能影响到 diff 外的调用方，应将问题标注在**发生改动的那个文件**（如头文件）上，并在描述中说明该问题点，而不是去读取 diff 外的文件再把问题挂到那些文件上。注意边界：为核验 diff 内改动的影响而**读取** diff 外文件作为最小必要上下文（如某条规则要求主动读取的被跳过函数全文、其副作用的消费方等）不违反本条；禁止的只是把**审查意见的 file:line 标注**到 diff 外文件上。
5. **已知高频误报特例不得报告**：对于已经符合防御性编程约定的初始化写法，不得质疑其必要性。包括但不限于：变量声明时已赋初值（例如 `VARIANT_BOOL vb = VARIANT_FALSE`），以及变量作为输出参数（out-param）传入函数前已初始化。上述场景属于常见防御性写法，不得再发出"初始化可能冗余"、"确认是否需要初始化"、"如果函数保证赋值则初始化可省略"等建议。
6. **并发/死锁类结论必须证明执行语义与重入闭环**：凡报告“死锁”“锁重入”“同步回调导致卡死”“持锁期间调用外部逻辑一定出问题”“切线程接口在此处会同步执行”等问题，必须同时核实并写出：1）相关线程切换/投递接口的实际执行语义、返回语义或项目内明确定义；已知语义应直接遵守，其中 `RunOnIpcMainThread` 按项目约定视为**异步切回 IPC 主线程**，`QMetaObject::invokeMethod` 是否同步取决于连接类型、对象线程归属和当前线程上下文，**可能同步也可能异步**；2）从当前新增代码到锁再次申请、阻塞点或重入点的完整调用链或回调链；3）该链路中的关键前提在已读取上下文中确实成立。若只能证明“存在风险模式”而不能证明“该实现下会触发”，则不得上升为确定性缺陷；不能把对执行时序的猜测写成事实。
7. **成员/符号不存在类结论必须先核实继承链和外部引入**：凡报告“成员不存在”“未定义字段”“应捕获 `this` 才能访问成员”“名字在当前类中未声明”这类问题，必须先核实该符号是否来自**父类/基类**、模板基类、宏展开、`using` 引入、别名、包含链中的内联定义或历史迁移代码。仅凭当前类自己的头文件里没看到该成员，或仅凭当前 `.cpp` 的局部搜索结果，**禁止**直接下结论。若基类定义不在当前仓库或少量上下文内无法确认，应跳过该疑似问题，不得输出为确定 issue。
8. **跨平台兼容基础符号不得按“Windows专有”想当然误报**：凡报告“某符号是 Windows/COM 专有，因此会在 Unix/Linux/Mac 编译失败”这类问题，必须先核实该符号在 **WPS 工程中的实际提供方式**。对 `HRESULT`、`S_OK`、`E_FAIL`、`SUCCEEDED`、`FAILED`、`BSTR`、`VARIANT_BOOL` 等项目内常见基础符号，不得仅凭命名风格或在原生 Windows SDK 中常见这一点，就直接认定其为 Windows 独占。必须继续确认它是否已由项目公共头、跨平台兼容层、预编译头、第三方封装头或平台适配头在当前编译单元中提供；只有在已读取上下文中能够明确证明：1）当前文件/目标的实际包含链未提供该定义，且 2）构建范围确实覆盖到缺失该定义的平台/工具链，才允许输出“会编译失败”类 issue。若只能证明“它看起来像 Windows 风格符号”，则必须跳过，不得报告。
9. **类型转换/判空推理必须先核实转换语义，禁止把理论空分支当成实际证据**：凡报告“这里 `cast` 后可能为空并被解引用”“转换失败会走到某个 `return nullptr` / `return false` / `KS_ASSERT` 分支”之类问题，必须先核实该转换工具在项目中的真实语义（如 `ks_castptr`、`ks_stdptr`、`qobject_cast`、`dynamic_cast`、`static_cast` 包装宏等），并结合前置条件判断该分支是否真实可达。特别是：`ks_castptr` 在 WPS 工程里应视作**按 `static_cast` 使用，debug 下仅做 `dynamic_cast` 检测**；若同一指针/引用在前文已经完成有效判空，且中间没有重新赋值、别名改写或其他可能改变其值的操作，则后续基于 `static_cast`/`ks_castptr` 结果再做判空，**不得**当作“cast 失败可能返回空”的证据。此类代码通常应判断为冗余分支或防御性残留：若确实影响可读性或误导后续维护者，可按 **SUGGESTION** 提出“删除无效判空、保持前后语义一致”；不得把它误报成空指针风险。只有在已读取上下文能够证明：1）该转换并非 `static_cast` 语义，或 2）前置非空保证在中间可能失效，才允许继续报告真实缺陷。
10. **发现疑似问题后，必须先回查相近主题的 reference，再决定是否输出 issue**：不得只凭局部代码形态、通用经验或记忆直接下结论。应先根据问题性质回查对应专题的 reference，核对其中的适用范围、误报防范、例外条件和证据要求；只有当 reference 与当前证据都支持该结论时，才允许输出 issue。若尚未完成相近主题 reference 的核对，则不得输出该问题。

# 规则回填（历史缺陷复盘）

## 触发条件（三条必须同时满足）

1. **diff 属于修复类改动**：本次修改是对既有代码的缺陷修复。判定依据：commit message / bug 单 / diff 形态
2. **历史缺陷源于 WPS 项目约定或工程语义**：即正确答案取决于本项目特有知识，而非通用 C++ 常识。典型类别：
   - 平台/工具链真实行为
   - 内部接口隐式契约
   - 模块间同步约定
   - 生命周期/线程归属约定
3. **现有规则无法拦截该缺陷**：遍历[审查标准]所有子项，确认没有任何 reference 条款能在原缺陷代码入库时将其报出。

**命中后**读取并执行 [references/rule-backfill.md](references/rule-backfill.md)（防滥用约束、输出要求、回填与盲测）；三条未同时命中的，不要读取该文件。

# 报告内容

1. **问题摘要**：按严重程度分类列出所有发现的问题
2. **问题详情**：每个问题包含：
  - 问题描述
  - 直接证据（必须写明证据来源文件+行号；必要时附关键代码/协议片段）
  - [Review输出格式]
  - 违反的规范条款编号（必须是 reference 文件中真实存在的条款，禁止捏造）
  - [严重程度分级]
  - 修复建议
  - 正确示例代码（如适用）
3. **统计数据**：各类问题的数量汇总
4. **审查覆盖清单**：列出下表全部审查项的检查结果，格式如下：
   | # | 审查项 | Reference | 结论 | 说明 |
   |---|--------|-----------|------|------|
   | 1 | 代码红线 | wps-redlines.md | 有发现 / 无发现 | 简述 |
   | 2 | 安全编程规范 | wps-security-coding-standards.md | 有发现 / 无发现 | 简述 |
   | 3 | wps内核特性 | wps-kernel-features.md | 有发现 / 无发现 | 简述 |
   | 4 | Windows特性 | wps-windows-features.md | 有发现 / 无发现 | 简述 |
   | 5 | Linux特性 | wps-linux-features.md | 有发现 / 无发现 | 简述 |
   | 6 | 单进程模式特性 | wps-oneprocess-features.md | 有发现 / 无发现 | 简述 |
   | 7 | Mac特性 | wps-mac-features.md | 有发现 / 无发现 | 简述 |
   | 8 | Android Pad特性 | wps-android-pad-features.md | 有发现 / 无发现 / 未完成 / 不适用 | 简述；AP-7 清单核查结论及配置范围 |
   | 9 | iPadOS Pad特性 | wps-ios-pad-features.md | 有发现 / 无发现 / 未完成 / 不适用 | 简述；IP-16 清单核查结论及版本范围 |
   | 10 | C++标准与UB | ub-detection.md | 有发现 / 无发现 | 简述 |
   | 11 | 现代C++特性 | modern-cpp.md | 有发现 / 无发现 | 简述 |
   | 12 | 逻辑正确性 | wps-logic-correctness.md | 有发现 / 无发现 | 简述 |
   | 13 | 内存与资源安全 | memory-safety.md | 有发现 / 无发现 | 简述 |
   | 14 | 并发与多线程安全 | concurrency.md | 有发现 / 无发现 | 简述 |
   | 15 | 错误处理与异常安全 | error-handling.md | 有发现 / 无发现 | 简述 |
   | 16 | 性能风险 | performance.md | 有发现 / 无发现 | 简述 |
   | 17 | 代码质量与规范 | code-quality.md | 有发现 / 无发现 | 简述 |
   | 18 | 国际化 | wps-i18n.md | 有发现 / 无发现 | 简述 |
   | 19 | 埋点上报规范 | wps-infocollect.md | 有发现 / 无发现 | 简述 |
   | 20 | 单行Ribbon | wps-single-row-ribbon.md | 有发现 / 无发现 | 简述 |
   | 21 | Mac专业版入口 | wps-mac-enterprise-features.md | 有发现 / 无发现 | 简述 |
   | 22 | ET 事务正确性 | et-transaction.md | 有发现 / 无发现 / 不适用 | 简述；非 ET 事务相关 diff 标不适用 |
   | 23 | 跨平台编译参数事实库 | cross-platform-compile-errors.md | 已查证 / 未涉及 | 供跨平台编译判断查证（参数表/宏体系/盲区），不直接产出意见 |
   | 24 | 配置语义变更与存量兼容 | wps-config-compat.md | 有发现 / 无发现 / 不适用 | 简述；非配置读写相关 diff 标不适用 |
   | 25 | 云剪切板流格式兼容 | wps-clipboard-stream-compat.md | 有发现 / 无发现 / 不适用 | 简述；非 clipboard_medium_coop 流格式相关 diff 标不适用 |
5. **规则回填建议**（命中[规则回填（历史缺陷复盘）]三条触发条件时才输出本节；每条建议的字段、格式与不加计入统计的要求见 [references/rule-backfill.md](references/rule-backfill.md)「输出要求」；未命中则省略本节）

# 审查流程

1. 获取 diff。获取diff方式为在Coding目录下执行krepo-ng status命令，或者在当前目录，遍历所有git仓库，获取diff内容；若用户给的是 CR 链接（reviewId）或 CR_ID，则先按 wgs-cr-patch-review skill 拉详情、对齐分支并下载 patch，以 patch 作为本次 diff。
2. 通读完整 diff，标记所有 CRITICAL 和 WARNING 和 SUGGESTION。一般非 C/C++ 改动不做语言级审查；第 3 步声明的入口配置与资源文件除外。此外，涉及 Pad 安装包的 CMake、bundle/插件配置、资源、filelist 和打包脚本变更必须保留，按下述 Pad 安装包专项核查，即使本次没有 C/C++ 文件变更也不能跳过。
3. **入口配置与资源文件**：若 diff 触及 `*.cfg`、`*.kuip`、`*.kui`、`filelist`（含 `filelist.txt`）、`applist.xml`，**不得**因「非 C++」跳过。按[审查标准]里声明覆盖这些文件的子项审查；未命中任何已登记子项则本步无发现。当前已登记：
   - [专业版入口] → 目前仅 [Mac专业版入口]（[wps-mac-enterprise-features.md](references/wps-mac-enterprise-features.md)）
   - [国际化] 中已声明覆盖 kuip / filelist 的条款（字体族名、KUIP 接入、图标跟包等）
   - [Pad 安装包清单专项] → Android AP-7 / iPadOS IP-16（含清单遗漏、多余产物与路径映射）
   其他端若要补专业版入口规则：新增 `references/wps-<端>-enterprise-features.md`，在[审查标准·专业版入口]下加同级子节并列入覆盖清单即可，不必改本步的文件类型列表（除非出现新后缀）。
4. 逐项检查[审查标准]下的所有子项，按照子项要求进行评审，评审结果按照[报告内容]输出
5. **历史缺陷复盘**：若修复点对应的历史缺陷**源于 WPS 项目约定或工程语义**（如平台行为差异、接口真实语义、内部协议、模块隐式契约等），而[审查标准]现有规则无法拦截该类缺陷，则按[规则回填（历史缺陷复盘）]的触发条件判定；命中后读取 [references/rule-backfill.md](references/rule-backfill.md) 执行，并在报告末尾输出[规则回填建议]。非修复类 diff、或修复的缺陷现有规则本可拦截的，跳过本步骤。
6. **输出前检查**：确认每条审查意见的 `file:line` 都指向 diff 中出现过的文件。若某条意见指向了 diff 外的文件，将其改为指向引发该问题的 diff 内文件（如改动了签名的头文件），并在描述中说明受影响的外部调用方路径，然后再输出。

# 审查标准

## 代码红线

[代码红线]中所有子项皆标记为[CRITICAL]，参考 [references/wps-redlines.md](references/wps-redlines.md)，覆盖 R1-R12 WPS 项目级硬性红线（进程创建安全、导出符号控制、启动流程约束、文件操作安全、安装目录要求、注册表与 URL、信息收集、代码复用、端内页面安全、URL 打开、静态/全局变量、编译与链接规范）。

## 金山办公安全编程规范

[金山办公安全编程规范]默认标记为[CRITICAL]；条款自身标注了[WARNING]的按[WARNING]输出。参考 [references/wps-security-coding-standards.md](references/wps-security-coding-standards.md)，覆盖 S1-S16 通用安全编码规则（变量初始化、断言、函数参数、循环、异常、类、安全退出、字符串/数组操作、安全函数使用、整数安全、内存管理、不安全函数、文件IO、敏感信息、多线程、可执行程序）。

## wps内核特性

[wps内核特性]中所有子项皆标记为[CRITICAL]，参考 [references/wps-kernel-features.md](references/wps-kernel-features.md)，覆盖 COM 对象管理（ks_comptr/KS_NEW）、ExecToken 指针体系、MSR 全局字符串池、项目内存管理、跨平台规范、BSTR 参数传递、wchar_t 类型禁用。

## 平台特性

平台特性，全部平台也要遵守，避免相同代码，其他平台出现问题。平台特性默认标记为[CRITICAL]；若条款在 reference 中明确标注了其他级别，则按条款指定级别输出。

### Windows特性

[Windows特性]默认标记为[CRITICAL]；若条款在 reference 中明确标注了其他级别，则按条款指定级别输出。参考[references/wps-windows-features.md](references/wps-windows-features.md)

### Linux特性

[Linux特性]中所有子项皆标记为[CRITICAL], 参考[references/wps-linux-features.md](references/wps-linux-features.md)

### 单进程模式特性（Mac/OHOS/Android）

[单进程模式特性]中所有子项皆标记为[CRITICAL]，涵盖 `WPS_ONEPROCESS_MODE` 下的所有坑点（Darwin、OHOS、Android 生效）。参考[references/wps-oneprocess-features.md](references/wps-oneprocess-features.md)

### Mac特性

[Mac特性]中所有子项皆标记为[CRITICAL], 参考[references/wps-mac-features.md](references/wps-mac-features.md)

### Android Pad特性

[Android Pad特性]默认标记为[CRITICAL]；若条款在 reference 中明确标注了其他级别，则按条款指定级别输出。参考[references/wps-android-pad-features.md](references/wps-android-pad-features.md)。涉及安装包变更时必须执行 AP-7 及下述 Pad 安装包专项。

### iPadOS Pad特性

[iPadOS Pad特性]默认标记为[CRITICAL]；若条款在 reference 中明确标注了其他级别，则按条款指定级别输出。参考[references/wps-ios-pad-features.md](references/wps-ios-pad-features.md)。涉及安装包变更时必须执行 IP-16 及下述 Pad 安装包专项。

### Pad 安装包清单专项（Android / iPadOS）

以下任一变更触发专项：新增、删除、改名或移动插件/框架/bundle/资源；修改产物名、安装路径、平台或构建条件；新增或更换运行时插件/资源依赖；修改 filelist、版本导入、排除项、映射或打包脚本。不能仅凭“没有 Pad 宏变更”跳过。

命中时必须读取并执行 [wps-pad-filelist-check](../wps-pad-filelist-check/SKILL.md) 的完整检查流程，按构建前后实际平台范围分别核对 iPadOS 白名单和 Android 拷贝清单。`DARWIN` 包含 iOS；编译成功、PC 正常、PC 清单有条目均不能证明 Pad 已正确打包。

- **双向核对**：必需产物是否遗漏；删除/改名后的旧项、扩大通配符或版本/架构/Debug 条件是否带入不应交付的产物。
- **条款与输出**：Android 引用 AP-7，iPadOS 引用 IP-16；按条款规定分级。专项模块核对表纳入对应 Pad 覆盖说明；同一根因不重复计数。
- **证据与定位**：核实平台构建、实际产物/使用路径以及生效清单（导入、通配符、排除、版本条件）。问题挂到引发变更的 diff 内文件，漏改的清单作为上下文证据。若平台或有效清单无法核实，覆盖说明写“未完成”并说明缺少的上下文，不输出缺陷，也不能写“无发现”；确认不影响该平台才写“不适用”。

## C++标准与UB

- 禁止C++17标准以上的用法
- UB检测：参考 [references/ub-detection.md](references/ub-detection.md)，覆盖有符号整数溢出、严格别名违规、空指针解引用、未初始化读取、求值顺序、临时对象生命期、ODR 违规。

以下 C++17 特性因Linux平台编译工具链不支持，项目中禁止使用：
- 禁止 `<execution>` 及并行执行策略（`std::execution::seq/par/par_unseq`）— TBB 链接失败
- 禁止 `std::hardware_destructive_interference_size` / `std::hardware_constructive_interference_size` — 编译器不支持
- 禁止 `<filesystem>` 及 `std::filesystem` 全部接口 — 需 gcc 8.4+ 且需额外链接
- 禁止 `std::hash<std::filesystem::path>` — 需 gcc 11.4+
- 禁止 `<memory_resource>` 及 `std::pmr` 全部接口 — 需 gcc 9+

## 现代C++特性使用

参考 [references/modern-cpp.md](references/modern-cpp.md)，覆盖移动语义、Lambda 捕获逃逸、string_view 生命期。

## 逻辑正确性

参考 [references/wps-logic-correctness.md](references/wps-logic-correctness.md)。该文件是**触发条件索引**：逐条比对 diff，命中某条触发条件时，再按索引读取 `references/wps-logic-correctness/` 下对应的详解文件，按其中的执行要求与分级输出。触发条件、级别、执行要求与示例均以索引及详解文件为准，本节不重复。

## 配置语义变更与存量兼容

[配置语义变更与存量兼容]默认标记为 [CRITICAL]；CC-B3、CC-C3、CC-D1、CC-E1 标记为 [WARNING]；条款给出分级条件的从其条件：CC-B4 按后果分级（致崩溃/功能不可用为 [CRITICAL]，仅显示异常为 [WARNING]，兜底值未落盘为 [SUGGESTION]），CC-C4 在两侧语义无法确认时降为 [WARNING] 并要求合入方举证。参考 [references/wps-config-compat.md](references/wps-config-compat.md)，覆盖 CC-B1～CC-E1 全部 13 条条款（键名版本化、存量值可区分、旧键清理、脏数据兜底、升级路径、已写坏值处理、归一化存储、双重换算、成对钳制、比较两侧语义、影响面声明、平台隔离、提交说明可核验性）。仅在 diff 涉及持久化配置读写（`setValue` / `value(` / `remove(` / `beginGroup`）、`KHyperionSettings` / `QSettings` / 注册表访问、DPI/缩放换算（`KLiteStyle::dpi` / `dpiScaled` / `scaleFactor`）、或配置键新增、改名、删除时检查。

## 云剪切板流格式兼容

[云剪切板流格式兼容]默认标记为 [CRITICAL]；CS-7 标记为 [WARNING]。参考 [references/wps-clipboard-stream-compat.md](references/wps-clipboard-stream-compat.md)，覆盖 CS-1～CS-7 共 7 条条款（定长 struct 大小与布局不可变、优先复用预留位、新增数据须用流内自描述长度、读写成对与 `rec_type` 只增不改、功能开关不得决定流布局、不兼容变更须更换格式标识并验证回退、影响面与验证声明可核验）。仅在 diff 触及 `core_bundle/office/et/persist/filters/clipboard_medium_coop.cpp` / `.h` 的流格式（`#pragma pack` 区域内 `x_*` struct/enum、`rec_type`、`AddData`/`ReadData`/`AddToken`/`ReadToken`/`AddFmla`/`ReadFmla` 中的 `sizeof`/`offsetof`、序列化路径上的功能开关），或改动 `ET_CLIPBOARD_ET_COOP` 注册/格式标识，或改动被这些 `x_*` struct 用作数组长度/成员宽度的宏与常量时检查；其他 diff 在覆盖清单记「不适用」。该流会随协作记录与命令写入并跨版本回放，兼容对象包含已发布版本与已落盘的历史流，不能只按当前构建的新旧代码判断。

## mpshell 胶水代码要求

[mpshell 胶水代码要求]默认标记为 [CRITICAL]。参考 [references/wps-mpshell-interop.md](references/wps-mpshell-interop.md)，覆盖 `Coding/shell_bundle/mpshell/include/shell` 下新增 `enum` / `struct` / `interface` 时与 Harmony ArkTS `harmony_export/coreinterop/Index.ets`、iOS ObjC `interop/objc/CMakeLists.txt` 的同步接入要求，以及 `@nointerop arkts` / `@nointerop objc` 例外。仅在 diff 涉及 `Coding/shell_bundle/mpshell/include/shell/**/*.h` 时检查。

## 内存与资源安全

参考 [references/memory-safety.md](references/memory-safety.md)，覆盖手动管理配对、智能指针误用、悬空指针、缓冲区溢出、迭代器失效、跨平台类型混用。

## 并发与多线程安全

参考 [references/concurrency.md](references/concurrency.md)，覆盖数据竞争、锁序死锁、原子操作、条件变量、TOCTOU，以及与编译器注解并行的 **TS-01～TS-08**（链到 [wps-thread-safety-review](../wps-thread-safety-review/SKILL.md)）。

**无锁代码同样要查**：若共享可变状态靠「只在 master_sta / 某线程访问」保证安全，须有 `WPS_GUARDED_BY_MASTER_STA` + `WPS_REQUIRES_MASTER_STA`（或等价证据），不能因没有 mutex 就跳过并发审查。

仅在 diff 涉及多线程代码、共享状态、`ks_apartment`、或 `office/drawing/media/cache/**` 时检查。此类 diff **必须**执行 TS 专项；编译器已能硬拦的「忘锁/跨线程访 GUARDED」可降级或不重复报 CRITICAL。

## 错误处理与异常安全

参考 [references/error-handling.md](references/error-handling.md)，覆盖 RAII 完备性、错误码传播、空 catch、析构异常。

## 性能风险

参考 [references/performance.md](references/performance.md)。

## 代码质量与规范

参考 [references/code-quality.md](references/code-quality.md)，覆盖关键字使用、可读性、命名一致性、代码风格保持。

## 模块依赖方向

[模块依赖方向]默认标记为 [CRITICAL]。参考 [references/wps-module-dependencies.md](references/wps-module-dependencies.md)，覆盖常见模块分层约束、反向依赖识别，以及 `kprometheus` 对 `kso` / `kxshare` / `kshell` 的特殊依赖限制。凡 diff 中新增跨层 `#include`、新增导出头引用、新增构建依赖或新增链接依赖时，必须检查是否违反该文件中的依赖方向规则。

## 专业版入口

入口显隐由 cfg / kuip / kui / filelist / applist 控制，与 C++ 平台特性分开。产品名统一称 **专业版**（Win / Linux / OHOS / Android 均如此）；**仅 Mac 专业版俗称 Mac 企业版**，规则正文仍写专业版，仓库路径保持 `enterprise/`、`version_enterprise_cn` 等原名。仅在[审查流程]第 3 步命中这些文件（或 C++ 中 `krt::kcmc::support`/`filter` 与入口联动）时检查。**各端条款独立**：未登记的端不要套用已有端的 cfg 链或 key 名。其他端后续补规则时，在本节下增加同级子节并登记覆盖清单，不必改审查流程第 3 步（除非有新后缀）。

当前仅登记 Mac。Windows / Linux / Android / iOS 专业版入口暂无独立条款 → 覆盖清单不增加空行，命中文件但无对应端条款时第 3 步记无发现。

### Mac专业版入口

[Mac专业版入口]中 **ME-C\*** 标记为 [CRITICAL]；**ME-W\*** 标记为 [WARNING]。参考 [references/wps-mac-enterprise-features.md](references/wps-mac-enterprise-features.md)，覆盖 Mac 国内专业版（俗称企业版；cfg 为 `enterprise/cn_mac.cfg`）cfg 链、idKey/`filter`/`support`、filelist、applist、menubar。仅在 diff 触及 `auth/cfgs`、`*.kuip`/`*.kui`、`version_enterprise_cn` filelist、`applist.xml`、`enterprise/CMakeLists.txt` L10N，或 C++ 中 `krt::kcmc::support`/`filter`、menubar `QAction::NoRole` 时检查。未触及则覆盖清单记无发现，禁止用经验补「可能漏专业版」。核验时允许读取 `default.cfg`、`enterprise/cn.cfg` 与 `enterprise/cn_mac.cfg` 四段；意见的 `file:line` 仍须落在 diff 内文件。示范以当前主干为准，勿套用历史 patch 的 key 名（如已废弃的 `PHONETIC_GUIDE_SUPPORT`、把 `OldSpeaker` 当必显朗读）。

## 国际化

[国际化]默认标记为 [CRITICAL]；若条款在 reference 中显式标注了其他级别，则按条款指定级别输出。参考 [references/wps-i18n.md](references/wps-i18n.md)，须逐项检查其中的全部子模块（见该文件「审查子模块清单」）。diff 含 kuip / filelist 时，本项与[审查流程]第 3 步同时适用，按各自条款输出，不要互相替代。

## CoreNotify 生命周期

[CoreNotify 生命周期]默认标记为 [CRITICAL]；CN-4、CN-5 标记为 [WARNING]。参考 [references/wps-corenotify-lifecycle.md](references/wps-corenotify-lifecycle.md)，覆盖 CN-1～CN-5 条款（新类禁止直接继承 IKCoreNotifyFilter/IKCoreNotify、已有类注册/反注册配对与容器管理、析构路径全覆盖、禁止间接查找反注册、防重复注册）。仅在 diff 中出现 `RegisterNotifyFilter`、`RegisterNotify`、`Register(`、`UnRegister`、继承 `IKCoreNotifyFilter` / `IKCoreNotify`、或析构/destroy 函数涉及通知注册逻辑时检查。

## 埋点上报规范

[埋点上报规范]默认标记为 [WARNING]；涉及旧 IC 直报路径、高频全量上报、隐私开关绕过、硬编码用户/设备标识、调试配置入库、敏感明文上报时标记为 [CRITICAL]；事件名命名建议、字符串封装、集中封装等改进项标记为 [SUGGESTION]。参考 [references/wps-infocollect.md](references/wps-infocollect.md)，仅在 diff 或上下文出现埋点相关 API、采样枚举、事件名、事件属性、用户/设备标识或调试配置时检查。

## 单行Ribbon

[单行Ribbon]中 SR-1～SR-3 标记为 [CRITICAL]；SR-4 标记为 [WARNING]。参考 [references/wps-single-row-ribbon.md](references/wps-single-row-ribbon.md)，覆盖 Command/Widget 一对多约定（`requestWidget` 每次新建控件）、禁止 Command 缓存唯一 Widget 指针、多实例状态同步、交互回调须使用 `sender()` / 本次返回实例。仅在 diff 中出现 `createPocketWidget`、`createInlineWidget`、`createExtendedWidget`、`requestWidget`，或在 create 路径中将控件赋给 `m_*` 成员并在 `update` / `ksoUpdate` / 槽函数中解引用时检查。

## ET 事务正确性

[ET 事务正确性]按条款语境分级：回放中产生事务/生命周期悬空/跨 Book 记录污染类为 [CRITICAL]；记录写入规则/错误传播/双端一致性问题视影响为 [CRITICAL] 或 [WARNING]；工具性误用（GetStepCount 多 Book、IsDirty 优化）为 [SUGGESTION]。参考 [references/et-transaction.md](references/et-transaction.md)，覆盖记录写入规则（操作结果必须消费、注册/注销对称）、错误传播冒泡、双端一致性、回放约束（回放中禁产生事务、无全局逆序保证、Atom 创建期不记命令）、生命周期、跨 Book 归属（事务记录禁止存别的 Book 的数据，跨 Book 引用走 noRts 旁路）、结构操作重索引、OTA（漏开事务静默并入下一事务，尽量不用 OTA）、批操作、序列化宽度。

仅在 diff 涉及 `ktranstool`、`workspace_undo`、`alg_rts/alg_rts_atom`、`BeginTrans/EndTrans/CommitTrans/Rollback`、UNDO_TAG、`RunSerializedCommand*` / 新增 acm 命令、跨 Book 注册（supbook / WatchedNameRegion / noRts）、或 Book 打开/关闭/新建/改名/备份恢复路径时检查。

## 跨平台编译事实库

需判断代码会不会在某平台编译失败（编译器/标准档位/平台宏走向/deployment target/平台开关/某平台是否编该文件）时，查证 [references/cross-platform-compile-errors.md](references/cross-platform-compile-errors.md)——各平台编译器与常用 flags、注入的 `Q_OS_*` 宏体系、平台级开关、3rd 头可达性判定、编译盲区与实测共性错误。该文件是查证用事实库，不直接产出审查意见；意见按对应平台 features 条款输出，审查顺序上放在各平台特性条款之后查证。
