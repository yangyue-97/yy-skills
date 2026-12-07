# wps-android-pad-features Android Pad 平台特性详细说明

本文件为 SKILL.md 中[平台特性]中[Android Pad特性]模块提供好/坏代码对比。
[详细规则]中所有子项皆标记为[CRITICAL]，如果子项自己标记为[WARNING]或[SUGGESTION]，则按照子项自己标记的严重程度输出。

> **注意**：Android 单进程模式（`WPS_ONEPROCESS_MODE`）相关通用规则已统一收录于 [wps-oneprocess-features.md](wps-oneprocess-features.md)。本文件记录 Android Pad 平台独有的规则。

# 详细规则

## AP-1 平台宏使用规范

Android 专属逻辑必须使用 `Q_OS_ANDROID`（Shell 层/Qt 层）或 `X_OS_ANDROID`（内核层）。

关键陷阱：Android 上 `Q_OS_LINUX` 为 `true`，因此 `#ifdef Q_OS_LINUX` 的代码会同时覆盖 Android 和桌面 Linux。如果逻辑仅适用于桌面 Linux，必须显式排除 Android。

| 场景 | 规范用法 | 说明 |
|------|---------|------|
| Android 专属（Shell 层） | `#ifdef Q_OS_ANDROID` | Qt 层 Android 判断 |
| Android 专属（内核层） | `#ifdef X_OS_ANDROID` | 内核层 Android 显式声明 |
| Linux 通用（含 Android） | `#ifdef Q_OS_LINUX` | 注意 Android 属于 Linux 子集 |
| 排除 Android 的 Linux 逻辑 | `#if defined(Q_OS_LINUX) && !defined(Q_OS_ANDROID)` | 明确排除 Android |
| CMake 层 | `OS_ANDROID` | 与代码层宏对齐 |
| KUIP 平台过滤器 | `platform=android` | 逗号分隔多平台 |
| 单进程整合模式 | `WPS_ONEPROCESS_MODE` / `Q_OS_ANDROID` | ET/WPS/WPP 三组件共享同一进程 |

**错误示例：**

```cpp
// 错误：仅桌面 Linux 的 fork 逻辑，但 Android 也会进入
#ifdef Q_OS_LINUX
pid_t pid = fork();
if (pid == 0) { /* child process */ }
#endif
```

**正确示例：**

```cpp
#if defined(Q_OS_LINUX) && !defined(Q_OS_ANDROID)
pid_t pid = fork();
if (pid == 0) { /* child process */ }
#endif
```

---

## AP-2 禁止多进程创建（单进程整合模式）

Android 使用 `WPS_ONEPROCESS_MODE`，ET/WPS/WPP 三组件共享同一进程，云服务以线程模式运行。

- 禁止使用 `QProcess`、`fork()`
- 云服务代码必须通过 `#if WPS_FEATURE(oneprocess_cloud_mode)` 宏隔离
- 定义位于 `toolchain/features/wps_package_features.cmake`

**错误示例：**

```cpp
void startBackup()
{
#ifdef Q_OS_LINUX
    pid_t pid = fork();  // 错误：Android 也是 Linux，但禁止 fork
#endif
}
```

**正确示例：**

```cpp
void startBackup()
{
#if defined(Q_OS_LINUX) && !defined(Q_OS_ANDROID)
    pid_t pid = fork();  // 仅桌面 Linux
#else
    DoAutoSave();  // Android/iOS: 进程内备份
    PostAutoSaveStateEvent();
#endif
}
```

---

## AP-3 云线程崩溃影响范围

云服务线程与主进程共享地址空间，云服务崩溃将直接导致整个主进程崩溃。

审查要点：
- 引入新的云服务功能前需评估第三方库稳定性和异常处理
- 高崩溃率的云服务模块应有专项治理
- 不可假设云服务崩溃是隔离的

---

## AP-4 禁止云线程直接创建 UI

Android Service 进程不支持 UI 渲染线程。所有 UI 操作必须通过 IPC 转发到主进程。

**错误示例：**

```cpp
// 在云线程中直接创建 UI 控件
void CloudThread::showUploadDialog()
{
    auto dialog = new QDialog();  // 错误：云线程禁止 UI 操作
    dialog->show();
}
```

**正确示例：**

```cpp
// 通过 IPC 转发 UI 任务到主进程
void CloudThread::requestShowUploadDialog()
{
    UITaskMessage msg;
    msg.type = UITask_ShowUploadDialog;
    msg.params = ...;
    ipcChannel->sendUITask(msg);  // 主进程接收后路由到 UI 模块
}
```

