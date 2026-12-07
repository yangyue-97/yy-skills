# wps-oneprocess-features 单进程模式特性详细说明

本文件为 SKILL.md 中[平台特性]中[单进程模式特性]模块提供好/坏代码对比。
[详细规则]中所有子项皆标记为[CRITICAL]，如果子项自己标记为[WARNING]或[SUGGESTION]，则按照子项自己标记的严重程度输出。

## 背景

`WPS_ONEPROCESS_MODE` 在 `Coding/toolchain/cmake/wps.cmake` 中定义，对 Darwin（macOS/iOS）、OHOS、Android 三个平台生效。
在该模式下，Prometheus、WPS、ET、WPP、PDF 等组件共用一个进程，多个 `KxApplication` 实例由 `KShellAppsMgr` 管理。
`kxApp` 宏不再是静态全局唯一实例，而是 `kShellAppsMgr->getActiveApp()` 的动态结果，随组件切换而变化。

每个 `KxApplication` 持有一个 `IKApplication* m_coreApplication` 成员（core 层 COM 接口，定义于 `core_bundle/include/kso/framework/framework.h`，继承自 `IKCoreObject`）。
Windows 下各进程各一个 `IKApplication` 实例，天然隔离；单进程下同进程存在多个 `IKApplication` 实例（每组件一个）。
所有 `IKCoreObject`（文档、视图等）均可通过 `GetApplication()` 反向获取其所属的 `IKApplication*`。

本文件中的规则**全部平台也要遵守**，即使代码当前仅在 Windows 编译，也应检查是否违反这些规则，避免同一份代码在单进程平台出现问题。

# 详细规则

## OP1 禁止在共享代码中使用 static 局部变量存储组件状态

### 共享代码的定义

指的是同份代码或者模块被多个组件同时使用或者加载，如kso/drawing/kshell/kprometheus/krt等，
一般插件都**不是**共享的（plugin_bundle里的）
组件的模块通常带有组件的名字，如wpsuil/wpscore/etcore/wppmain等都是组件独立的模块，不属于共享

**若无法从 diff 上下文及路径中确认代码属于共享代码，禁止以 OP1.x 为由报告问题。**

单进程下所有组件共享同一进程地址空间，`.cpp` 中的 `static` 局部变量变为多组件共享。组件 A 修改的状态会被组件 B 读到。

**[WARNING] OP1.1** 禁止使用 `static` 局部变量存储与组件生命周期绑定的状态（如初始化标记、计数器、缓存）。应改为类的成员变量。

```cpp
// 错误：static 局部变量在单进程下被所有组件共享
BOOL KxAppCoreNotify::OnCoreNotify(ksoNotify* ne)
{
    static bool bIsDestroy = false;  // 组件 A 设为 true，组件 B 也变成 true
    if (!bIsDestroy) {
        bIsDestroy = true;
        FireCoreNotify(coreApp, ksoNotify::ksoOnQuit, coreApp);
    }
}

// 正确：改为成员变量，每个组件的 notify 对象各持一份
class KxAppCoreNotify {
#ifdef WPS_ONEPROCESS_MODE
    bool bIsDestroy = false;  // per-instance
#endif
};
```

**[WARNING] OP1.2** 共享代码中的 `static` 注册表/映射表必须按 `AppType` 分组，不可多组件共用一个全局 Map。

```cpp
// 错误：全局唯一的 static Map，不同组件的同名命令互相覆盖
KsoCmdMap* getKsoCmdMap(...)
{
    static KsoCmdMap gs_ksoCmdMap;  // et/wps/wpp 的命令都注册到同一个 map
    return &gs_ksoCmdMap;
}

// 正确：按 AppType 分组，每个组件维护独立的命令表
KsoCmdMap* getKsoCmdMap(KShellAppsMgr::AppType type)
{
#ifdef WPS_ONEPROCESS_MODE
    static KsoCmdMaps gs_ksoCmdMaps;  // QMap<AppType, KsoCmdMap*>
    KsoCmdMap* cmdMap = nullptr;
    auto itr = gs_ksoCmdMaps.find(type);
    if (itr != gs_ksoCmdMaps.end())
        cmdMap = *itr;
    if (!cmdMap) {
        cmdMap = new KsoCmdMap();
        gs_ksoCmdMaps.insert(type, cmdMap);
    }
    return cmdMap;
#else
    static KsoCmdMap gs_ksoCmdMap;
    return &gs_ksoCmdMap;
#endif
}
```

**[WARNING] OP1.3** 插件中的事件处理器等单例对象，禁止使用裸 `static` 指针；应使用按 app 实例索引的单例管理器。

```cpp
// 错误：所有组件共用同一个 handler
kDocerEventHandler* getHandler()
{
    static kDocerEventHandler* s_handle = new kDocerEventHandler(qApp, this->GetApiEvent());
    return s_handle;
}

// 正确：按 app 实例分开管理
kDocerEventHandler* getHandler()
{
#ifdef WPS_ONEPROCESS_MODE
    return KDocerSingleton<kDocerEventHandler>::Get(qApp, this->GetApiEvent());
#else
    static kDocerEventHandler* s_handle = new kDocerEventHandler(qApp, this->GetApiEvent());
    return s_handle;
#endif
}
```

