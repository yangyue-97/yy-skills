# D9 事务正确性 — 详解

**测试难以覆盖** — 事务错误的症状出现在后面的操作（undo/关闭/再打开），不在出错的那次提交。review 是主要防线。

核心模型：ET 事务 = 事务记录（RTS Repository 命令流 + DataLayer 版本表，双栈）+ 编排层（KTransactionUnit / UNDO_TAG）+ 回放引擎（Atom 的 Forward/Backward）。**undo 事务记录必须与实际状态严格一致**——记录漏了、多了、错位了，错误都会延迟到 undo 或关闭时爆发，且难以从症状定位回写入点。

review 事务相关 diff 时问三类问题：**记的记录对不对**（记录规则）、**记录存在哪**（归属）、**什么时候写记录**（时机）。

## 回放中禁止产生事务

**严重度最高** — Undo/Redo/Rollback 回放期间开事务（StartTrans/BeginTrans）、产生 OTA 修改、写业务数据，都是非法的。框架有 ASSERT 守卫，但 **release 下静默 return**——修改发生了、事务记录没写。

- BeginTrans 在回放态静默返回 → 数据与事务记录失配；首次 Undo 正在重写命令流尾部，中途 append 会写坏正在回放的流
- 回放中提交事务 → UNDO_TAG 插在游标刚减完的位置 → tag/trans 错位
- 宏是唯一例外通道，代价是执行后清空全部 undo 步骤（坑 44）
- 审查：`RunSerializedCommandBackward/Forward`、`OperateTag(acUndo/acRollBack)` 的调用链里，宏执行、通知回调、刷新类副作用（图表/联动重算）是否会写数据或开事务

## 生命周期

事务记录中的裸指针（pBookNAR、被 pin 的对象、监听器）随宿主销毁悬空——直接崩溃，且崩溃点远离根因。

- undo 记录结构体每个裸指针：找到宿主关闭路径，确认有一条线负责置空/清空
- **事务中不关闭宿主**：事务未闭合走延迟清理 + 错误码污染，之后 Undo/Redo 全部返回 S_FALSE（坑 6/8/51）；宿主销毁前先判断 undo 记录是否还有指向自己的指针
- 假嵌套：`m_nTransLevel` 仅计数，子事务 Rollback = 整体回滚，不能依赖子事务独立回滚（坑 2）
- `Term()` 后接口可能仍被嵌套消息循环调用：判空返回 S_FALSE，不能只 ASSERT（坑 3）
- 反注册依赖注册方存活；注册方先死 → 注册的 region/监听器悬空
- static 延迟初始化不能首次触发落在析构链上（销毁顺序不定）——构造期预热
- 析构顺序：`Term()` 须在依赖释放前显式调用，不能只靠成员声明序

## 跨 Book 归属

**一个 undo 步只属于一个 Book；undo 事务记录里不允许存别的 Book 的数据。**

为什么：Book 关闭时清自己的事务记录。记录里有对方数据 → 对方关闭后，本 Book 的 undo 回放解引用悬空崩溃；本 Book 关闭时又删不掉/删错对方的数据。历史上此类场景只能回落全清 undo。

正确做法（跨 Book 引用：公式/名称/图表数据源/超级表）：
- 引用的建立/修改/删除**不写 RTS undo 记录**——走 noRts 旁路（`bIgnoreRts=TRUE` → 侧数据容器）+ 通知同步到对方 Book
- undo 语义由宿主 Book 自己的事务兜住；打开引用文件时重建关系并回填 UNDO_TAG（RecoverCrossBookCalcSrc）
- 顺序敏感链：重建关系 → 回填 tag → ClearBookSteps 不清刚建立的关系 → 关闭文件提交的事务忽略其 UndoTag 清理结果（避免空步骤）

审查：
- 记录写入点（Record/注册接口）是否引用了宿主外对象（其他 Book 的 listobject/名称/图表/supbook）
- 跨 Book 注册是否走 noRts 旁路，且 add/remove 用同一容器（对照"注册/注销对称"）
- "被动下事务"监听器（别的 Book 提交事务，本 Book 也被写入记录，如 KUdnMgr/仪表盘）：逐 Book 清理前必须识别，识别不了只能回落全清
- `GetStepCount` 是全局数，多 Book 不准；按 Book 查 `GetStepInfo`（坑 13）

## 回放顺序没有全局逆序保证

undo **不等于**按操作时间倒放：

- 跨 Atom：按命令流写入顺序**正向**遍历
- 单 Atom 内：先记录位置再**逆序**执行命令
- 命令流超阈值切 Data Mode 后：整块快照恢复，命令级顺序不存在

