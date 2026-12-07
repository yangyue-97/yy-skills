# 平台分叉宏拆除须回溯原入库提交

> 触发条件见 [wps-logic-correctness.md](../wps-logic-correctness.md)「平台分叉宏拆除须回溯原入库提交」。

与「平台守卫移除导致类首次在新平台上激活」不同：那一条管「同一套实现因去掉守卫而第一次跑到新平台」；本条管「多平台本来就是两套实现，拆除宏等于抹掉已入库的平台契约」。

> 证据说明：命中本条后，引入该分叉的原入库 commit message（以及若读到的后续同类撤回说明）属于已读取上下文中的直接证据；未读到这类说明时，禁止用经验补风险。

**编译器难以检测** — 平台分叉的原因通常写在引入该宏的入库说明里，不在当前 patch 里。只看 diff「统一实现更干净」会漏掉已知平台风险。

**审查执行要求**：查得到 git 时必须执行；**查不到 git 历史则整条跳过**，不因本条输出 CRITICAL / WARNING / SUGGESTION，继续其他规则。

1. **标出差异**：写出被删宏名，以及守卫内外旧实现分别是什么。
2. **读引入该分叉的原入库提交**：对改动文件执行 `git log -S "<宏名>" -- <file>` 和/或 `git log -- <file>`，定位引入该平台分叉的提交，阅读原因 / 改动 / 影响面 / 影响平台。分清本次作者的修复手段与被删宏的职责，禁止把「统一实现」当成安全证据。
3. **主场景不是 git Revert**：A 发现某特定平台会崩/卡死等并入库了平台分叉；B 改其他问题时拆除该宏并抹平差异（把 A 的平台专用实现去掉）。**这就是本条要拦的主场景。** 不必存在正式 `Revert` 提交才允许报告。后续若读到有人把 B 的同类改动再撤回去（正式 Revert 或再次加回该宏），只作为附加证据，用来加强「该抹平已被验证有害」；**禁止**把「没有后续 Revert」当成不报的理由。

**分级**（原提交写明了该平台分叉原因，且本次抹平了该差异）：

- 原提交写了崩溃、dump、改坏、卡死等严重场景 → **CRITICAL**。报告须写 commit hash、ones（若有）、原提交原话。
- 原提交描述的影响面不是上述严重场景 → **SUGGESTION**，写明须审查人与对应平台研发确认影响面，不得写成确定性缺陷。
- 原提交没写分叉原因 → 本条不报。

**真实案例**（本规则来源）：

```cpp
// 原入库：iOS 直连 finished，其他平台 AutoConnection
#ifdef Q_OS_IOS
    QObject::connect(workflow, SIGNAL(finished()),
        this, SLOT(onRequestWorkflowFinished()), Qt::DirectConnection);
#else
    QObject::connect(workflow, SIGNAL(finished()),
        this, SLOT(onRequestWorkflowFinished()));
#endif

// 本次（修 UAF/死锁时）去掉宏，统一走默认 AutoConnection
QObject::connect(workflow, SIGNAL(finished()),
    this, SLOT(onRequestWorkflowFinished()));
```

引入直连的提交 `b37ef261`（ones:2288274）写明：workflow 在子线程槽里执行，对象由主线程 manager 以智能指针管理，跨线程释放会导致子线程仍在执行而崩溃。本次抹平差异会重新打开该已知路径 → **CRITICAL**。Mutex 推到全平台、锁外 `start()` 不在本条攻击面。