## OP2 禁止在异步上下文或跨时间跨度的逻辑中直接使用 kxApp

单进程下 `kxApp` = `kShellAppsMgr->getActiveApp()`，组件切换时 kxApp 的指向会变。如果代码在执行过程中用户切换了组件，残留代码再调 kxApp 就拿到了错误的组件。

**[CRITICAL] OP2.1** 异步回调、定时器回调、lambda 捕获中禁止直接使用 `kxApp`。应在同步上下文中缓存 `kxApp` 到局部变量或成员变量，后续使用缓存值。

```cpp
// 错误：异步中直接用 kxApp，此时 activeApp 可能已切换
QTimer::singleShot(0, []{
    kxApp->doSomething();  // kxApp 可能已指向其他组件
});

// 正确：同步上下文中缓存后在异步中使用
KxApplication* cachedApp = kxApp;
QTimer::singleShot(0, [cachedApp]{
    if (cachedApp)
        cachedApp->doSomething();
});
```

**[CRITICAL] OP2.2** 处理窗口事件（如 focusChanged）时，必须检查事件来源是否属于当前 app，不属于则直接返回。

```cpp
// 错误：不检查 focus 事件属于哪个组件
void KxApplication::onFocusChanged(QWidget* old, QWidget* newView)
{
    if (KxView* focusView = qobject_cast<KxView*>(newView))
        focusView->notifyFocusIn();
}

// 正确：先检查窗口是否属于当前 app
void KxApplication::onFocusChanged(QWidget* old, QWidget* newView)
{
#ifdef WPS_ONEPROCESS_MODE
    KxMainWindow* pMainWnd = KTik::findParentByType<KxMainWindow>(newView);
    if (pMainWnd && pMainWnd->getShellApplication() != this)
        return;
#endif
    if (KxView* focusView = qobject_cast<KxView*>(newView))
        focusView->notifyFocusIn();
}
```

**[CRITICAL] OP2.3** 需要获取特定组件 app 时，禁止直接用 `kxApp`（可能拿到其他激活组件的 app），应通过 `KShellAppsMgr::getApp(AppType)` 明确指定。

```cpp
// 错误：如果当前激活的是 ET，拿到的是 ET 的 app
KxApplication* getWpsApp()
{
    return kxApp;
}

// 正确：明确获取 wps 组件的 app
KxApplication* getWpsApp()
{
#ifdef WPS_ONEPROCESS_MODE
    return kShellAppsMgr
        ? static_cast<KxApplication*>(kShellAppsMgr->getApp(KShellAppsMgr::appWps))
        : nullptr;
#else
    return kxApp;
#endif
}
```

**[CRITICAL] OP2.4** 有 `coreObject` 上下文时，应通过 `KAppHelper::getKxApp(coreObject)` 精确定位所属 app，禁止直接用 `kxApp`。

```cpp
// 错误：有 coreObject 上下文却不利用
void doSomething(IKCoreObject* coreObject)
{
    KxApplication* app = kxApp;  // 可能是其他组件的 app
    app->docSave(pDoc);
}

// 正确：利用 coreObject 查找其所属的 app
void doSomething(IKCoreObject* coreObject)
{
    KxApplication* app = KAppHelper::getKxApp(coreObject);
    app->docSave(pDoc);
}
```

**[CRITICAL] OP2.5** 跨组件操作（如模板应用）前，必须检查 coreApp 是否匹配当前组件，不匹配则拒绝执行。

```cpp
// 错误：不检查，切换组件后可能把 WPS 的模板应用到 ET 上
void applyResource(const QVariantMap& params)
{
    doApply(params);
}

// 正确：应用前检查 coreApp 是否匹配
void applyResource(const QVariantMap& params)
{
#ifdef WPS_ONEPROCESS_MODE
    QObject* mwObj = params.value(g_strMainWindowRelatedObject).value<QObject*>();
    if (mwObj && !KDocerUtils::isCoreAppMatch(mwObj)) {
        KxLoggerLite::writeError(L"apply", L"Core Application do not match");
        return;
    }
#endif
    doApply(params);
}
```

**[CRITICAL] OP2.6** 禁止通过 `kxApp->coreApplication()` 获取 `IKApplication*` 实例。`kxApp` 可能指向错误组件，导致取到其他组件的 core application。应通过 `IKCoreObject::GetApplication()` 或 widget 上下文精确定位。

```cpp
// 错误：kxApp 可能指向其他组件，取到错误的 IKApplication
IKApplication* pApp = kxApp->coreApplication();
pApp->OpenDocument(&arg, &pDoc);

// 正确方式1：通过 IKCoreObject 反向获取所属 IKApplication
IKApplication* pApp = coreObject->GetApplication();
pApp->OpenDocument(&arg, &pDoc);

// 正确方式2：通过 widget 上下文逐层定位
KxMainWindow* mw = KTik::findParentByType<KxMainWindow>(widget);
if (mw) {
    IKApplication* pApp = mw->getShellApplication()->coreApplication();
    pApp->OpenDocument(&arg, &pDoc);
}

// 正确方式3：无上下文时明确指定组件类型
KxApplication* app = static_cast<KxApplication*>(
    kShellAppsMgr->getApp(KShellAppsMgr::appWps));
if (app) {
    IKApplication* pApp = app->coreApplication();
    pApp->OpenDocument(&arg, &pDoc);
}
```

