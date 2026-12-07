# wps-ios-pad-features iPadOS Pad 平台特性详细说明

本文件为 SKILL.md 中[平台特性]中[iPadOS Pad特性]模块提供好/坏代码对比。
[详细规则]中所有子项皆标记为[CRITICAL]，如果子项自己标记为[WARNING]或[SUGGESTION]，则按照子项自己标记的严重程度输出。

> **注意**：iOS 单进程模式（`WPS_ONEPROCESS_MODE`）相关通用规则已统一收录于 [wps-oneprocess-features.md](wps-oneprocess-features.md)。本文件记录 iPadOS Pad 平台独有的规则。

# 详细规则

## IP-1 平台宏使用规范

iOS 专属逻辑必须使用 `X_OS_IOS` / `Q_OS_IOS`；Darwin 通用逻辑（macOS + iOS 共用）使用 `Q_OS_DARWIN` / `X_OS_DARWIN`；禁止用 `X_OS_MACOS` 包裹 iOS 代码。

CMake 层使用 `OS_DARWIN` / `DARWIN` 与代码层宏对齐。KUIP 平台过滤器：通用 `platform=darwin`，仅 macOS `platform=mac`，仅 iOS `platform=iOS`。

**错误示例：**

```cpp
// 错误：X_OS_MACOS 不包含 iOS
#ifdef X_OS_MACOS
void doSomethingForApplePlatform() { ... }
#endif
```

**正确示例：**

```cpp
// Darwin 通用逻辑（macOS + iOS）
#ifdef Q_OS_DARWIN
void doSomethingForApplePlatform() { ... }
#endif

// iOS 专属逻辑
#ifdef X_OS_IOS
void doSomethingForiOS() { ... }
#endif

// macOS 专属逻辑
#ifdef X_OS_MACOS
void doSomethingForMacOnly() { ... }
#endif
```

---

## IP-2 禁止多进程创建

iOS 系统禁止应用主动派生子进程。所有云服务逻辑必须在主进程内以线程模式运行。

- 禁止使用 `QProcess`、`fork()`、`exec()`
- 云服务代码必须通过 `oneprocess_cloud_mode` 特性宏隔离
- 定义位于 `toolchain/features/wps_package_features.cmake`

**错误示例：**

```cpp
void startCloudService()
{
    QProcess process;
    process.start("cloud_service");  // 错误：iOS 禁止创建子进程
}
```

**正确示例：**

```cpp
void startCloudService()
{
#if WPS_FEATURE(oneprocess_cloud_mode)
    // iOS/Android: 以线程模式加载云服务
    QLibrary lib(krt::dirs::frameworks() + "/" +
                 krt::dirs::getLibRelativePath("wpscloudsvrwrapper"));
    auto RunWpsCloudSvr = (RunFunc)lib.resolve("RunWpsCloudSvr");
    RunWpsCloudSvr(cmdLine);
#else
    // 其他平台: 传统多进程路径
    _startQingProcess();
#endif
}
```

---

## IP-3 IPC 通知机制

iOS 上 `NSDistributedNotificationCenter` 不可用（仅限进程内），必须使用项目封装的 `KSignalListener` / `KSignalSender`，其内部已通过 `#ifdef Q_OS_IOS` 自动切换到 `NSNotificationCenter`。

**错误示例：**

```objc
// 错误：iOS 上 NSDistributedNotificationCenter 不可用
[[NSDistributedNotificationCenter defaultCenter]
    postNotificationName:@"WPSCloudEvent" object:nil];
```

**正确示例：**

```cpp
// 使用项目封装，自动兼容 iOS/macOS
KSignalSender sender;
sender.send("WPSCloudEvent", data);
```

---

## IP-4 动态库路径规范（动态库平铺）

iOS App Store 审核要求 Frameworks 目录下的动态库平铺，不再存在 `office6/` 或 `addons/` 子目录。路径拼接必须使用：

```cpp
krt::dirs::frameworks() + "/" + krt::dirs::getLibRelativePath(moduleName, libName)
```

