# 跨平台编译错误事实库（各平台参数·宏体系·实测坑）

> 本文件是 `wps-cpp-code-review` skill 的**跨平台编译事实库**，供审查判断代码会不会在某平台编译失败时查证。只记本项目特有事实（注入宏、实测坑、影响编译的平台开关）；纯构建/打包配置（filelist、包结构、优化级别）不在审查范围、本文不收录。
> **与 features 条款的分工**：本文记"查证用事实"（参数值/宏关系/坑的形态与检查方法，跨平台通用）；**禁止性条款**（违规判定+好坏代码+级别）按平台归入 `wps-mac-features.md` 等 features 文件——坑速查表里的条目若升级为正式条款，从本文移除并留指向。
>
> **⚠️ 编译参数以 `Coding/toolchain/cmake/` 当前代码为准**——下表仅是常用速查快照（避免每次 review 都去读 cmake），**用于输出 CRITICAL/WARNING 结论前必须回查源文件核对**，防止构建脚本已改动导致审查错误。涉及具体参数争议时一律以源为准。

## 1. 各平台编译器与常用 flags

查证：`rg -n 'std=|CXX_STANDARD|faligned|pre_include|visibility' Coding/toolchain/cmake/<flags文件>`。

| 平台 | 编译器 | C++ 标准 | 常用 flags |
|---|---|---|---|
| Windows | MSVC | C++17 | `/permissive-` 默认开 |
| Linux (gcc) | gcc | **C++14**（硬编码 `-std=c++14`） | `-fsigned-char -Werror=return-type`；强制包含 `linux_pre_include.h` |
| Linux (clang) | clang | C++17 | `-Werror=return-type -Werror=mismatched-new-delete -Werror=extra-tokens`；同样强制包含 linux_pre_include.h |
| Mac | appleclang | C++17 | `-fvisibility=hidden`；deployment target 默认 10.13；已全局 `-faligned-allocation` |
| iOS | clang | C++17 | visibility hidden；模拟器有 `X_IOS_SIMULATOR` |
| Android | clang(NDK) | C++17 | 走 clang_flags；部分 arch `-fsigned-char` |
| OHOS | clang(OHOS NDK) | C++17 | WPS 自建 sysroot（缺桌面 glibc 头） |

**两条最高频结论**：① Linux-gcc=C++14 → C++17-only 特性（`std::optional/variant/string_view`、结构化绑定、`if constexpr` 等）在 Linux-gcc target 直接编译失败；② `linux_pre_include.h` 强制包含 `<mutex>/<memory>/<string.h>` 等 → Linux 能编不代表 Windows 能编（漏 include 假阴性），Windows 显式 include 不能省。

## 2. 平台宏体系

**`Q_OS_*` 为本项目注入（非编译器标准行为）**，注入关系查证：`rg -n 'Q_OS_' Coding/toolchain/cmake/wps_internal.cmake`：
- Android → `Q_OS_ANDROID Q_OS_LINUX Q_OS_UNIX`；OHOS → `Q_OS_OHOS Q_OS_LINUX Q_OS_UNIX`；Linux → `Q_OS_LINUX Q_OS_UNIX`
- Mac → `Q_OS_MACOS Q_OS_MAC Q_OS_DARWIN Q_OS_UNIX`；**iOS → `Q_OS_IOS Q_OS_MAC Q_OS_DARWIN Q_OS_UNIX`（iOS 下 `Q_OS_MAC` 也为真，分支易误入 Mac 专属代码）**
- ⚠️ `Q_OS_OHOS` 非官方宏，是本项目注入的

**CMake OS 变量**（以 `wps.cmake` 为准）：`OS_WIN/OS_LINUX/OS_OHOS/...`；**OHOS/Android 同时置 `OS_LINUX=TRUE`**。

**平台过滤 token**（`WPS_SUPPORTED_OS_LIST`，以 wps.cmake 为准）：`WIN LINUX MAC IOS OHOS ANDROID DARWIN WO ...`，组合如 `UNIX!DARWIN!OHOS`。
**取反组合陷阱（实测结论，稳定）**：`!WIN` 会同时带进 Linux/Mac/OHOS/Android——若链接依赖（如 libsafec）只有部分非 Win 平台提供，`!WIN(libsafec)` 在 Mac 上 cmake 失败；应按正向枚举写 `LINUX(libsafec)`。同理 `!WIN` ≠ `LINUX`：OHOS/Android 也被 `LINUX` 匹配（OS_LINUX 同真），需要"仅桌面 Linux"用 `LINUX!OHOS!ANDROID`。