## OP3 对话框与命令工厂 ID 禁止跨组件重复

对话框（`KxShellDialogFactory`）和命令（`KCommandFactory`）的 ID 注册表是进程全局 static Hash。单进程下多组件注册相同 ID 会覆盖，导致取错对话框/命令。

**[CRITICAL] OP3.1** 多个组件共享的对话框/命令工厂中，各组件的 ID 必须使用组件前缀以保证唯一性，禁止跨组件使用相同 ID。

```cpp
// 错误：三个组件使用相同 ID，最后注册的覆盖前面的
// et 模块
DECLARE_DIALOG_FACTORY(KxEtFormatShapeDlg, ID_AutoShapeFormat)
// wps 模块
DECLARE_DIALOG_FACTORY(KxWpsFormatShapeDlg, ID_AutoShapeFormat)
// wpp 模块
DECLARE_DIALOG_FACTORY(KxWppFormatShapeDlg, ID_AutoShapeFormat)

// 正确：各组件使用独立 ID
// et 模块
DECLARE_DIALOG_FACTORY(KxEtFormatShapeDlg, ID_EtAutoShapeFormat)
// wps 模块
DECLARE_DIALOG_FACTORY(KxWpsFormatShapeDlg, ID_WpsAutoShapeFormat)
// wpp 模块
DECLARE_DIALOG_FACTORY(KxWppFormatShapeDlg, ID_WppAutoShapeFormat)
```

**[WARNING] OP3.2** `registerDialog` / `registerCommand` 函数中，应在 `WPS_ONEPROCESS_MODE` 下增加重复 ID 注册检测断言，而非仅限 `DEBUG` 模式。

```cpp
// 错误：无冲突检测，静默覆盖
static void registerDialog(int dialogID, fnCreateDialog creater)
{
    dialogs()[dialogID] = creater;
}

// 正确：单进程模式下增加重复注册检测
static void registerDialog(int dialogID, fnCreateDialog creater)
{
#ifdef WPS_ONEPROCESS_MODE
    Q_ASSERT_X(dialogs().find(dialogID) == dialogs().end(),
        "KxShellDialogFactory", "Duplicate dialog ID registered!");
#endif
    dialogs()[dialogID] = creater;
}
```

```cpp
// 错误：仅 DEBUG 下检测，Release 静默覆盖
void KCommandFactory::registerCommand(KCommandFactoryItemBase* item)
{
#if defined(DEBUG) || defined(_DEBUG)
    if (getCommandFactoryItems().constFind(item->className()) != getCommandFactoryItems().constEnd())
        exit(-1);
#endif
    getCommandFactoryItems()[item->className()] = item;
}

// 正确：单进程模式下始终检测
void KCommandFactory::registerCommand(KCommandFactoryItemBase* item)
{
#if defined(DEBUG) || defined(_DEBUG) || defined(PLUGIN_TEST) || defined(WPS_ONEPROCESS_MODE)
    auto it = getCommandFactoryItems().constFind(item->className());
    if (it != getCommandFactoryItems().constEnd()) {
        qCritical() << "Duplicate command:" << item->className();
        Q_ASSERT(false);
    }
#endif
    getCommandFactoryItems()[item->className()] = item;
}
```

## OP4 皮肤获取禁止使用 KDrawHelper 全局 g_skin

`KDrawHelper` 中的 `g_skin` 是进程级全局唯一，默认指向 Prometheus 皮肤。单进程下五套皮肤（prome/wps/et/wpp/pdf）共存，组件通过 `KDrawHelper` 获取的始终是 prome 皮肤而非自己的。

**[CRITICAL] OP4.1** 组件代码中禁止直接调用 `KDrawHelper::getColorFromTheme` 等依赖 `g_skin` 的接口。应使用 `KDrawHelpFunc::getColorFromTheme(widget, ...)` 通过 widget 上下文自动定位正确的组件皮肤。

```cpp
// 错误：g_skin 指向 prome 皮肤，prome 皮肤里没有 "KxEtCellEditor"
QColor textColor = KDrawHelper::getColorFromTheme("KxEtCellEditor", "text");

// 正确：通过 widget 自动找到 ET 组件的皮肤
QColor textColor = KDrawHelpFunc::getColorFromTheme(this, "KxEtCellEditor", "text");
// 内部：widget → KMainWindow::getApplication() → app->skin() → 正确的组件皮肤
```

**[SUGGESTION] OP4.2** 如果暂时无法迁移 KDrawHelper 调用，应使用 `UpdateDrawHlpSkinScope` RAII 临时切换 g_skin 作为过渡方案。

```cpp
// 过渡方案：RAII 作用域内临时切换 g_skin
void MyWidget::paintEvent(QPaintEvent*)
{
#ifdef WPS_ONEPROCESS_MODE
    KDrawHelper::UpdateDrawHlpSkinScope scope(kApp->skin()->liteSkin());
#endif
    KDrawHelper::drawBackGround(&painter, rect(), "MyTheme", &option);
}
```