- `getLibRelativePath()` 在 iOS 返回 `"./libName"`，其他平台返回 `"./addons/moduleName/libName"`
- 推荐通过 `KPluginConfig::getPluginPath()` 或 `KPluginManager::getPluginPath()` 获取
- `KLibraries::load()` 传入 `getLibRelativePath()` 返回的路径可自动适配

**错误示例：**

```cpp
// 错误：硬编码路径，iOS 平铺后不存在此路径
QString path = frameworks() + "/office6/addons/kdcsdk/kdcsdk.framework";
QLibrary lib(path);
```

**正确示例：**

```cpp
QString path = krt::dirs::frameworks() + "/" +
               krt::dirs::getLibRelativePath("kdcsdk", "kdcsdk");
QLibrary lib(path);
```

---

## IP-5 触控：禁止使用 AppKit API

iOS 不提供 AppKit 框架（`NSFont`、`NSFontManager`、`NSFontDescriptor`），必须使用 CoreText C API。

**错误示例：**

```objc
// 错误：iOS 上 NSFontManager 不可用
NSFontManager* fontManager = [NSFontManager sharedFontManager];
NSFont *font = [fontManager convertFont:currentFont toHaveTrait:NSBoldFontMask];
```

**正确示例：**

```objc
#ifdef X_OS_IOS
// iOS: CoreText C API
CTFontDescriptorRef fontDescriptor = CTFontDescriptorCreateWithAttributes(attributes);
CTFontRef currentFont = CTFontCreateWithFontDescriptor(fontDescriptor, 0.0, NULL);
CTFontRef modifiedFont = CTFontCreateCopyWithSymbolicTraits(
    currentFont, 0.0, NULL, traits, traits);
#elif defined(X_OS_MACOS)
// macOS: AppKit API
NSFontManager* fontManager = [NSFontManager sharedFontManager];
NSFont *font = [fontManager convertFont:currentFont toHaveTrait:NSBoldFontMask];
#endif
```

---

## IP-6 WKWebView JSAPI 拦截

iPad 端使用 WKWebView 替代 CEF，JSAPI 通过 `window.prompt` 同步调用实现。拦截点在 WKUIDelegate 的 `runJavaScriptTextInputPanelWithPrompt` 方法中，仅 `Q_OS_IOS` 分支编译。

关键调用链：
1. 前端 `window.prompt(标志JSON, 参数JSON)`
2. `WKUIDelegate: -webView:runJavaScriptTextInputPanelWithPrompt:` 拦截（`kwkwebviewimpl.mm`）
3. `KJCWebJSApiService::verifyPromptInfoForJSApi()` 验证格式
4. `KJCWebJSApiService::executeJSApiByJsonString()` 复用 CEF JSAPI 执行路径
5. `completionHandler` 返回结果字符串

审查要点：
- 新增 JSAPI 功能时不可引入 CEF 头文件或 V8 绑定代码
- `QEventLoop` 同步机制确保 prompt 阻塞等待
- 关键文件：`api_bundle/api/jsapi/ksowebjscore/src/kjcwebjsapiservice.cpp`

---

## IP-7 安全函数 ks_* 在 iOS 的退化行为 [WARNING]

iOS 上 `WPS_BUILD_LIBSAFEC=FALSE`，`USE_SECURITY_FUNCTION` 宏不定义。`ks_memcpy_s()` / `ks_strcpy_s()` 等退化为标准 C 函数调用，`destSize` 参数被忽略。

业务代码仍须统一使用 `ks_*` 系列函数（不可直接调用 `memcpy`/`strcpy`），以保证在 Android/Linux/Windows 上有边界检查。

**错误示例：**

```cpp
// 错误：直接使用标准 C 函数，绕过其他平台的安全检查
memcpy(dest, src, count);
strcpy(dest, src);
```

**正确示例：**

```cpp
ks_memcpy_s(dest, destSize, src, count);
ks_strcpy_s(dest, destSize, src);
```

---