关键实现文件：
- `plugin_support_bundle/kwpslive_support/qingipc/src/kqingipc.cpp`
- `plugin_bundle/shell2/plugins/kwpslive/wpscloudsvrwrapper/src/kwpscloudsvrwrapperins.cpp`

---

## AP-5 动态库加载必须通过 ElfLoader

Android 系统屏蔽了 `rpath` 能力，不支持自动加载同级目录的依赖库。

- 禁止直接使用 `System.loadLibrary()` 或 `dlopen()` 加载非 APK 内置的 SO
- 必须通过 ElfLoader 统一管理，运行时解析 ELF 依赖并生成依赖图
- ElfLoader 支持从自定义目录加载 native 库并自动补齐依赖

**错误示例：**

```cpp
// 错误：直接 dlopen 非 APK 内置 SO
void* handle = dlopen("/data/data/com.kingsoft.office/plugins/libplugin.so",
                      RTLD_NOW);
```

**正确示例：**

```cpp
// 通过 ElfLoader 加载，自动解析依赖
ElfLoader::instance()->loadLibrary("libplugin.so",
    {"/data/data/com.kingsoft.office/plugins/"});
```

---

## AP-6 Java/C++ 层统一加载接口

Java 层和 C++ 层加载同一 SO 时必须使用统一的加载接口，避免重复加载导致符号冲突。

审查要点：
- 检查是否存在 Java 层 `System.loadLibrary("xxx")` 和 C++ 层 `dlopen("libxxx.so")` 加载同一库
- 确保依赖图正确，避免循环依赖
- 新增 SO 依赖时核实依赖闭包

---

## AP-7 安装包 filelist.txt 完整性与范围

Android 白名单文件位于 `misc_bundle/support/newsetup_android/filelist.txt`。

| 文件类型 | 映射规则 | 示例 |
|---------|---------|------|
| 动态库 (.so) | 映射到 `/arm64-v8a/` | `/office6/libkso.so => /arm64-v8a/libkso.so` |
| Java 库 (.jar) | 映射到 APK 根目录 | `/office6/qt/java/QtAndroid.jar => /QtAndroid.jar` |
| Qt 插件 | 映射到 `assets/` | `libqgif.so => /../src/main/assets/qt/plugins/imageformats/libqgif.so` |
| 资源文件 | 映射到 `assets/` | `/office6/addons/xxx/ => /../src/main/assets/addons/xxx/` |

排除规则特性：
- `!` 前缀排除文件/目录
- `<D>` 仅 Debug 打包，`<R>` 仅 Release 打包
- `[_package_files && aarch64]` 条件匹配

触发条件：插件、SO、bundle、资源的新增/删除/改名/移动，产物路径、平台/构建条件或运行时依赖变化，以及 filelist/打包脚本变更（包括纯非 C++ diff）。必须执行 [Pad 清单专项流程](../../wps-pad-filelist-check/SKILL.md)。

- **AP-7.1 [CRITICAL] 必需产物完整性**：确认目标 Android 配置需随包交付的产物或运行时依赖，在生效清单中必须被覆盖且映射到正确的加载路径。须检查导入、通配符、排除、架构及 Debug/Release 条件；按模块名搜索只是入口。已由目录/通配符覆盖的产物不要求再加独立条目。
- **AP-7.2 [WARNING] 交付范围一致性**：删除/改名/迁移后核对旧项和新项；平台、架构、版本或通配符范围变更不得把有明确排除/交付约束的产物带入目标包。必须证明源文件实际存在且会被有效规则拷贝，单纯残留清单文字不等于多包。若直接证据证明因此覆盖正确产物、导致功能失效或打包失败，升级为 **CRITICAL**。
- 证据必须串起本次 diff、目标构建/交付约束、实际产物及有效清单规则。PC 清单命中或 Pad 搜索未命中均不足以独立报错。上下文不全时在覆盖说明标“未完成”，不报告缺陷。

---

## AP-8 安全函数 ks_* 在 Android 执行边界检查

Android 上 `WPS_BUILD_LIBSAFEC=TRUE`，`USE_SECURITY_FUNCTION` 宏已定义。`ks_memcpy_s()` / `ks_strcat_s()` 等函数在 Android 上会执行边界检查。

业务代码必须统一使用 `ks_*` 系列函数，不可直接调用标准 C 函数（`memcpy`/`strcpy`/`strcat`），否则绕过安全检查。

```cmake
# toolchain/cmake/wps.cmake
if(OS_OHOS OR OS_ANDROID)
    set(WPS_BUILD_LIBSAFEC TRUE CACHE BOOL "build use security clib")
endif()
```