每个 acm 命令必须**自包含**：不依赖当前单元格地址（坑 24：`acmSetXF` 依赖当前地址即违例）、不依赖其他命令已/未回放、不依赖外部可变状态。跨模块 undo 依赖不能靠顺序隐式成立，必须显式声明（`markUndoDependOthers`）。

审查新增/修改 acm 命令：Backward 实现里有没有"假设某状态已由别的命令恢复"的逻辑——假设即 bug。

## Atom 创建期不记命令

本事务中新建的 Atom（InitMark 置位，事务提交时清除）**不产生 undo 命令**：容器变更跳过 `PrepareModify/SaveItemAlteration`。它的 undo 语义是"整个原子随事务回滚被丢弃"，不是命令回放。

- 强行记命令 → undo 时对事务前不存在的数据做 Backward → 崩溃
- 共享写入路径先判 `GetInitMark()`/`GetDisableTransMark()` 再走 RTS
- 违例信号：new Atom 后填充循环里出现 `SaveItemAlteration`/`vbsAddCommandHeader`；对 InitMark 为真的原子调 `ClearInitMark()`

**推论：创建期的操作在 undo/redo/rollback 中不会被执行**（命令流里没有它的块，Forward/Backward 一次都不会被调到）。因此禁止把事务回放当执行机制用——依赖回放执行跨对象修改的逻辑，创建期全部落空：目标对象停在修改前状态，undo 无法恢复，且难以复现。

审查信号：
- diff 在 `RunSerializedCommand*` 处理器新增跨对象修改 → 该命令创建期会走到吗？会则副作用不执行
- diff 在创建填充路径直接调业务写接口改别的对象 → 是否预期由 undo/redo 恢复？预期必落空；目标同为 Init 态时修改永久化

## 记录写入规则

### 操作结果必须消费

向 undo 事务记录写入前，前置数据操作（insert/erase/Add/Remove）的返回值必须被消费——落空（已存在/不存在）不能当成功写入，否则 undo 回放凭空插回条目。

- `S_OK` = 实际发生，`S_FALSE` = 幂等落空；与 RTS 路径返回值语义对齐——两条记录通道（RTS / noRts）语义不同即 bug
- 写入点（RecordEvent/Register）以操作结果门控，禁止无条件写入

### 注册/注销对称

用什么键注册就必须用什么键注销，写进哪个容器就从哪个容器删。

- `bXxx = FALSE` 默认参数是温床：注销路径没显式传与注册一致的值 → 落到另一容器 → remove 永远落空 → 残留 + RTS 漏记
- 双容器路由决策必须单点化：注册时把路由参数固化到对象成员，add/remove 读同一成员选容器

## 错误传播

事务包装器（batch/scope RAII）的 Complete/End 返回值必须冒泡到"提交 vs 回滚"的决策点，否则失败/取消事务照样入栈。

- void 收束函数（EndBatch 类）无法表达失败——需要 HRESULT 化
- 两个错误源都要冒泡：业务错误 + 收束错误，只冒泡一个是漏
- 多阶段批量：前一阶段失败后，后续阶段**只收束不执行**
- RAII 析构兜底不能替代显式路径的返回值传递，防重入（m_bCompleted）+ 幂等 Complete 是标配

## 双端一致性

同一逻辑状态存两份（Repository 命令流 / DataLayer 版本表；m_VecTrans / m_VecUndoTag），删除必须**成对、同索引、同步序**。

- 删除入口三问：另一端删了吗？游标（`_iCurrentVer`/`m_nTransPos`/`m_nUndoTagPos`）调整了吗？Undo 段与 Redo 段游标语义区分了吗（删 Undo 段递减游标，删 Redo 段不动）？
- UNDO_TAG 只能 insert 到 `m_nUndoTagPos`，不能 push_back（undo 栈游标语义，坑 4）
- "清半边"操作（ClearRedo 类）做成显式接口（如 `PurifyRedo`），禁止依赖"下次事务提交时顺带清理"——那是"数据清理一半"
- `SetMaxUndoSteps` 的 +1 用于保留初始状态（坑 28）

## OTA 与批操作

### 漏开事务不会报错，而是静默走 OTA

写 atom 而没开事务**没有任何警告**：容器操作（push_back/erase/insert…）内部走 `PrepareModify` → `DemandModify()`，Repository 从 RSS_Normal 自动转 RSS_OTA，把这次修改并入**下一个**事务。用户以为"改了数据"，实际这笔修改：① 归属到之后某个无关事务，undo 那一步会连它一起回滚（坑 12）；② 该事务 undo/redo 前框架调 `otaWithdraw()` **直接回滚未合并的 OTA 修改**（rts_storage.cpp A156 注释）——两条路都会丢数据，且丢失时机远离出错代码。