## OP5 单例模式必须区分「真全局唯一」和「per-app 实例」

Windows 下 per-process 的"单例"在单进程下变为多组件共享。需根据业务语义决定单例的作用域。

**[CRITICAL] OP5.1** 与组件文档/状态绑定的服务（如备份管理器），必须改为 per-app 实例，禁止使用进程级单例。

```cpp
// 错误：单进程下所有组件共享同一份备份管理器
void KxApplication::checkCrash()
{
    return KLocalBackupManager::Instance().checkCrash();
}

// 正确：每个 KxApplication 有自己的 localBackupManager
void KxApplication::checkCrash()
{
#ifdef WPS_ONEPROCESS_MODE
    return startupInfo()->localBackupManager()->checkCrash();
#else
    return KLocalBackupManager::Instance().checkCrash();
#endif
}
```

**[CRITICAL] OP5.2** 与进程全局资源绑定的服务（如 KDcInfoC、云服务代理），禁止通过 `kxApp` 间接访问，应使用进程级真单例或 `kcoreApp` 宏。

```cpp
// 错误：单进程下 kxApp 不继承 KCoreApplication，无法访问 getDcInfo()
KDcInfoC* dcInfo = kxApp->getDcInfo();

// 正确方式1：使用全局单例宏
KDcInfoC* dcInfo = KDcInfoCInstance;

// 正确方式2：通过 kcoreApp 访问
KDcInfoC* dcInfo = kcoreApp->getDcInfo();
```

**[CRITICAL] OP5.3** 全局唯一的服务对象，禁止在每个 `KxApplication` 构造时 `new` 新实例，应使用 `::instance()` 共享单例。

```cpp
// 错误：每次 new 一个新实例，各组件互相不知道对方的代理
KxApplication::KxApplication(...)
{
    m_cloudServiceProxy = new KxCloudServiceProxy;
}

// 正确：所有组件共享同一个云服务代理
KxApplication::KxApplication(...)
{
#ifdef WPS_ONEPROCESS_MODE
    m_cloudServiceProxy = KxCloudServiceProxy::instance();
#else
    m_cloudServiceProxy = new KxCloudServiceProxy;
#endif
}
```

**[CRITICAL] OP5.4** `IKApplication*` 实例是 per-app 的（每个组件一个），禁止缓存在 `static` 变量中当全局单例使用。`static` 缓存的 `IKApplication*` 只对应某一个组件，其他组件调用时会操作到错误的 core application。

```cpp
// 错误：缓存在 static 变量中，所有组件共享同一个 IKApplication
IKApplication* getCachedApp()
{
    static IKApplication* s_app = kxApp->coreApplication();
    return s_app;  // 始终返回第一个初始化的组件的 IKApplication
}

// 正确：每次通过上下文动态获取
IKApplication* getAppForObject(IKCoreObject* obj)
{
    return obj->GetApplication();
}

// 正确：如果必须缓存，应使用 per-app 的存储方式
class MyHelper {
    IKApplication* m_pApp = nullptr;  // 成员变量，与所属组件绑定
public:
    MyHelper(IKApplication* pApp) : m_pApp(pApp) {}
    IKApplication* app() const { return m_pApp; }
};
```

**[CRITICAL] OP5.5** 禁止在 widget/组件析构函数中调用进程级单例的终止方法（`term()`、`shutdown()`、`destroy()`、`uninit()`、`cleanup()` 等）。

单进程模式下 widget 可能随组件切换反复创建和销毁，而进程级单例的生命周期贯穿整个进程。在 widget 析构中调用单例 `term()` 会提前终止所有组件共享的服务，导致后续任何组件再次访问该单例时均失效。

```cpp
// 错误：widget 析构中终止进程级 IPC 单例
UserPanelWidget::~UserPanelWidget()
{
    PQingIpcClient::instance()->term();  // Mac 单进程下：首次销毁 widget 即终止全局 IPC，其他组件均受影响
}

// 正确方案一：完全移除 term()，由单例自身管理生命周期（随进程退出自动销毁）
UserPanelWidget::~UserPanelWidget()
{
    // 不在此处 term()
}

// 正确方案二：若必须显式终止，在应用级别生命周期（如 KxApplication::uninit）中调用，而非 widget 析构
void KxApplication::uninit()
{
    PQingIpcClient::instance()->term();  // 应用退出时统一终止，不依赖 widget 生命周期
}
```

**审查提示**：凡在 diff 中发现 widget/组件析构函数包含 `singleton->term()` 或同语义调用，且该 widget 首次扩展到 Mac/OHOS/Android 平台，须报 **CRITICAL**（参见 [wps-logic-correctness/platform-guard-removal.md](wps-logic-correctness/platform-guard-removal.md) 中"平台守卫移除导致类首次在新平台上激活"规则）。

## OP6 winId（WId）必须使用 64 位类型

Mac/iOS 下 `WId` 是 64 位（`void*`），使用 32 位类型（`int`/`DWORD`）会截断丢失高位。同时单进程下多个组件的 `winId` 可能都是 0。

**[CRITICAL] OP6.1** 存储和传递 `winId` 时，禁止使用 `int`/`DWORD` 等 32 位类型，必须使用 `qint64`，转换时使用 `WINtoQINT64` 宏。