**错误示例：**

```cpp
memcpy(dest, src, count);   // 绕过 Android 边界检查
strcat(buf, appendStr);      // 绕过 Android 边界检查
```

**正确示例：**

```cpp
ks_memcpy_s(dest, destSize, src, count);
ks_strcat_s(buf, bufSize, appendStr);
```

---

## AP-9 触控事件必须设置 WA_AcceptTouchEvents

控件必须设置 `Qt::WA_AcceptTouchEvents` 属性才能接收 Touch 事件，否则事件不会传递。

**错误示例：**

```cpp
// 错误：未设置属性，touch 事件不会到达此控件
class MyWidget : public QWidget {
    MyWidget() {
        // 遗漏 setAttribute
    }
    void touchEvent(QTouchEvent *event) override { ... }
};
```

**正确示例：**

```cpp
class MyWidget : public QWidget {
    MyWidget() {
        setAttribute(Qt::WA_AcceptTouchEvents);
    }
    void touchEvent(QTouchEvent *event) override { ... }
};
```

常见坑点：
- touch 事件仅被一个控件接收，一旦 accept 了 touchBegin 不再传递
- touch 事件中 `QCursor::pos()` 不可靠，应使用 touch 事件本身坐标
- 父控件 accept touch 后可能导致子控件 mouse 事件不产生

---

## AP-10 触控框架使用模板 [WARNING]

使用 `KLiteGestureSupport` 注册手势的推荐模板：

```cpp
KLiteGestureSupport::grabGesture(widget, Tap | Pan | Drag | TapAndHold);
KLiteGestureSupport::setGestureAttribute(widget,
    GA_AutoIgnoreMouseOverState, true);
KLiteGestureSupport::setGestureAttribute(widget,
    GA_AutoIgnoreSystemSynthesizedMouseEvents, true);
KLiteGestureSupport::setGestureAttribute(widget,
    GA_BlockSystemPressAndHoldGesture, true);

// 鼠标式交互控件可直接用 TapToMouse
KLiteGestureSupport::installGestureFilter(widget,
    new KxTapToMouseSinkFilter(widget));
```

6 个自定义手势识别器：

| 手势 | 识别器 | 说明 |
|------|--------|------|
| Tap | KxTapGestureRecognizer | 单击/双击/三击 |
| TapAndHold | KxTapAndHoldGestureRecognizer | 长按 |
| Pan | KxPanGestureRecognizer | 平移/滚动/惯性滚动 |
| HoldDrag | KxDragGestureRecognizer | 长按后拖动 |
| Pinch | KxPinchGestureRecognizer | 双指缩放/平移 |
| HeavyTap | KxHeavyTapGestureRecognizer | 重按 |

关键文件：
- `shell_bundle/shell2/pointerinput/src/gesture/kxgesturesink.cpp`
- `shell_bundle/shell2/pointerinput/src/gesture/kxgesturerecognizer.cpp`
- `core_bundle/office/common/kgesturehelper.cpp` — `KGestureHelper::OnGesture` 路由

---

## AP-11 Android WebView JSAPI 通信 [WARNING]

Android 端使用系统 WebView 替代 CEF，JSAPI 通过 `window.prompt` 同步调用。

调用链路（前端 → 客户端）：
1. 前端 `window.prompt(标志JSON, 参数JSON)`
2. `WebChromeClient.onJsPrompt()` 拦截
3. JNI 调用 C++ 层
4. `KJCWebJSApiService::verifyPromptInfoForJSApi()` 验证格式
5. `KJCWebJSApiService::executeJSApiByJsonString()` 复用 CEF 执行路径
6. `JsPromptResult.confirm()` 返回结果

调用链路（客户端 → 前端）：
1. `KJCWebJavaScriptHandler::executeJavaScriptByFunction()`
2. 构造 JS 字符串 `window.evaluateWebFunction({...})`
3. `WebView.evaluateJavascript(script, callback)`

JS 注入入口：`KJCWebJSApiService::createWebJSApiWebJavaScriptString()` 读取 `nativewebkitjscore.js`。

关键文件：
- `api_bundle/api/jsapi/ksowebjscore/src/kjcwebjsapiservice.cpp`
- `core_bundle/framework/ksolite/kwebview/` — Android WebView 容器封装
- `plugin_bundle/shell2/plugins/kandroidwebview` — Android WebView 插件实现

---

## AP-12 JNI 适配层 [WARNING]

Android 采用以 Java 为中心的应用架构，关键适配点：