审查态度：**diff 里任何"事务外写 RTS 数据"都当可疑项报出**，由作者确认是否漏开事务；非有意为之的场景，正确写法是把操作包进事务（`BeginTrans/EndTrans` 或既有 scope RAII），**尽量不使用 OTA**。仅打开关闭文件流程中清理不掉的跨 Book OTA（见"跨 Book 归属"）是已知妥协。

### batch 内嵌套自开事务

batch（BeginBatch/EndBatch 批量写）作用域内调用自开/收事务的接口（合并单元格/排序/插删行列）破坏批的原子性：先提交当前批再开新批。

### 模式守卫与例外

- 特殊模式守卫（`GetInitMark`/IsOpening/IncBackupRecovering/Bypass）须在 RTS 写入**之前**判定；Bypass 期间有修改则清空 undo（坑 45）
- 绕开事务的性能优化必须以 undo/redo 回归背书
- 图表数据不属数据层：提交不能用 `IsDirty` 优化（坑 30）；Sheet 名/可见性修改禁 OTA（坑 32，`SetNotEnableOTAMark`）
- 宏 Undo 执行后清空全部 undo 步骤；宏后不能 Redo（坑 44）

## 结构操作

改名/合并/拆分/备份恢复会重写 undo 事务记录或重写以键索引的缓存。

- 改变匹配键（文件名/BookId/SheetId）的操作：所有以该键索引的缓存/undo 记录同步重索引（supbook cache↔active 替换须在改名后用新键补做一轮）
- Split 迁移 BOOK_REC+TRANS_REC+UNDO_TAG 顺序敏感（坑 16）；Merge 全清两端 undo（坑 17）；打开流程多处清理叠加，后阶段要假设前面已清过（坑 49）
- WO/PC 分支合并的事务相关接口：先比对两端语义再保留；同名函数不同判断逻辑是回归高发点

## 序列化

- 序列化 atom 的计数/索引字段宽度 ≥ 业务上限（表格列 16384），BYTE 计列必错
- 格式演进**加字段不改宽度**；保留字段保对齐（4 字节），旧文档 undo 回放要兼容
- 大数据量操作（整行/整列/全表格式）的事务做 batch/按需化，事务内存有监控阈值（坑 35：20MB/20000 atom）

## 检查清单

事务相关 diff 逐条过：

1. 回放回调内会写数据/开事务/触发 OTA 吗？宏、通知、刷新类副作用拦了吗？
2. undo 记录裸指针的宿主销毁路径会清空它吗？事务中关闭宿主了吗？
3. 记录写入点引用了别的 Book 的对象吗？跨 Book 注册走 noRts 旁路吗？
4. 新 acm 命令自包含吗（不依赖顺序、当前地址、外部状态）？
5. Atom 创建期的填充走 InitMark 路径吗？共享写入路径判 InitMark 了吗？回放期副作用（改别的对象）在创建期会落空吗？
6. 写入记录前的操作返回值消费了吗？双通道（RTS/noRts）返回值语义一致吗？
7. 注册/注销的键、容器、路由参数对称吗？默认参数两端一致吗？
8. 失败/取消 HRESULT 从最内层冒泡到 Commit/Rollback 决策点了吗？void 收束函数该 HRESULT 化吗？
9. 双端删除成对？游标同步？Undo/Redo 段游标语义区分了吗？
10. 改名/合并/拆分后，旧键索引的缓存重索引了吗？WO/PC 两端语义比对了吗？
11. 序列化字段宽度覆盖业务上限？格式变更向后兼容？
12. 事务外的 RTS 数据写入：漏开事务（静默 OTA 丢数据）还是有意为之？有意时是否属于已豁免场景（跨 Book 清理/Init 期）？

## 触发条件

diff 涉及以下任一，**必须**按本文规则逐条检查：

`ktranstool` · `workspace_undo/workspace` · `alg_rts/alg_rts_atom` · `BeginTrans/EndTrans/CommitTrans/Rollback` · UNDO_TAG/CALC_SRC_SET · `BeginBatch/EndBatch` · `RunSerializedCommand*` / 新增 acm 命令 · `SaveItemAlteration`/`vbsAddCommandHeader` · 跨 Book（supbook / ImmobileRegion / WatchedNameRegion / noRts / KUdnMgr）· Book 打开/关闭/新建/改名/备份恢复 · clearUndo/clearRedo