## IP-8 插件不支持在线下发

iOS App Store 禁止运行时从网络下载执行可执行代码。`isForbidDispatchPluginPlatform()` 在 iOS 下硬编码返回 `true`，`isSupportOnlinePlugin()` 返回 `false`。

所有插件必须通过跟包预装方式交付，配置在 `plugin_bundle/shell2/plugincfg/data_cfg/setupplugincfg/ios/setupplugin.plg`。

审查要点：
- 新增插件不可设置 `location="online"`
- 不可依赖 Distributer 下载链路
- dll 类型编译为 Framework 静态跟包

---

## IP-9 keyWindow 获取方式 [WARNING]

`UIApplication.keyWindow` 已弃用，必须遍历 `connectedScenes` 获取。

**错误示例：**

```objc
UIWindow *window = UIApplication.sharedApplication.keyWindow;
```

**正确示例：**

```objc
UIWindow *keyWindow = nil;
for (UIWindowScene *scene in UIApplication.sharedApplication.connectedScenes) {
    if (scene.activationState == UISceneActivationStateForegroundActive) {
        for (UIWindow *window in scene.windows) {
            if (window.isKeyWindow) { keyWindow = window; break; }
        }
    }
}
```

---

## IP-10 窗口安全区域适配 [WARNING]

使用 `KCocoaCommon::getSafeAreaInsets()` 获取安全区域。注意版本差异：

- iOS 26.0+：系统浮动窗口标题栏高度回退值为 32pt
- 旧版本：默认状态栏高度回退值为 24pt，额外减去 4pt 微调
- `isNeedHeaderBarOffset()` 在 iOS 26.0+ 根据 `iPadMaximized` 属性判断是否需要标题栏偏移

审查要点：
- 不可硬编码安全区域值
- 窗口化模式（Stage Manager）下安全区域可能与全屏时不同
- `maxSizeAction` 每次 bounds 变化都立即执行，不受防抖影响

---

## IP-11 KCocoaCommon 双文件实现

`KCocoaCommon` 头文件 `kcocoacommon.h` macOS/iOS 共用，实现文件按平台分离：
- `kcocoacommon.mm` — macOS 实现
- `kioscommon.mm` — iOS 实现

**规则：**
- 新增跨平台接口：在 `kcocoacommon.h` 声明，同时在两个 `.mm` 文件各自实现
- 新增 iOS 专有接口：在头文件中用 `#ifdef Q_OS_IOS` 包裹声明，仅在 `kioscommon.mm` 实现
- iOS 上不适用的 macOS 专有能力在 `kioscommon.mm` 中实现为空函数体
- 调用方只需 `#include <ksolite/kcocoacommon.h>`，不可直接 include `.mm` 文件

**错误示例：**

```cpp
// 错误：只在 kcocoacommon.mm 实现，iOS 编译缺符号
// kcocoacommon.h
void newSharedFunction();

// kcocoacommon.mm (macOS)
void KCocoaCommon::newSharedFunction() { /* macOS impl */ }
// kioscommon.mm 中遗漏实现 → iOS 链接错误
```

---

## IP-12 新插件目录规范 [WARNING]

- 新插件统一在 `plugin_bundle/shell2/plugins/` 下开发
- 禁止在 `plugin_bundle/shell2/plugins_mac/` 下新建 iOS 专有目录或插件
- `plugins_mac/` 后续仅保留 macOS 专有逻辑
- 区分 `!IOS` 与 `MAC` 语义：`MAC` 仅 macOS 构建，`!IOS` 在所有非 iOS 平台构建

**错误示例（CMake）：**

```cmake
# 错误：在 plugins_mac 下新建 iOS 插件
# plugins_mac/CMakeLists.txt
wps_add_subdirectory(knewiosplugin IOS)
```

**正确示例（CMake）：**

```cmake
# 正确：在 plugins/ 下新建，通过条件宏控制平台
# plugins/CMakeLists.txt
wps_add_subdirectory(knewiosplugin IOS)
```

---