| 能力 | 技术方案 |
|------|---------|
| Activity 解耦 | `KActivity` 继承 `QtActivity`，通过 JNI 桥接 |
| Intent 统一转发 | `KIntentHandler` 全局处理，支持 `ACTION_VIEW` / `ACTION_SEND` |
| 应用生命周期 | Qt `main()` + `QApplication::exec()` 阻塞式 vs Android Activity 驱动 |
| UI 渲染 | Qt OpenGL/Vulkan 需绑定 Android Surface |
| 输入法 | Android `InputConnection` 协议 vs Qt 文本输入模型 |
| 系统服务 | 剪贴板、无障碍等仅提供 Java API |

审查要点：
- 新增 JNI 接口需检查线程安全（JNI 环境绑定线程）
- 避免在 JNI 回调中长时间阻塞 UI 线程

---

## AP-13 内存压力响应 [WARNING]

云服务线程内存合入主进程后，整体内存占用上升。Android 系统在内存紧张时直接终止进程（OOM Kill）。

云服务相关缓存应注册并响应 `onTrimMemory()` 回调，在收到内存警告时主动释放非必要缓存。

---

## AP-14 备份中心条件编译

原来 Linux 平台（包括 Android）通过 `fork()` 创建独立备份进程。Android 由于单进程整合模式无法 fork 子进程，需改用 Darwin 的进程内备份机制。

**错误示例：**

```cpp
// 错误：Android 也进入此分支，但无法 fork
#ifdef Q_OS_LINUX
pid_t pid = fork();
#endif
```

**正确示例：**

```cpp
#if defined(Q_OS_LINUX) && !defined(Q_OS_ANDROID)
pid_t pid = fork();  // 仅桌面 Linux
#elif defined(X_OS_DARWIN) || defined(X_OS_ANDROID)
DoAutoSave();  // Android/iOS: 进程内备份
PostAutoSaveStateEvent();
#endif
```

关键文件：
- `core_bundle/framework/kso/io/autosaveimpl.cpp`
- `shell_bundle/shell2/kxshare/src/kxautosavemanager.cpp`

---

## AP-15 文档加密单进程实例隔离

Android 是 `ONEPROCESS_MODE`，原代码让所有组件共享同一个 `KxDocPermissionInstance` 实例导致冲突。

修复方案：为 ET/WPS/WPP 三个组件分别创建独立的 `KxDocPermissionInstance` 对象（使用不同属性名）。

审查要点：
- 在单进程模式下新增全局单例/共享实例时，检查是否需要按组件隔离
- 关键文件：`plugin_bundle/shell2/plugins/docpermission/src/kxdocpermissioninstance.cpp`

---

## AP-16 第三方库动态编译与 RTTI

Crypto++ 库的 AES-CBC 加密在 Android Debug 版本静态链接时，`-fvisibility=hidden` 导致 `libc++abi` 的 typeinfo 比较失败。

修复方案：在 vcpkg 构建配置中将 Crypto++ 改为动态库（`BUILD_SHARED=ON`），通过动态库的独立符号表避免跨模块 RTTI 符号冲突。

审查要点：
- 新增第三方库如需 RTTI（`dynamic_cast`、`typeid`）支持，评估是否需要动态编译
- 检查 `-fvisibility=hidden` 对跨模块类型识别的影响

---

## AP-17 16KB 页面大小对齐

提交到 Google Play 且以 Android 15 及更高版本为目标平台的应用，必须在 64 位设备上支持 16KB 页面大小。

| 场景 | 结果 |
|------|------|
| 4k 对齐包在 16k 机器上 | 启动崩溃 |
| 16k 对齐包在 4k 机器上 | 正常运行 |
| 16k 对齐包在 16k 机器上 | 正常运行 |

涉及范围：三方库、Qt、WPS 非核心与核心、Linux 交叉编译库。

审查要点：
- 新增或更新的 SO 必须确保 16KB 对齐
- 包体积会因对齐填充略有增加

---

## AP-18 SSL 证书配置 [WARNING]

Android 平台的系统 CA 证书库位置在 `resources` 目录。HTTPS 连接必须验证服务器 SSL 证书。

修复方案：在应用包中内置 `cacert.pem` 并通过 `CURLOPT_CAINFO` 显式指定给 CURL。

关键文件：`core_bundle/office/security/sdk/src/http_client.cpp`

审查要点：
- 新增 HTTPS 请求需确认 SSL 证书路径配置
- 禁止跳过 SSL 证书验证（`CURLOPT_SSL_VERIFYPEER = false`）