## 3. 平台级开关

决定代码是否被编进目标（生效范围以 wps.cmake 为准）：

| 开关 | 生效范围 |
|---|---|
| `WPS_ONEPROCESS_MODE` | Mac、iOS、OHOS、Android（单进程专属代码必须包宏，桌面端不编） |
| `WPS_BUILD_LIBSAFEC` | OHOS/Android 强制 TRUE；Mac 强制 FALSE |
| `WPS_ENABLE_SKIA` | Win64/OHOS/Android/iOS/Mac/Linux(非WO) 默认 TRUE（skia 专属代码包宏） |
| `WPS_BUILD_WITH_CLASSIC` | 仅桌面 Linux（`OS_LINUX AND NOT OS_OHOS AND NOT OS_ANDROID`） |
| `WPS_FILE_TURBO_ENABLE` | OHOS 强制开 |

## 4. 查证方法

1. **target 平台范围**：找模块 `CMakeLists.txt` 的 system_cond——目标平台不编该文件则该平台错误不存在；
2. **宏分支走向**：按 §2 宏表手工展开 `#if` 链逐平台核对；
3. **符号提供方式**：`rg "符号名" Coding/` 找定义（跨平台兼容层/公共头），找不到且平台确实编译才可报错——`HRESULT/BSTR` 等由兼容层提供，禁止想当然报"Windows 专有"；
4. **3rd 头可达性（易误报）**：`wps_end_package` 对非 NONE/HEADER_ONLY 包统一注入 3rd include 根（`xwares/3rd/<type>/<platform>/include/`，机制见 wps.cmake）——include 未在 `wps_use_packages` 声明的 3rd 头**不能直接报错**，需确认 3rd 产物包含它（`wps_build/vcpkg_configs/<TYPE>-<pkg>.cmake` 的 INTERFACE_INCLUDE_DIRECTORIES 可核实）。

## 5. 项目特有坑速查

**编译盲区**（同一类根因：改动在某个 平台×target 组合下**没人编**，本地/常规 CI 全绿但特定组合炸；均源自 2026-05~10 七个子仓的实际修复提交，具一般性）：

| 盲区 | 形态 | 检查方法 |
|---|---|---|
| `WEB_OFFICE_ENABLE`（WO）宏内代码 | WO 是独立编译目标，不随 Win/Linux/Mac 常规构建编；改动落在 WO 宏内且只在常规平台验证过 → WO 编译静默遗漏（funclib/io/core 多起） | 命中 `WEB_OFFICE_ENABLE` 分支（`git diff \| rg 'WEB_OFFICE_ENABLE'`）即标注"待 WO 编译验证" |
| **wpsweb 跨仓头文件联动**（wci/cgo 双仓同步） | wpsmain 与 wpsweb 两仓维护**同内容头文件对**，wo 构建 CI 逐对校验两侧 sha1 一致，一侧改了另一侧没跟 → CI 红色"head头文件校验失败"exit 1（实测两起：weberror.h、webetlink.h） | 见下方"wpsweb 头文件联动检查"专节 |
| 底层模块被动引用上层符号 | kfc/kbase 被底层化使用时引用了 kso 符号（如 `_kso_GetWoCallBack`）——底层不链上层，WO/鸿蒙编不过 | 在 kfc/kbase/alg 目录下新增非本项目符号调用时，`rg -n '符号名' Coding/ --type h` 查定义归属模块；上层符号（kso/etmain 等）= 违规；单测可行解是加 mock |
| 公共接口新增纯虚函数未同步单测桩 | test_bundle 各工程的 `Test*` 桩类继承产品接口，接口加纯虚后桩未补 → C2259 抽象类实例化，多个测试工程连环炸 | 在公共接口头加纯虚（`virtual.*= 0`）时，`rg -ln 'class Test.*I<接口名>' Coding/test_bundle/` 找到桩类并确认新纯虚有实现 |
| 同一源文件进产品包(PCH)又进测试包(无 PCH) | 产品包带 `PCH stdafx.h` 时源文件可隐式依赖其传递包含（Qt/kfc/atl 等）；测试包不带 PCH → 缺依赖编不过 | 新增 .cpp 同时出现在产品与测试 CMakeLists 时，检查其 include 是否全部显式（不靠 stdafx 传递）——无 PCH 一侧自足才安全 |