## IP-13 内存压力响应 [WARNING]

云服务线程内存合入主进程后，iOS 系统在内存紧张时直接终止进程（OOM Kill），无 macOS 虚拟内存兜底。

云服务相关缓存应注册并响应 `UIApplicationDidReceiveMemoryWarningNotification`，在收到内存警告时主动释放非必要缓存。

---

## IP-14 字体操作必须用 CoreText C API

iOS 上 AppKit 框架不可用。所有字体操作必须使用 CoreText C API：

| 操作 | iOS (CoreText C API) | macOS (AppKit) |
|------|---------------------|----------------|
| 创建字体描述 | `CTFontDescriptorCreateWithAttributes()` | `NSFontDescriptor fontDescriptorWithFontAttributes:` |
| 创建字体 | `CTFontCreateWithFontDescriptor()` | `NSFont fontWithDescriptor:size:` |
| 粗体/斜体变体 | `CTFontCreateCopyWithSymbolicTraits()` | `NSFontManager convertFont:toHaveTrait:` |
| 获取粗体/斜体属性 | `CTFontDescriptorCopyAttribute(kCTFontTraitsAttribute)` | `NSFontDescriptor NSFontTraitsAttribute` |
| 按需下载字体 | 不支持（`isFontNeedReplace()` 返回 false） | `NSFontManager` 触发系统下载 |
| 字体注册作用域 | `kCTFontManagerScopeProcess`（进程级） | 同 |

关键文件：`core_bundle/framework/ftex/impl/familymanager.mm`

---

## IP-15 模态窗口展示 [WARNING]

模态窗口通过 `QModalViewController` 使用 `UIModalPresentationFormSheet` 样式呈现：

- `preferredContentSize` 取对话框尺寸
- iOS 26.0+ 需从 `preferredContentSize.height` 中扣除底部安全区域
- `modalInPresentation = YES` 阻止下滑关闭
- 隐藏时 `dismissViewControllerAnimated:YES`，然后将 `QUIView` 移回 `rootViewController`

关键文件：`qtbase/src/plugins/platforms/ios/qioswindow.mm`


---

## IP-16 安装包白名单完整性与范围

触发条件：插件、framework、bundle、资源的新增/删除/改名/移动，产物路径、平台/构建条件或运行时依赖变化，以及 filelist/打包脚本变更（包括纯非 C++ diff）。必须执行 [Pad 清单专项流程](../../wps-pad-filelist-check/SKILL.md)。

`DARWIN` 包含 macOS 和 iOS/iPadOS，进入构建不等于进入安装包。`sanitize_installer.py` 按白名单裁剪 `.app`；需核对 `Coding/shell_bundle/tools/ios/packagecontrol/ios_base_filelist.txt` 及目标版本 `version_common_cn{,_international,_autotest,_international_autotest}/filelist.txt` 的导入链。

- **IP-16.1 [CRITICAL] 必需产物完整性**：确认目标 iOS 配置需随包交付的 framework/资源及其运行时依赖，在生效白名单中必须保留且与实际加载路径一致。分别核实 `Frameworks/<name>.framework/*`、`Sources/office6/addons/<name>/*` 是否对应实际产物；只有实际存在且需要的类型才要求覆盖，不得机械补两种条目。已有目录/通配符或当前版本导入覆盖时，不要求新增独立条目。
- **IP-16.2 [WARNING] 交付范围一致性**：删除/改名/迁移后核对旧项和新项；版本导入、平台条件或通配符扩大不得保留有明确排除/交付约束的产物。必须证明产物确实进入裁剪前 `.app` 且被有效白名单保留；白名单残留不能凭空生成文件。若直接证据证明因此导致功能失效或打包失败，升级为 **CRITICAL**。
- 证据必须串起本次 diff、目标构建/交付约束、实际产物及有效白名单规则；`setupplugin.plg` 注册、PC 清单命中或基础白名单搜索未命中均不能独立证明已打包或漏包。上下文不全时在覆盖说明标“未完成”，不报告缺陷。
