# wps-readlines代码红线详细示例

本文件为 SKILL.md 中「代码红线」模块提供好/坏代码对比。

## 详细规则

### R1 进程创建安全

**[红线] R1.1** 应用程序路径必须为绝对路径，禁止使用相对路径或当前路径创建进程。

**[红线] R1.2** 禁止直接调用系统 API 或命令创建进程，必须使用封装好的安全函数。

```cpp
// 错误：直接调用系统 API
CreateProcess(appPath, cmdLine, ...);
ShellExecute(NULL, L"open", appPath, ...);
WinExec(cmdLine, SW_SHOW);
system(cmd);

// 正确：使用 ksafe 安全封装函数
krt::ksafe::createProcess(absPath, cmdLine, ...);
```

**[红线] R1.3** 禁止直接使用 QProcess 创建进程，使用封装好的安全函数替换 Qt 原生接口。

```cpp
// 错误
QProcess process;
process.start("app.exe", args);

// 正确：使用安全封装
krt::ksafe::createProcess(absPath, args, ...);
```

**[红线] R1.4** 执行可执行文件前必须进行数字签名校验或 HASH 校验：
- office6 目录白名单中的 exe（ksolaunch、wps、et、wpp、pdf）：弱数字签名校验
  - 接口：`wh::CertificateVerify::VerifyZhuHaiKingsoftCertSigner`
  - 位置：`Coding\include\wpshost\certificate_verify.h`
- office6 及服务进程目录中白名单外的 exe：强数字签名校验
  - 接口：`wh::CertificateVerify::verifyEmbeddedSignature`
  - 位置：`Coding\include\wpshost\certificate_verify.h`
- 插件目录中的 exe：优先 hash 校验，次之强数字签名校验

**[红线] R1.5** 禁止直接使用 kunsafe 接口创建进程，必须确保文件安全后再使用，并报备安全中心。

**[红线] R1.6** 禁止通过创建进程的方式用 explorer 打开文件位置，使用安全接口 `krt::ksafe::exploreTo`。

### R2 导出符号控制

**[红线] R2.1** 禁止新增导出类（Shell Command 与 Qt Widget 体系除外）。
- 推荐通过接口、导出函数、纯虚抽象类的方式跨模块使用。

**[红线] R2.2** 公共模块禁止新增导出符号。确有必要时采用置换策略（增几个就删几个）。

### R3 启动流程约束

**[红线] R3.1** 禁止未经审核在启动、打开等非用户主动触发的功能中增加创建定时器。

**[红线] R3.2** 禁止未经审核在启动流程中增加创建线程。

**[红线] R3.3** 禁止未经审核在启动流程中增加文件、注册表的写操作。

**[红线] R3.4** 禁止未经审核在启动流程中增加模块链接依赖。

**[红线] R3.5** 禁止未经版本管理审核在启动流程中增加 auto 类型插件加载。

### R4 文件操作安全

**[红线] R4.1** 禁止使用以下函数打开文件或含 file 协议的链接：
`QDesktopServices`、`QProcess`、`ShellExecute`、`WinExec`、`WinHelp`、`system`、`CreateProcess`。
- 推荐：使用封装好的安全函数打开本地文件。

**[红线] R4.2** 禁止直接打开来源不可信的可执行文件或以下类型的脚本文件：
`.vbs` `.js` `.jse` `.ws` `.wsc` `.cmd` `.wsf` `.py` `.pyc` `.pyo` `.pyw` `.pyz` `.pyzw` `.wsh`
`.lnk` `.chm` `.htm` `.html` `.bat` `.inf` `.hta` `.msi` `.jar` `.reg` `.scr` `.sct` `.ps1` `.htc`
`.ps1xm` `.ps2` `.ps2xm` `.psc1` `.psc2` `.psd1` `.hlp` `.psdm1` `.cab` `.mht`
- 推荐：业务根据场景优先选择自己的白名单后缀。

**[红线] R4.3** 禁止在运行时将文件直接下载到 WPS 安装目录。
- 推荐：先检查文件存储路径是否合法，使用 `kdownload` 下载。
- 插件必须先下载到插件目录，校验通过后方可移动至安装目录。

### R5 安装目录要求

**[红线] R5.1** 禁止未经安装包 PackageOwner 审核在安装目录增加文件。

**[红线] R5.2** 安装目录中已有文件（文件夹）大小变更超过 1M 需经 PackageOwner 审核。

### R6 注册表与 URL

**[红线] R6.1** 禁止多次实时获取注册表的值。
- 推荐：采用监听注册表变更或本地 RPC 跨进程通信代替。

**[红线] R6.2** 禁止使用注册表明文存储 url、模块路径、程序敏感信息等。
- 推荐：本地加密、auth 配置或云端存储。

**[红线] R6.3** 禁止 URL 地址硬编码（包括域名、IP）。
- 推荐：通过 auth 配置文件获取。

**[红线] R6.4** 禁止新增使用 MSVC 的 DelayLoad Hook 机制。
- 推荐：通过设计模块使用动态加载的方式代替。

### R7 信息收集要求

**[红线] R7.1** 新增信息收集统一使用数仓，遵循数仓流程与要求。