**wpsweb 头文件联动检查**（review wpsmain 侧 diff 时执行；命中即输出 CRITICAL"需同步 wpsweb 对应头文件"，file:line 标注在 diff 内的 wpsmain 侧文件上）：

受控文件对共 8 对（wpsmain 路径 → wpsweb `server/src/weboffice/cgo/` 同名文件）：

| # | wpsmain 路径 | wpsweb 文件 |
|---|---|---|
| 1 | `Coding/core_bundle/include/webbase/webdeclare.h` | `webdeclare.h` |
| 2 | `Coding/core_bundle/include/webbase/weberror.h` | `weberror.h` |
| 3 | `Coding/shell_bundle/shell2/weboffice/webet/webetlink.h` | `webetlink.h` |
| 4 | `Coding/shell_bundle/shell2/weboffice/webpdf/src/kspdftool2/api/webpdfdeclare.h` | `webpdfdeclare.h` |
| 5 | `Coding/shell_bundle/shell2/weboffice/webpdf/src/kspdftool2/api/webpdflink.h` | `webpdflink.h` |
| 6 | `Coding/shell_bundle/shell2/weboffice/webpres/webpreslink.h` | `webpreslink.h` |
| 7 | `Coding/shell_bundle/shell2/weboffice/webpres/prescallback.h` | `prescallback.h` |
| 8 | `Coding/shell_bundle/shell2/weboffice/webtext/webtextlink.h` | `webtextlink.h` |

注意：`core_bundle/include/webbase/calback.h` **不在**校验清单（wpsweb cgo 目录无对应文件）。

检查流程（三步，只读不改——**禁止为校验执行 pull/checkout 等写操作**）：

1. **查 diff 是否触碰**：`git diff --name-only <base> | grep -E 'webbase/(webdeclare\|weberror)\.h\|weboffice/(webet/webetlink\|webpres/(webpreslink\|prescallback)\|webtext/webtextlink)\.h\|kspdftool2/api/webpdf(dclare\|link)\.h'`（或直接对照上表路径清单）；未命中则跳过；
2. **找 wpsweb 工作副本**：检查 wpsmain 同级目录是否有 `wpsweb/`（如 `E:\workspace\pc\wpsmain` 的同级是 `E:\workspace\wpsweb`）；**分支名一致**（`git branch --show-current` 两仓相同，如都在 `premg_wo_*`）才直接比对，否则只提醒不比对；
3. **比对 sha1**：`sha1sum <两侧文件>`；一致 → 无问题（说明 wpsweb 已同步或两侧都没改）；不一致 → 输出 CRITICAL：两侧 sha1 不一致，需将 wpsweb 侧 `server/src/weboffice/cgo/<同名文件>` 更新为与本次 diff 后的 wpsmain 侧内容一致（通常由改动作者在同一次提交周期内同步 wpsweb，溯源标注来源 commit）。


**其他实测共性错误**（多仓多起，均确认 skill 现有条款未覆盖）：