```cpp
// 错误：用 int 截断，Mac 64 位下丢失高位
void sendToComponent(int windowId)
{
    promeApp->processHost()->sendMessage(windowId, msg);
}

// 正确：使用 64 位类型和安全转换宏
#define WINtoQINT64(X) ((qint64)(quint64)(X))

void sendToComponent(qint64 windowId)
{
    promeApp->processHost()->sendMessage(windowId, msg);
}

qint64 wid = WINtoQINT64(page->containedWindow());
```

**[CRITICAL] OP6.2** 单进程下 `winId` 可能为 0 且不唯一，禁止依赖 `winId` 区分组件窗口，应改用 `AppType` 枚举标识。

```cpp
// 错误：单进程下 winId 可能都是 0，无法区分
int64_t wid = pMainWindow->internalWinId();
kxApp->childProcess()->notifyJsapiPage(wid, opeType, ...);

// 正确：用 AppType 枚举代替 winId
#if defined(WPS_ONEPROCESS_MODE)
    int64_t wid = KPromePluginWidget::invalidWidgetType;
    switch (getApplicationType()) {
    case AT_Et:  wid = KPromePluginWidget::pageEt;  break;
    case AT_Wpp: wid = KPromePluginWidget::pageWpp; break;
    case AT_Wps: wid = KPromePluginWidget::pageWps; break;
    case AT_Pdf: wid = KPromePluginWidget::pagePdf; break;
    }
#else
    int64_t wid = pMainWindow->internalWinId();
#endif
kxApp->childProcess()->notifyJsapiPage(wid, opeType, ...);
```

## OP7 跨平台 API 与窗口管理

单进程模式仅在非 Windows 平台启用，需注意 Windows 特有 API 无法在这些平台使用，以及窗口层级结构的差异。

**[CRITICAL] OP7.1** 共享代码中禁止直接使用 Windows 原生线程 API（`HANDLE`、`WaitForMultipleObjects` 等），必须使用 Qt 跨平台等价物。

```cpp
// 错误：Windows 特有，无法在单进程平台编译
class CTaskService {
    static UINT WINAPI ThreadRun(LPVOID pParam);
    QVector<HANDLE> m_hThreads;
    std::vector<HANDLE> m_curTasksFinishEvents;
};

// 正确：使用 Qt 跨平台 API
class CTaskService {
#ifndef WPS_ONEPROCESS_MODE
    static UINT WINAPI ThreadRun(LPVOID pParam);
    QVector<HANDLE> m_hThreads;
    std::vector<HANDLE> m_curTasksFinishEvents;
#else
    void ThreadRun();
    QVector<QSharedPointer<QThread>> m_threads;
    QSharedPointer<QSemaphore> m_currTasksFinish;
#endif
};
```

**[CRITICAL] OP7.2** 单进程下 `KxApplication` 不继承 `QApplication`，禁止直接访问 `QGuiApplicationPrivate` 内部数据。模态窗口管理等操作应委托给 `promeApp`。

```cpp
// 错误：单进程下 KxApplication 没有 d_ptr
const QWindowList& KxApplication::getModalStack() const
{
    return ((QGuiApplicationPrivate*)d_ptr.data())->modalWindowList;
}

// 正确：委托给 promeApp
const QWindowList& KxApplication::getModalStack() const
{
#ifdef WPS_ONEPROCESS_MODE
    return promeApp->getPromeModalStack();
#else
    return ((QGuiApplicationPrivate*)d_ptr.data())->modalWindowList;
#endif
}
```

**[CRITICAL] OP7.3** 异步信号/延迟调用中传递指针参数时，必须深拷贝数据，禁止直接传递可能被释放的指针。

```cpp
// 错误：roStrings/lParam 可能在异步处理前被释放
void KxMainWindow::onDeepLinkCall(...)
{
    emit promeNotifyOpenFiles(roStrings, lParam);
}

// 正确：深拷贝后异步发送
void KxMainWindow::onDeepLinkCall(...)
{
#ifndef WPS_ONEPROCESS_MODE
    emit promeNotifyOpenFiles(roStrings, lParam);
#else
    const KxROStringsMap* copiedStrings = new KxROStringsMap(*roStrings);
    const KxROStringsMap* copiedParam = new KxROStringsMap(*lParam);
    QTimer::singleShot(0, this, [this, copiedStrings, copiedParam]() {
        emit promeNotifyOpenFiles(copiedStrings, copiedParam);
        delete copiedStrings;
        delete copiedParam;
    });
#endif
}
```

**[CRITICAL] OP7.4** 单进程下获取主窗口时，禁止直接使用 `this` 作为顶层窗口。应使用 `this->window()` 获取真正的顶层窗口。

```cpp
// 错误：单进程下 this 不一定是顶层窗口，可能是嵌套容器
void KxMainWindow::restoreState()
{
    QWidget* pMainWindow = this;
    Qt::WindowStates state = pMainWindow->windowState();
}

// 正确：通过 window() 获取真实顶层窗口
void KxMainWindow::restoreState()
{
#if defined(WPS_ONEPROCESS_MODE)
    QWidget* pMainWindow = this->window();
#else
    QWidget* pMainWindow = this;
#endif
    Qt::WindowStates state = pMainWindow->windowState();
}
```