**[红线] R7.2** 禁止未经审核使用数仓同步的方式发送数据。

**[红线] R7.3** 禁止未经审核在启动、打开过程中发送信息收集。

**[红线] R7.4** 信息收集的数据获取逻辑禁止磁盘、网络、打印机等耗时信息的获取。

### R8 代码复用

**[红线] R8.1** 禁止拷贝基础通用库代码（如 MD5、Crc、Base64 等基础算法库）。
- 推荐：通过公共 static 或 share 类型模块提供。

### R9 端内页面安全

**[红线] R9.1** 客户端本地 html 页必须经过主资源内容签名校验与子资源 SRI 校验。

**[红线] R9.2** 客户端在线页必须配置 WEB CSP 安全策略：
- 最小化权限，只允许从信任来源加载资源
- 使用白名单而非通配符
- 内联脚本和样式使用哈希值（`'sha256-<hash>'`）
- 外部资源启用 SRI 验证
- 在线网页协议全部使用 https

### R10 URL 打开要求

**[红线] R10.1** 禁止打开来源不可信的 URL，使用封装好的安全函数打开 URL。

### R11 静态变量、全局变量、常量

**[红线] R11.1** 禁止在头文件中使用 `const` 定义不能在编译期求值的全局常量。

```cpp
// 错误：头文件中
const int kMaxRetry = getDefaultRetry(); // 运行时求值

// 正确：编译期常量用 constexpr
constexpr int kMaxRetry = 3;

// 正确：运行时常量放在 .cpp 中
// in foo.cpp
const int kMaxRetry = getDefaultRetry();
```

**[红线] R11.2** 禁止在头文件中使用 `static` 定义全局变量。

```cpp
// 错误：头文件中
static int g_counter = 0; // 每个翻译单元各自一份拷贝

// 正确：头文件中用 extern 声明，.cpp 中定义
// in foo.h
extern int g_counter;
// in foo.cpp
int g_counter = 0;
```

**[红线] R11.3** 禁止在头文件中同时使用 `static` 和 `const` 定义全局常量。

```cpp
// 错误：头文件中
static const int kBufferSize = 1024; // 每个翻译单元一份拷贝

// 正确
constexpr int kBufferSize = 1024;
```

**[红线] R11.4** 禁止在头文件中使用匿名命名空间定义全局变量。

```cpp
// 错误：头文件中
namespace {
int g_internalState = 0;
}

// 正确：匿名命名空间只能用在 .cpp 文件中
```

**[红线] R11.5** 全局变量/常量初始化注意事项：
- 全局常量需动态初始化且耗时久时，通过函数调用延迟初始化，函数内用局部静态变量。
- 全局变量如果初始化耗时久，不要在定义时初始化，延迟到使用时再初始化。

```cpp
// 推荐：延迟初始化
const Config& getConfig() {
    static Config config = loadConfig();
    return config;
}
```

### R12 编译与链接规范

**[红线] R12.1** 禁止在 C/C++ 源文件或头文件中使用 `#pragma comment(lib, "xxx.lib")` 硬编码链接库。

**原因：**
- `#pragma comment(lib, ...)` 是 MSVC 专有扩展，GCC/Clang 不支持，在 Linux/Mac 平台上无法编译，违反跨平台原则。
- 它将链接依赖隐藏在源代码中，绕过了构建系统（CMake）的统一依赖管理，导致链接依赖难以审计和维护。
- 与构建系统已声明的链接项叠加时，可能引发重复链接或链接顺序问题。
- 头文件中使用会对所有包含该头文件的翻译单元强制添加链接依赖，影响范围不可控。

```cpp
// 错误：在源文件或头文件中硬编码链接库
#pragma comment(lib, "ws2_32.lib")
#pragma comment(lib, "wininet.lib")
#pragma comment(lib, "dbghelp.lib")
```

推荐做法一：在 CMakeLists.txt 中通过构建系统的平台条件分支声明链接依赖。

```cmake
# 正确：CMakeLists.txt 中按平台声明
if(WIN32)
    target_link_libraries(myTarget PRIVATE ws2_32 wininet dbghelp)
endif()
```

推荐做法二：在 C++ 代码中使用动态加载方式获取函数地址，彻底避免静态链接依赖。

```cpp
// 正确：运行时动态加载，无需静态链接
#include <windows.h>

// 声明函数指针类型
using PFN_InternetOpenW = HINTERNET(WINAPI*)(LPCWSTR, DWORD, LPCWSTR, LPCWSTR, DWORD);

HMODULE hWininet = ::LoadLibraryW(L"wininet.dll");
if (hWininet) {
    auto pfnInternetOpenW = reinterpret_cast<PFN_InternetOpenW>(
        ::GetProcAddress(hWininet, "InternetOpenW"));
    if (pfnInternetOpenW) {
        // 使用 pfnInternetOpenW(...)
    }
    ::FreeLibrary(hWininet);
}
```

**例外：** 无。即使仅针对 Windows 平台的代码，也必须通过上述方式声明依赖，而非在源码中使用 `#pragma comment(lib, ...)`。