| 模式 | 形态 | 检查方法 |
|---|---|---|
| 头文件不自足 | 依赖调用方先包含某头，或依赖 PCH/间接 include 传递的标准头（如 `<chrono>`）——换编译器（vs2022）/新 TU/测试包无 PCH 时编不过；常被"恰好先包了某头的调用方"掩盖 | 修改公共头时，逐个核对新增符号用到的类型/函数所在头是否在该头显式 include（不数它被谁传递提供） |
| 跨平台函数属性宏缺 inline | `always_inline` 类宏在非 MSVC 分支只加 attribute 不加 inline → 头文件函数产生强符号 → 非 Win 链接 duplicate symbol（MSVC 语义不同故本地发现不了） | 新增/修改函数属性宏时，检查非 MSVC 分支是否同时含 `__inline__`/`inline`（`rg 'define.*always_inline' -A2`） |
| 测试侧平台条件与产品分源错配 | 产品按平台分源（`*_win/_ohos/_mac/_linux.cpp` 行为各异），测试 CMakeLists 用 `!WIN 统一 default` 之类写法 → 测试编进的不是产品实现，**测试通过但验证的不是产品行为**（比缺符号更隐蔽） | 涉及分源文件的平台条件时，对照产品与测试两份 CMakeLists 的平台 token 逐行核对（取反写法 `!WIN` 是高危信号） |
| UTF-8 无 BOM 中文文件在 Win cp936 | MSVC 按 GBK 解码无 BOM 文件：中文注释尾字节与行尾 CR 拼成双字节字符、换行被吞，注释吞并下行代码 → C4819+C2220 连锁中断；BOM 可在编辑中意外丢失 | 新增/改动含非 ASCII 的源文件时验 BOM：`head -c 3 <file> \| od -An -tx1` 应为 `ef bb bf` |
| Qt/系统 API 平台可用性 | 部分 Qt 类在移动平台**编译期就不可用**（Qt 构建时按平台裁 feature，iOS 无 process：`QProcess` 及相关头在 iOS Qt 中不存在，直接编不过；Android/OHOS 的 Qt 裁剪面与桌面不同）——判断依据不是"桌面用过"，而是 Qt 官方平台支持矩阵 + 本项目封装层。本项目已有统一封装：进程类用 `krt/kunsafe_process.h`（`KUnSafeProcess`，内部已做 `#ifndef Q_OS_IOS` 隔离），禁止直接 include `<QProcess>` | 出现 `#include <QProcess>` / 直接用 QProcess 时改用项目封装（红线 R1.3 同源）；一般化检查：新增 Qt/系统 API 调用时核对【该项目标平台是否编】+【该 API 在 iOS/OHOS 的 Qt 裁剪面】，不可用则必须包平台宏或走封装层——`QT_CONFIG(xxx)` 宏可判断 feature 是否编入 |
| 依赖 STL 实现定义行为 | 代码/断言依赖标准库未规定的实现细节，MSVC 恰好符合预期而其他 STL 不同——编译全绿但**行为在特定平台反**（实测：`unordered_map` 迭代序断言期望插入序，MSVC STL 恰好给出插入序、libc++ 给出相反序 → mac 固定失败；修复=断言从"顺序相等"改"集合相等"）。同族：哈希遍历序、`std::sort` 不稳定序的相等元素相对位置、浮点格式化精度尾差 | 检查是否对无序容器/排序结果做了**顺序敏感**的断言或业务逻辑（`==` 逐元素比较 Vec/List、依赖遍历第一个元素）；正确写法是排序后再比或按 key 集合比 |
| 自定义类型名与 C++17 标准库撞名 | 老代码在全局/裸命名空间自定义的名字与 C++17 新引入的标准库名冲突（典型：`byte` vs `std::byte`——C 风格老代码常自定义 byte，C++17 后未限定的 `byte` 在含 `<cstddef>` 的 TU 中产生歧义/冲突）；本地旧编译器/旧 include 链不炸，新平台或新头引入后炸（实测 webbase binvardef.h：iOS 报错，修复=命名空间内 `using ::byte` 明确来源+引用处加全局限定） | 新增/触碰全局命名空间的自定义类型名时对照 C++17 新增标准名（`byte/optional/variant/string_view` 等）；冲突时收进命名空间或加限定符，勿删改名（影响面大） |
| 模板要求多个实参同类型（类型推导失败族） | 标准库/Qt 中大量模板**多个形参同为 T**，任一实参类型与其他不同即推导失败或产生歧义：二元 `std::max/min`、`std::swap`、`std::minmax`、`qMin/qMax`；三元 `std::clamp`、`qBound`（val/lo/hi 三实参须全同型）；以及自研多参模板。通式是"某实参是裸变量/字面量、另一实参来自跨平台头（`LONG`/`INT32`/`DWORD`/`size_t`）或宽度不同类型（`int`×`int64_t`）。Win 头里各类型常恰好同源能编过，另一平台 typedef 不同才炸，本地不可见（实测 kpaint：TRIVERTEX 坐标 Win=LONG/非Win=INT32，包围盒写死 LONG 后 qMin/qMax 非 Win 编不过） | 出现**同 T 多参模板**（二元/三元均算——clamp/minmax/qBound 是三实参全同型）时核对全部实参类型是否严格一致，不能只比前两个；跨平台 typedef 类型参与模板实参时先 `static_cast` 显式统一或改 `auto` 接收再运算 |
| 直接按 Windows SDK 成员名访问 `VARIANT`/`tagVARIANT`（`x.vt` 等） | 非 Windows（Mac 实测）`VARIANT` 走 `kern/oaidl.h:218` 的**嵌套命名联合**分支（`__VARIANT_NAME_1..4` = `n1/n2/n3/brecVal`），`vt` 实际位于 `n1.n2.vt`；同一套 `kern/oleauto.h:61-73` 的官方宏 `V_VT(X)` 正是按该条件二选一展开为 `((X)->n1.n2.vt)` / `((X)->vt)`。MSVC 走 nameless 分支，`x.vt` 直接命中成员 → 本地全绿；Mac clang 报 `error: no member named 'vt' in 'tagVARIANT'`（实测 `plugin_bundle/shell2/plugins/kwpsblankgenerate/src/kwpsblankgendrafttool.cpp` 构造 `Range::InsertXML(BSTR, VARIANT*)` 的 Transform 入参，ones 2466426，Mac 构建 step-4 编译失败） | 对 `VARIANT` 做**成员直访**（`\.vt\s*=`、`\.lVal`、`\.bstrVal`、`\.pvarVal`）或手写 `memset`+赋值初始化时：改用项目封装 `KComVariant`（`kfc/variant.h`：`KComVariant() : tagVARIANT{}` 默认构造即 VT_EMPTY，`&var` 可直接传 `VARIANT*`，取值赋值走 `AssignBOOL/AssignLong`；同插件既有写法 `kwpsblankgeneventhandler.cpp`：`KComVariant varTransform;` + `InsertXML(bstrXml, &varTransform)`）；确需裸结构体时统一用官方宏 `V_VT/V_I4/V_BSTR(&var)`，不碰成员名。自检：`rg -n '\.(vt\|lVal\|bstrVal\|pvarVal)\s*=' Coding/` |