## OP8 kxApp 不等于 qApp，QApplication API 不可通过 kxApp 调用

Windows 下 `KxApplication` 继承自 `KPromeApplication -> KCoreApplication -> QApplication`，因此 `kxApp` 即 `qApp`。
单进程下 `KxApplication` 继承自 `KShellApplication -> QObject`，真正的 `QApplication` 只有一个：`KPromeApplication`（即 `promeApp`/`qApp`）。

**[CRITICAL] OP8.1** 禁止通过 `qobject_cast<KxApplication*>(QApplication::instance())` 获取 `KxApplication`，单进程下会返回 `nullptr`。应使用 `kxApp` 宏或 `KShellAppsMgr`。

```cpp
// 错误：单进程下 QApplication::instance() 返回 KPromeApplication，cast 到 KxApplication 失败
KxApplication* app = qobject_cast<KxApplication*>(QApplication::instance());
// app == nullptr!

// 正确方式1：使用 kxApp 宏
KxApplication* app = kxApp;

// 正确方式2：使用 KShellAppsMgr 获取特定组件
KxApplication* app = static_cast<KxApplication*>(
    kShellAppsMgr->getApp(KShellAppsMgr::appEt));
```

**[CRITICAL] OP8.2** 单进程下 `KxApplication` 不是 `QApplication`，禁止在 `KxApplication` 或 `KApplication` 上直接调用 `QApplication` 特有方法（如 `setAttribute`、`processEvents`）。需要委托给 `promeApp` 或使用 `KShellApplication` 提供的静态转发方法。

```cpp
// 错误：单进程下 KxApplication 不继承 QApplication，setAttribute 不存在
kxApp->setAttribute(Qt::AA_DontCreateNativeWidgetSiblings, true);

// 正确：通过 promeApp（真正的 QApplication）调用
#ifdef WPS_ONEPROCESS_MODE
    promeApp->setAttribute(Qt::AA_DontCreateNativeWidgetSiblings, true);
#else
    setAttribute(Qt::AA_DontCreateNativeWidgetSiblings, true);
#endif
```

**[CRITICAL] OP8.3** `KApplication::notify()` 和 `event()` 在单进程下的路由不同。`notify()` 必须委托给 `kcoreApp`，`event()` 返回 false（不能调用 `QApplication::event`）。

```cpp
// 错误：单进程下 KApplicationParent 是 KShellApplication，不是 QApplication
bool KApplication::notify(QObject* o, QEvent* e)
{
    return KApplicationParent::notify(o, e);  // KShellApplication::notify 无意义
}

// 正确：单进程下委托给 kcoreApp
bool KApplication::notify(QObject* o, QEvent* e)
{
#ifdef WPS_ONEPROCESS_MODE
    return kcoreApp->notify(o, e);
#else
    return KApplicationParent::notify(o, e);
#endif
}
```

**[WARNING] OP8.4** 在单进程模式下使用 `promeCallDelegate` 宏委托调用 promeApp 方法时，确保使用实例调用 `promeApp->func()` 而非静态调用 `KPromeApplication::func()`。

```cpp
// 单进程下的委托宏定义
#ifdef WPS_ONEPROCESS_MODE
#define promeCallDelegate(func) promeApp->func()
#else
#define promeCallDelegate(func) KPromeApplication::func()
#endif

// 使用示例
KRecentFileProxy* KApplication::recentFileProxy()
{
    return promeCallDelegate(recentFileProxy);
}
```

## OP9 组件自定义 kxApp（USE_CUSTOMIZE_KXAPP）与共享代码约束

各组件（ET/WPS/WPP/PDF）在 `stdafx.h` 中通过 `USE_CUSTOMIZE_KXAPP` 宏将 `kxApp` 重定义为自己的静态实例（如 `KxEtApplication::instance()`），绕开了 `getActiveApp()` 的动态语义。共享代码无法使用此机制。

**[CRITICAL] OP9.1** 共享代码（`kxshare`、`kcomctl`、`plugin_bundle` 中的公共模块）禁止假设 `kxApp` 总指向某个特定组件。共享代码中 `kxApp` = `getActiveApp()`，随组件切换变化。

```cpp
// 组件代码中（如 et/stdafx.h）kxApp 被重定义，是安全的
#ifdef WPS_ONEPROCESS_MODE
#define USE_CUSTOMIZE_KXAPP
#define kxApp ((KxApplication*)KxEtApplication::instance())
// kxApp 在 ET 代码中始终指向 ET 的 app，组件切换不影响
#endif

// 共享代码中（如 kxshare/*.cpp）kxApp = getActiveApp()，是不安全的
// 共享代码必须通过 widget/coreObject 上下文或 AppType 获取正确的 app
```

**[SUGGESTION] OP9.2** 组件内部代码如果需要确保 `kxApp` 指向自身，应在 `stdafx.h` 中使用 `USE_CUSTOMIZE_KXAPP` 模式。已知的正确实践：

