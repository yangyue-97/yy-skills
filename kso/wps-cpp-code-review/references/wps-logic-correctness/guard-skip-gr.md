# 守卫/跳过类变更的职责保全审查（GR）

> 触发条件见 [wps-logic-correctness.md](../wps-logic-correctness.md)「守卫/跳过类变更的职责保全审查（GR）」。

**编译器难以检测** — 被跳过的函数往往携带字面职责之外的第二重隐藏职责（容器注册、状态置位、事件发射），其消费方分散在其他文件，跳过后无编译错误，表现为功能静默失效。

本条与「散弹判空与容错补丁（NG）」、[失败处理链闭环](failure-chain-closure.md)（3a961d8）的分工：NG 管**同函数内**判空改变控制流；失败处理链闭环管**失败分支的返回值/错误码/后续调用链语义**；本条管**被跳过的函数调用的跨文件副作用及其消费方**。同一处改动按其性质归口，只报一条。

**审查执行要求**：当触发条件满足时，**必须**执行以下步骤，不可省略：

1. **枚举副作用**：读取被跳过函数的**全文**（视为最小必要上下文，即使该函数体不在任何 diff hunk 内），列出其全部可观察副作用——对象创建、容器注册（map/list/vector 插入）、状态标志置位、事件/信号发射、connect/注册建立。**不得因函数名只描述了一件事而止步于字面职责**。
2. **逐副作用找消费方**：对每个副作用，搜索其消费方（读取该容器/该标志/该事件的代码），确认跳过后消费方行为仍正确，或已有等价补偿。找不到消费方的副作用可放过。
3. **补偿完备性核验**：若 diff 中存在手动补偿，必须列出消费同一状态/事件的**所有**依赖点逐一核对，禁止只核验 diff 中可见的那一个。典型漏法：同一个事件位被多个依赖收集器/观察者引用，只补偿了 diff 可见的那个。
4. **位掩码依赖语义**（仅当 diff 涉及依赖注册/事件系统时执行）：凡 `addFunction(A|B)`、`subscribe(A|B)` 类以**位或拼 mask** 的依赖注册接口，其语义是「**全部位到齐才触发**（AND）」，不得按字面 `|` 理解为「任一到齐（OR）」。必须检查：被跳过的路径是否是某个 mask 位的**唯一事件生产者**——若是，该 mask 绑定的函数将永不执行。
5. **影响面声明核验**：将 commit message【影响面】中的「不受影响」「无影响」声明逐条与已读取的代码证据对照。声明无法用代码证据支撑、且职责保全审查已发现对应消费方断裂的，按断裂报出，并在问题描述中注明「与影响面声明不符」；职责保全审查未发现断裂的，声明放过，不得凭猜测质疑声明。

**分级**：

- 副作用的消费方断裂且有直接证据（曾导致线上功能失效/崩溃）→ **CRITICAL**
- 补偿不完备但未能证实实际断裂 → **WARNING**

**真实案例一**（本规则来源，跳过函数调用导致事件无生产者）：

```cpp
// diff 中：新增灰度守卫，个人账号跳过企业根目录初始化
bool bSkipCompanyRoot = false;
if (wpsdriveconfig::isSkipCompanyRootWithoutCompany()  // 默认 true
    && !Hlp::isCompanyUser())
{
    bSkipCompanyRoot = true;
}
if (bSkipCompanyRoot) {
    DRIVE_LOG_INFO("no active company session, skip company root creation");
} else {
    _initCompanyRootDriveFolders();   // ← 被跳过
}
m_dependencyCollector->setEvent(CompanyRootDriveFoldersReady);  // 手动补偿①

// 职责保全审查应发现：
// 1. _initCompanyRootDriveFolders() 全文（:955）的副作用不止"建目录"：
//    a) m_folderMap.insert("CompanyRoot") —— 容器注册
//    b) m_bCompanyRootInited = true（:958）—— 状态置位（唯一置位点）
// 2. 消费方 a)：scheduleAllFolders() 遍历 m_folderMap 启动同步引擎 →
//    企业侧 KFolderSyncEngine 永不 start → KCompanyFolderMaker 永不运行 →
//    fireCompanyEntranceCanMake()（全程序唯一调用点）永不执行 →
//    事件 CompanyEnranceCanMake(0x80) 永不置位
// 3. 消费方 b)：onAddCompany/onDeleteCompany 的
//    if (!m_bCompanyRootInited) return;（:416/:470）永远命中 →
//    运行中加入企业的入口注册/目录刷新全部切断
// 4. 位掩码：addFunction(PersonalEntranceCanMake | CompanyEnranceCanMake,
//    _regEntrance) 是 AND 语义，0x80 无生产者 → _regEntrance() 永不执行
//    → 网盘入口不注册（线上：个人账号登录后网盘入口消失）
// 5. commit message 影响面声称"运行中加入企业…不受影响"，与 :416 断裂
//    直接矛盾 → CRITICAL
```

**真实案例二**（跳过函数调用导致隐藏状态丢失，d15b1b79）：

```cpp
// diff 中：内核对象创建失败时跳过章节 tab 初始化（容错处理）
// 被跳过的初始化函数除了创建 tab，还负责登记"文档关闭时刷新章节树"的
// 挂钩（隐藏第二职责）。跳过后文档关闭路径仍按"已登记"执行清理，
// 多文档 + 展开章节 tab + 关闭文档时崩溃。
// 共同模式：被跳过的函数携带隐藏第二职责，其消费方不在 diff 内，
// 编译器与单 case 测试均无法发现。
```
