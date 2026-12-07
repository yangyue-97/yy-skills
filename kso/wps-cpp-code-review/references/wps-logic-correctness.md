# D1 逻辑正确性 — 触发条件索引

本文件只保留各审查项的**触发条件**，作为路由入口：命中某条触发条件时，再读取 [wps-logic-correctness/](wps-logic-correctness/) 下对应的详解文件（详解文件不含触发条件，正文开头均回指本文件；执行要求、分级、示例均在详解文件中）。

## 接口契约变更的传播影响

**审查触发条件**：diff 中修改了函数签名（参数增删、默认值变更、返回值语义变更、模板参数变更）或修改了 enum/常量的含义。

→ 详解：[wps-logic-correctness/interface-contract-changes.md](wps-logic-correctness/interface-contract-changes.md)

## 条件逻辑错误

**审查触发条件**：diff 中涉及 if/else、逻辑运算符（&&/||/!）、三目表达式、或将条件提取为变量/函数。

→ 详解：[wps-logic-correctness/condition-logic.md](wps-logic-correctness/condition-logic.md)

## 状态机与对象生命周期一致性

**审查触发条件**：diff 中修改状态枚举值、添加/删除状态转移路径、修改对象的初始化或销毁逻辑、或修改组件的创建/注册/注销流程。

→ 详解：[wps-logic-correctness/state-machine-lifecycle.md](wps-logic-correctness/state-machine-lifecycle.md)

## 数据流完整性

**审查触发条件**：diff 中修改了变量赋值链、函数调用链、或在控制流分支中增删了赋值语句。

→ 详解：[wps-logic-correctness/data-flow-integrity.md](wps-logic-correctness/data-flow-integrity.md)

## 循环逻辑

**审查触发条件**：diff 中修改循环体、循环条件，或向循环内添加/移除 break/continue/return。

→ 详解：[wps-logic-correctness/loop-logic.md](wps-logic-correctness/loop-logic.md)

## 代码变更的行为等价性

**审查触发条件**：diff 标注为 refactor/fix/optimize，或涉及代码搬移、函数提取、逻辑合并。（其中的「平台守卫移除」与「平台分叉宏拆除」两个子场景有各自独立的触发条件，见下方两条。）

→ 详解：[wps-logic-correctness/behavior-equivalence.md](wps-logic-correctness/behavior-equivalence.md)

## 平台守卫移除导致类首次在新平台上激活

**审查触发条件**：diff 中出现以下任意一项：

- 条件守卫从 `if (isWindowsOS() && cond)` 改为 `if (cond)`，或删除 `#ifdef Q_OS_WINDOWS` / `#ifdef _WIN32` 包裹
- CMakeLists 新增 `if(OS_MAC)` / `if(APPLE)` 资源块，表明某模块首次在 Mac 上激活
- 其他形式的平台范围扩展，使某个类/代码路径**首次**在 Mac/OHOS/Android 上运行

→ 详解：[wps-logic-correctness/platform-guard-removal.md](wps-logic-correctness/platform-guard-removal.md)

## 平台分叉宏拆除须回溯原入库提交

**审查触发条件**：同时满足以下两项：

- diff 删除或放宽平台编译宏：`#ifdef Q_OS_*` / `X_OS_*` / `_WIN32` / `APPLE` / `Q_OS_DARWIN` 等
- 守卫内外（或 `#else` 两侧）实现本来不同（连接类型、锁、线程模型、API 替换、同步/异步等），而不是同一套代码外套了空 `#ifdef`

**不触发**：守卫内外逻辑本就相同、只删冗余宏；或拆除宏后保留了原平台较严的那一侧（例如把 mutex 推到全平台，但 iOS 仍保持 DirectConnection）。

→ 详解：[wps-logic-correctness/platform-fork-macro-removal.md](wps-logic-correctness/platform-fork-macro-removal.md)

## 函数调用参数顺序

**审查触发条件**：diff 中有函数调用，且被调用函数存在多个类型相同或相容的参数。

→ 详解：[wps-logic-correctness/argument-order.md](wps-logic-correctness/argument-order.md)

## 数值语义与单位一致性

**审查触发条件**：diff 中出现数值计算、数值传递或数值比较，尤其是跨函数/跨模块传递数值时。

→ 详解：[wps-logic-correctness/numeric-semantics.md](wps-logic-correctness/numeric-semantics.md)

## 函数命名与实现一致性

**审查触发条件**：diff 中新增或修改了函数实现，或修改了函数名。

→ 详解：[wps-logic-correctness/function-naming.md](wps-logic-correctness/function-naming.md)

## 宏展开的逻辑陷阱

**审查触发条件**：diff 中新增或修改了宏定义（`#define`）。

→ 详解：[wps-logic-correctness/macro-pitfalls.md](wps-logic-correctness/macro-pitfalls.md)

## 散弹判空与容错补丁（NG）

**审查触发条件**：diff 新增或移动 `if (!p) return`、`if (!p) continue`、`KS_CHECK_*` 包住原先的解引用，或提交说明含「简单容错」「判空」「降 dump」「对原有业务逻辑无影响」。

→ 详解：[wps-logic-correctness/null-check-ng.md](wps-logic-correctness/null-check-ng.md)（NG-C1/C2 为 CRITICAL；NG-W1～W4 为 WARNING；NG-S1 为 SUGGESTION）

## 失败处理链闭环

**审查触发条件**：diff 新增或修改容错、判空、失败早退、降级兜底逻辑（与「散弹判空与容错补丁（NG）」同源，命中 NG 触发条件时一并检查）。

→ 详解：[wps-logic-correctness/failure-chain-closure.md](wps-logic-correctness/failure-chain-closure.md)

## 守卫/跳过类变更的职责保全审查（GR）

**审查触发条件**：diff 中出现以下任意一项：

- 新增条件守卫（if / early return / 三目）或灰度开关（feature flag / 注册表开关），使原本无条件执行的**函数调用**变为可能被跳过
- diff 中存在对被跳过路径的**手动补偿**动作（手动发事件、手动置状态位、手动注册对象），补偿对象原本由被跳过的调用产生

**不触发**：守卫包住的是单个解引用/单条语句而非函数调用（属「散弹判空与容错补丁（NG）」）；纯新增功能、无原有路径被跳过。

→ 详解：[wps-logic-correctness/guard-skip-gr.md](wps-logic-correctness/guard-skip-gr.md)

## 云配置开关生命周期（preload / 非 preload）

**审查触发条件**：diff 中出现以下任意一项：

- 新增/修改读取 `ICloudSettings` 开关的代码（`GeneralBoolSwitch` / `GeneralPreloadBoolSwitch` / `GeneralU32Switch` / `GeneralPreloadU32Switch` 及 workspace 侧 `IsEnableXxx` 访问器）
- 为新功能守卫选用既有开关 key
- 新增/修改云开关枚举（`CloudBoolSwitchKey` / `CloudPreloadBoolSwitchKey` 等）或 kcloudsettings.cpp 的 ConfigItem 数组

→ 详解：[wps-logic-correctness/cloud-switch-lifecycle.md](wps-logic-correctness/cloud-switch-lifecycle.md)