```cpp
// et/stdafx.h
#ifdef WPS_ONEPROCESS_MODE
#define USE_CUSTOMIZE_KXAPP
#define kxApp ((KxApplication*)KxEtApplication::instance())
#define kApp  ((KxApplication*)KxEtApplication::instance())
#define q_kxApp ((KxApplication*)KxEtApplication::instance())
#endif

// wps/stdafx.h
#ifdef WPS_ONEPROCESS_MODE
#define USE_CUSTOMIZE_KXAPP
#define kxApp ((KxApplication*)KxWpsApplication::instance())
#endif

// wpp/stdafx.h, pdf/stdafx.h 类似
```

## OP10 禁止在构造函数与析构函数中使用 kxApp / kApp

### 原理

单进程模式下 `kxApp` / `kApp` 的语义是 **`kShellAppsMgr->getActiveApp()`**，即"当前 UI 焦点组件"，而非"被构造对象所属组件"。组件加载时序是：

```
KShellAppsMgr::loadApp(ET)
  └─ new KxEtApplication(...)         ← 构造函数执行中
       ├─ KApplication 构造
       ├─ KxApplication 构造
       └─ 各种成员对象构造             ← 此时 kxApp 仍指向上一个 active 组件（如 WPS），或为 nullptr
  └─ shellApp = pApp; return           ← 新组件登记进 ShellAppsMgr
  └─ KShellAppsMgr::activeApp(ET)      ← 此时 kxApp 才指向 ET
```

`KMainWindow` 头文件中的官方说明：

```cpp
// 三合一后,KxApp只是active Application，但非active组件的窗口仍然能接收到事件
// 如果用到KxApp就会有问题, 所以加入这个全局方法，所有子窗口通过这个方法都能够拿到IKApplication和KMainWindow
static IKApplication* getCoreApplication(const QObject* o);
static KApplication* getApplication(const QObject* o);
```

`kxapplication.h` 中关于析构的规范注释：

```cpp
// 在析构函数中调用kxApp时，确保检查"kxApp不能转为KxApplication对象但是能转为KApplication对象"的情况，
// 这意味着此时KxApplication已经析构完成，但是KApplication正在析构流程中，
// 此时使用kxApp是有风险的，如果能使用kApp就使用kApp
// 从代码规范上要求所有全局变量或者静态变量的析构函数中调用kxApp时一定要判断kxApp是否为空,
// 且清楚application对象是否已经被销毁
```

构造期使用 `kxApp` 还会触发 bug#418473 一类的"半初始化对象被使用"故障——`activeApp()` 在构造未完成时被调用，会让事件循环、焦点回调提前接触到尚未初始化的 `KApplication`。

### 适用范围

本规则适用于 **共享代码**（`kxshare`、`kcomctl`、`plugin_bundle` 公共模块等）。组件代码若已通过 `USE_CUSTOMIZE_KXAPP` 在 `stdafx.h` 中将 `kxApp` 重定向到组件静态实例（如 `KxEtApplication::instance()`），可在构造函数中使用，但 **`KxApplication` / `KApplication` 自身及其早期成员对象的构造函数除外**（此时 `instance()` 尚未赋值，返回 nullptr）。

**[CRITICAL] OP10.1** 共享代码中，`QObject` / `QWidget` / `KCommand` 等对象的构造函数禁止使用 `kxApp` / `kApp`。应通过构造函数显式传入 `KApplication*` 参数，或从 `host` / `parent` 等 `QObject` 反查所属 application。

```cpp
// 错误：构造期 kxApp 可能指向其他组件，导致 skin/coreApp 注册到错误的组件
KQuickHelpFoldListCommand::KQuickHelpFoldListCommand(QObject* host, QObject* parent)
    : KListCommand(host, parent)
{
    kxApp->skin()->regIconColorGroupObject(this, "Default");
    setIcon(kxApp->skin()->bindIconColor(this, kxApp->loadIcon("more_kd")));
}

// 正确：从 host 反查所属 application
KQuickHelpFoldListCommand::KQuickHelpFoldListCommand(QObject* host, QObject* parent)
    : KListCommand(host, parent)
{
    if (auto app = KMainWindow::getApplication(host))
    {
        if (auto skin = app->skin())
        {
            skin->regIconColorGroupObject(this, metaObject()->className());
            setIcon(skin->bindIconColor(this, app->loadIcon("more_kd")));
        }
    }
}
```

**[CRITICAL] OP10.2** `KApplication` / `KxApplication` 派生类的构造函数体内，以及其成员对象的构造函数中，禁止通过 `kxApp` / `kApp` / 组件静态 `instance()` 间接拿当前对象。应使用 `this` 或显式传入的 `KApplication*`。

```cpp
// 错误：构造期 kApp = getActiveApp() 仍是上一个组件
KCommands::KCommands(QObject* host, QObject* parent, KCommands* prevLevel)
    : QObject(parent), m_host(host)
{
    m_flags.usecmdref = (kApp->applicationName() == "wpp");
    // 用户当前在 WPS，懒加载 WPP 时此处 kApp 是 WPS，usecmdref 被错误初始化
}

// 正确：构造函数接收 host application，使用 host 自身
KCommands::KCommands(QObject* host, QObject* parent, KCommands* prevLevel)
    : QObject(parent), m_host(host)
{
    if (auto app = KMainWindow::getApplication(host))
        m_flags.usecmdref = (app->applicationName() == "wpp");
}

// 正确：上层（KApplication 构造函数）传 this 进来
class KApplication {
    KApplication() {
        m_cmds = new KCommands(this, /*parent*/nullptr, nullptr, this);
        // 把自己作为 ownerApp 传给 KCommands，KCommands 内部存为成员
    }
};
```