**各平台特有坑**：

| 平台 | 坑 |
|---|---|
| Windows | C4819 编码（非 ASCII 源文件必须 BOM/UTF-8 转义）；路径过长假 C1083；ARM64EC 函数地址不一致需 `KRT_HYBRID_PATCHABLE`（见 krt/config.h）；新增超大源文件（生成代码/模板重实例化，2 万+行）obj 段数超 COFF 上限报 C1128/D8040 → 该 target 需加 `/bigobj` |
| Linux-gcc/clang | C++17 特性编不过（gcc）；`linux_pre_include.h` 隐式包含假阴性；`-fsigned-char` char 符号差异；**模板查找两头踩**——依赖名成员模板缺 `this->template`/依赖基类成员未加 `this->` 在 MSVC 能编但 gcc/clang 报错；反之 Clang 19+ 落实 CWG 96 后 `xxx.template` 必须跟模板实参列表，MSVC/gcc 接受的裸写法 mac 报错 |
| OHOS | `__OHOS__`/`Q_OS_OHOS`/`OS_LINUX` 同真；WPS 自建 sysroot 缺桌面 glibc 头（`#ifdef Q_OS_LINUX` 内调桌面专属接口会炸） |
| Mac | `-fvisibility=hidden` 符号不导出链接失败；`alignas(>16)` 类析构实例化即报错（C++17 要求 aligned operator delete，macOS 10.13 的 libc++ 无此函数；与实际分配方式无关，含 KS_NEW placement new 路径；防伪共享改手动 padding：`char pad_[64-sizeof(x)]`+`static_assert(sizeof==64)`；toolchain 已全局 `-faligned-allocation`） |
| iOS | `Q_OS_MAC` 同真；AppKit 不可用（iOS 框架 ⊂ Mac） |
| Android | `__ANDROID__`+`Q_OS_LINUX` 同真；NDK 头子集；ARM 裸 clang 默认 unsigned char |
| clang 系通用 | 五平台均 `-Werror`，MSVC 无对应警告故本地不可见：头文件 guard 宏名不一致（`#ifndef A` 配 `#define B`）触发 `-Werror -Wheader-guard` |

## 6. 相关资源

本 skill 的 SKILL.md（审查规则与误报防范）与各平台 features 条款（已知编译错误案例按其规则回填机制沉淀在对应条款）；`wps-compile-troubleshooting/SKILL.md`（本机编译排错）。