**[WARNING] OP10.3** 类的构造函数若需要 `KApplication*` 上下文，应显式接收并保存为成员变量，全类禁止再使用 `kxApp` / `kApp`。已有正确实践参考 `KxMainWindow`：

```cpp
// 正确：构造函数显式接收 KxApplication*，保存为 m_kxApp
KxMainWindow::KxMainWindow(KxApplication* pApp, IKMainWindow* coreWin, bool bCommonMdiArea)
    : KMainWindow()
    , m_kxApp(pApp)
{
    // 全函数体使用 m_kxApp，不使用 kxApp
    QString appName = m_kxApp->applicationName().toLower();
    SetShieldButton(m_kxApp->startupInfo()->ShieldButton());
}
```

**[WARNING] OP10.4** 析构函数中使用 `kxApp` 必须先做空检查，且优先使用 `kApp`（`KxApplication` 早于 `KApplication` 析构）。全局/静态对象的析构函数中使用 `kxApp` 必须明确判断 application 是否已被销毁。

```cpp
// 错误：析构期 kxApp 可能已为 nullptr，或对象已半销毁
MyHelper::~MyHelper()
{
    kxApp->skin()->unregister(this);
}

// 正确：优先 kApp，做空检查
MyHelper::~MyHelper()
{
    if (auto app = kApp)
    {
        if (auto skin = app->skin())
            skin->unregister(this);
    }
}

// 正确：成员持有，析构时使用成员而非 kxApp
MyHelper::~MyHelper()
{
    if (m_app && m_app->skin())
        m_app->skin()->unregister(this);
}
```

**[SUGGESTION] OP10.5** 检视构造函数时，凡 `kxApp->...` / `kApp->...` 调用都应视为缺陷线索；尤其在以下场景必须改为显式 ownership 传递：

- 注册到 application 级别服务（如 `skin->regIconColorGroupObject`、`commands()->register`、`idleSvr()->add`）
- 读取组件属性（`applicationName()`、`startupInfo()`、`childProcess()`）
- 连接 application 的信号槽（`connect(kxApp, ...)`）

## Checklist 速查表

| # | 检查项 | 错误模式 | 正确模式 |
|---|--------|---------|---------|
| 1 | static 局部变量存储组件状态？ | `static bool flag` | 成员变量或按 AppType 索引的 Map |
| 2 | 异步/延迟中直接用 kxApp？ | `QTimer::singleShot(0, []{kxApp->...})` | 构造时缓存 `m_app = kxApp` |
| 3 | 对话框/命令 ID 可能跨组件重复？ | `DECLARE_DIALOG_FACTORY(X, ID_Same)` | 使用组件前缀的 ID |
| 4 | 用 KDrawHelper 获取组件皮肤？ | `KDrawHelper::getColorFromTheme(...)` | `KDrawHelpFunc::getColorFromTheme(widget, ...)` |
| 5 | 通过 kxApp 访问 KCoreApp 成员？ | `kxApp->getDcInfo()` | `kcoreApp->getDcInfo()` 或 `KDcInfoCInstance` |
| 6 | 使用 Windows 特有 API？ | `HANDLE`, `WaitForMultipleObjects` | `QThread`, `QSemaphore` |
| 7 | winId 用 32 位类型？ | `int wid = containedWindow()` | `qint64 wid = WINtoQINT64(containedWindow())` |
| 8 | 获取主窗口用 this？ | `QWidget* mw = this` | `QWidget* mw = this->window()` |
| 9 | 通过 kxApp->coreApplication() 获取 IKApplication？ | `kxApp->coreApplication()` | `coreObject->GetApplication()` 或通过 widget 定位 |
| 10 | IKApplication* 缓存在 static 变量？ | `static IKApplication* s_app` | 成员变量或每次通过上下文动态获取 |
| 11 | qobject_cast 从 QApplication::instance() 获取 KxApp？ | `qobject_cast<KxApplication*>(QApplication::instance())` | 使用 `kxApp` 宏或 `KShellAppsMgr` |
| 12 | 在 KxApplication 上调用 QApplication 特有方法？ | `kxApp->setAttribute(...)` | `promeApp->setAttribute(...)` |
| 13 | 共享代码中假设 kxApp 指向特定组件？ | 无条件使用 `kxApp` | 通过 widget/coreObject 上下文或 AppType 获取 |
| 14 | 构造函数中使用 kxApp/kApp？ | `MyWidget() { kxApp->skin()->... }` | 构造函数显式传入 `KApplication*` 或从 host/parent 反查 |
| 15 | KApplication 派生类构造期取自身？ | `kApp->applicationName()` 在 KApplication 构造链内 | 用 `this` 或显式参数 |
| 16 | 析构函数无保护使用 kxApp？ | `~MyHelper() { kxApp->skin()->... }` | 优先 `kApp` + 空检查，或使用成员变量 |
