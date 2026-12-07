# wps-security-coding-standards 金山办公安全编程规范

本文件为 SKILL.md 中[金山办公安全编程规范]模块提供好/坏代码对比。

# 安全编程基本思想

1. **严格校验外部数据**：程序在处理外部数据时必须经过严格的合法性校验，不能做出任何外部数据符合预期的假设，外部数据必须经过严格判断后才能使用。
2. **减少攻击面**：代码实现应尽量简单，避免与外部环境做多余的数据交互，尽量避免将程序内部的数据处理过程暴露到外部环境。
3. **防御性编码策略**：通过以下措施弥补编码人员的疏忽：
   - 变量声明应该赋予初值
   - 谨慎使用全局变量
   - 避免使用功能复杂、易用错的函数
   - 禁用易用错的编译器/操作系统的机制
   - 小心处理资源访问过程
   - 不要改变操作系统的运行环境（创建临时文件、修改环境变量、创建进程等）
   - 严格的错误处理
   - 合理使用调试断言（ASSERT）

# 详细规则

### S1 变量

**[CRITICAL] S1.1** 指针变量、资源描述符变量、BOOL 变量声明必须赋予初值。

指针、表示资源描述符的变量（如 SOCKET、文件描述符 fd）、BOOL 变量在声明时必须赋予初值，避免变量未初始化引用。

```cpp
// 正确
SOCKET s = INVALID_SOCKET;
unsigned char *msg = NULL;
BOOL success = FALSE;
int fd = -1;

// 错误
char *message; // 未初始化，后续 free 可能出错
```

例外：全局变量在程序加载后自动赋值为 0，要设置初值为 0 的全局变量可以不强制赋予初值。

相关指南：CERT.EXP33-C, MISRA.C.2004.Rule 9.1

---

**[CRITICAL] S1.2** 指向资源句柄或描述符的变量，在资源释放后立即赋予新值。

资源释放后，对应的变量应该立即赋予新值（如 NULL、INVALID_SOCKET、-1），防止后续又被重新引用导致 double-free 或 use-after-free。

```cpp
closesocket(s);
s = INVALID_SOCKET;

free(msg);
msg = NULL;

close(fd);
fd = -1;
```

例外：如果释放语句刚好在变量作用域的最后一句，可以不进行赋值。

相关指南：CERT.MEM01-C

---

**[CRITICAL] S1.3** 类的成员变量必须在构造函数中赋予初值。

类中声明的变量，必须在构造函数中对变量进行赋值。支持 C++11 的推荐使用类内初始值。

```cpp
// 推荐：C++11 类内初始化
class CMsg {
public:
    CMsg() = default;
    ~CMsg() = default;
protected:
    int size = 0;
    unsigned char* msg = nullptr;
};
```

---

**[CRITICAL] S1.4** 严禁对指针变量进行 sizeof 操作。

对指针进行 sizeof 获取的是指针本身的大小，而非所指内存的大小。如需获取指针类型大小，使用 `sizeof(char *)` 的方式。

```cpp
char *buffer = (char *)malloc(size);
memset(buffer, 0, sizeof(buffer));  // 错误! sizeof 得到的是指针大小
memset(buffer, 0, size);            // 正确
```

相关指南：CERT.ARR01-C

---

**[WARNING] S1.5** 尽量使用 const 修饰不可变对象。

在变量声明前加 const 关键字，利用编译器进行类型检查，将代码权限降到更低。

相关指南：CERT.DCL00-C

---

**[WARNING] S1.6** 同一函数内局部变量占用的栈空间不要过大，静态数组大小建议不超过 0x1000。

函数内局部变量保存在栈中，栈大小有限。建议静态数组大小不超过 0x1000（4KB）。

相关指南：CERT.MEM05-C

---

### S2 断言 (ASSERT)

**[CRITICAL] S2.1** 断言必须使用宏定义，禁止直接调用系统 `assert()`。仅调试版有效，发布版编译为空。

断言只能在调试版使用，正式发布版本不允许出现 assert 函数。必须通过编译选项控制。

```cpp
#include <assert.h>
#ifdef DEBUG
#define ASSERT(f) assert(f)
#else
#define ASSERT(f) ((void)0)
#endif
```

---

**[CRITICAL] S2.2** 运行时可能导致的错误严禁使用断言（如文件打开失败、字符串查找失败）。

断言不能用于校验程序运行期间可能导致的错误。断言只用于检查程序逻辑错误。

```cpp
FILE *fp = fopen(path, "r");
ASSERT(fp != NULL);  // 错误! 文件可能打开失败，应用 if 判断
if (fp == NULL) { /* 错误处理 */ }  // 正确
```

---

**[CRITICAL] S2.3** 严禁在断言内改变运行环境（赋值、修改变量、资源操作）。

严禁在断言中使用任何赋值、修改变量、资源操作、内存申请等操作，确保调试版和正式版功能一致性。

```cpp
ASSERT(p1 = p2);         // 错误! p1 被修改
ASSERT(i++ > 1000);       // 错误! i 被修改
ASSERT(close(fd) == 0);   // 错误! fd 被关闭
```

---

**[CRITICAL] S2.4** 严禁对公共接口 API 函数的参数进行 ASSERT 操作，应使用 if 判断。

API 函数必须对参数进行代码检查（if 判断等），严禁在 API 实现过程中产生 CRASH。

```cpp
// 错误：API 函数
int GetServerIP(char *ip, size_t ipSize) {
    ASSERT(ip != NULL);  // 错误! API 不应使用 ASSERT
}

// 正确
int GetServerIP(char *ip, size_t ipSize) {
    if (ip == NULL) { return ERROR_INVALID_PARAM; }
}
```

---

**[WARNING] S2.5** 每条断言只校验一个条件，不要合并多个条件。

每条断言只校验一个条件，便于准确发现错误位置。

相关指南：CERT.MSC11-C

---

**[WARNING] S2.6** 内部函数（非 API）开始处对参数进行 ASSERT 校验。

ASSERT 用于检测代码设计上的错误，在函数开始处对参数进行必要 ASSERT 操作，可以在测试阶段有效检验编码预期。

---

### S3 函数

**[CRITICAL] S3.1** 数组作为函数参数时，必须同时将其长度作为函数的参数。

传递数组或内存进行写操作时，必须同时传递数组元素个数或内存块大小。

```cpp
// 错误
int ParseMsg(BYTE *msg) { ... }

// 正确
int ParseMsg(BYTE *msg, size_t msgLen) {
    ASSERT(msg != NULL);
    ASSERT(msgLen != 0);
    ...
}
```

例外：
1. `const char *` 类型参数可通过 '\0' 判断长度
2. `const struct *` 类型数组入参，长度可通过特定元素值判断结尾
3. 固定长度数组，因性能原因且拷贝偏移无外部数据影响，可不传长度
4. C++ 中引用固定数组名的参数（如 `char(&au)[BUFFER_LEN]`），编译器会检查
5. 字符串中一对一替换/删除字符的函数不需要传长度

相关指南：CERT.ARR38-C, CERT.API00-C, CWE-119/121/123/125/805

---

**[CRITICAL] S3.2** 不对内容进行修改的指针型参数，定义为 const。

如果参数是指针且内容不会被修改，必须定义为 const 类型。

```cpp
int Foo(const char *filePath) { ... }
```

相关指南：CERT.DCL13-C, MISRA.C.2004.Rule 16.7

---

**[WARNING] S3.3** 谨慎使用不可重入函数，多线程环境下需特别注意。

不可重入函数在多线程环境下执行结果不可预期。常见不可重入函数包括：rand, srand, getenv, getenv_s, strtok, strerror, asctime, ctime, localtime, gmtime, setlocale, atomic_init, tmpnam, mbrtoc16, c16rtomb, mbrtoc32, c32rtomb, gethostbyaddr, gethostbyname, inet_ntoa。

---

**[WARNING] S3.4** 字符串或指针作为函数参数时，引用前确保不为 NULL。

引用前必须确保参数不为 NULL。如果上层调用者已保证参数不为 NULL，在函数开始处可加 ASSERT 校验。

---

### S4 循环

**[CRITICAL] S4.1** 循环必须有退出条件（IDLE 线程、OS 不可恢复错误处理、嵌入式主循环除外）。

循环没有退出条件会导致程序无法安全退出。

例外：
1. 操作系统软件的 IDLE 线程
2. 操作系统在不可恢复错误中的无限循环
3. 嵌入式设备的操作系统或主流程

相关指南：MISRA.2004.Rule 13.5/14.6, JPL.2009.Rule 3

---

### S5 异常机制

**[WARNING] S5.1** 禁用 C++ 异常机制，所有错误通过错误值在函数间传递。

所有错误应通过错误值传递并做相应判断。异常机制会增加程序复杂性和被攻击面，降低代码复用性和执行性能。

例外：接管 C++ 语言本身抛出的异常（new 失败、STL）、第三方库异常时可使用。

相关指南：Google C++ Style Guide - Exceptions

---

### S6 类

**[CRITICAL] S6.1** 如果有构造函数，则必须有析构函数。

析构函数用于在类释放时做相应的清理工作，避免资源泄漏。

---

**[CRITICAL] S6.2** 构造函数内不能做任何有可能失败的操作（open、new、ConnectServer 等）。

构造函数没有返回值，不能做错误判断。禁止在构造函数内调用 open、new、ConnectServer 等可能失败的操作。

---

**[CRITICAL] S6.3** 不建议在构造函数中创建线程。

构造函数内仅作成员变量初始化，其他操作通过成员函数完成。

---

**[WARNING] S6.4** 禁止出现 `delete this` 操作。资源的申请和释放必须在同一逻辑层。

资源的申请和释放必须在同一逻辑层，谁申请谁释放。

---

**[CRITICAL] S6.5** 类的公共接口返回私有数据地址时必须加 const。

防止外部通过返回的指针修改私有数据。

```cpp
class CMsg {
public:
    const unsigned char *GetMsg();
protected:
    unsigned char *msg;
};
```

---

**[WARNING] S6.6** 尽量避免定义 public 成员变量，减少对外接口暴露。

减少对外接口的暴露，遵循最小权限原则。

---

### S7 安全退出

**[CRITICAL] S7.1** 禁用 `atexit` 函数（维测监控模块例外）。

资源不再使用后应立即主动清理，不应通过 atexit 事先注册的例程被动清理。

例外：作为服务维测监控功能，为定位程序异常退出原因的模块可以例外使用。

相关指南：CERT.ENV32-C

---

**[CRITICAL] S7.2** 严禁调用 `kill`、`TerminateProcess` 终止其他进程。

应主动发送停止命令通知对方进程安全退出。等待一定时间内对方进程仍未退出时，方可调用 kill/TerminateProcess。

---

**[CRITICAL] S7.3** 禁用 `pthread_exit`、`ExitThread`，线程函数执行完毕会自动退出。

线程函数执行完毕后会自动安全退出。主动终止自身线程导致代码复用性变差，容易导致资源泄漏。

---

**[WARNING] S7.4** 禁用 `exit`、`ExitProcess`（main 函数除外），通过错误值传递进行错误处理。

程序应通过错误值传递机制进行错误处理，直接退出进程导致代码复用性降低、资源得不到有效清理。

---

**[WARNING] S7.5** 禁用 `abort` 函数（致命错误处理函数例外）。

abort 会导致程序立即退出，资源得不到清理。

例外：只有发生致命错误、程序无法继续执行时，在错误处理函数中使用 abort（如 SIGSEGV 处理函数）。

---

### S8 字符串/数组操作

**[CRITICAL] S8.1** 确保有足够的存储空间（注意 `itoa`、`realpath` 等函数的隐含缓冲区要求）。

使用字符串处理函数时，必须确保目标存储空间足够。注意 itoa、realpath 等函数有隐含的缓冲区长度要求。

相关指南：CERT.STR31-C, CERT.STR50-CPP

---

**[CRITICAL] S8.2** 对字符串进行存储操作时，确保字符串有 '\0' 结束符。

字符串必须有 '\0' 结束符，否则 strlen 等操作会导致内存越界访问。

相关指南：CERT.STR31-C, CERT.STR50-CPP

---

**[CRITICAL] S8.3** 外部数据作为数组索引时必须确保在数组大小范围内。

必须对外部数据的大小进行严格校验，防止数组越界访问。

```cpp
int offset = ReadIntFromMsg();
if (offset >= 0 && offset < size) {
    BYTE c = buffer[offset];
}
```

相关指南：CWE-129

---

**[CRITICAL] S8.4** 外部输入作为内存操作函数的复制长度时，必须校验其合法性。

调用 memcpy、memmove、memcpy_s、memmove_s 等函数时，复制长度如果外部可控，必须校验其合法性。

---

**[CRITICAL] S8.5** 调用格式化函数时，禁止 format 参数由外部可控。

format 参数由外部可控会造成字符串格式化漏洞。涉及的函数包括：xxxprintf、xxxscanf、err()/verr() 等错误消息函数、syslog()/vsyslog() 日志函数。

```cpp
char *msg = GetMsg();
printf(msg);          // 错误! 格式化字符串漏洞
printf("%s\n", msg);  // 正确
```

相关指南：CERT.FIO47-C, CWE-134

---

**[CRITICAL] S8.6** 格式化函数中 format 的参数类型与个数必须与实际参数一致。

类型与个数不一致会导致读写数据错误、访问非法内存、写越界等问题。

例外：signed char/short 可用 %d 输出，unsigned char/short 可用 %u 输出。

---

**[CRITICAL] S8.7** 不能用空指针创建 `std::string`。

std::string 构造会执行 std::char_traits::length()，不支持传 null。

```cpp
// 错误
std::string tmp(std::getenv("Wps")); // getenv 可能返回 NULL

// 正确
const char *val = std::getenv("Wps");
std::string tmp(val ? val : "");
```

相关指南：CERT STR51-CPP

---

**[CRITICAL] S8.8** char 变量值当数组索引时，必须转成 `unsigned char`。

char 是带符号的，0-127 可正常当索引使用，超过则产生负数索引。

```cpp
// 错误
table[(unsigned int)*s]   // unsigned int 不够安全

// 正确
table[(unsigned char)*s]  // 正确转换
```

相关指南：CERT STR34-C

---

### S9 安全函数使用

**[CRITICAL] S9.1** 禁止封装安全函数（禁止用函数包装 `memcpy_s` 等，忽略 destMax 参数）。

以函数封装形式重新封装安全函数或危险函数时，容易忽略安全函数的 destMax 参数，或用 count 参数直接代替 destMax 参数，产生额外安全风险。

禁止的做法包括：
- 用类似危险函数接口封装安全函数，destMax 与 count 使用相同参数
- 用类似安全函数接口封装安全函数但忽略 destMax 入参
- 用类似安全函数名字但参数不同的函数
- 用类似安全函数接口封装危险函数，忽略 destMax 参数
- 用函数实现自定义危险函数

---

**[CRITICAL] S9.2** 禁止用宏重命名安全函数。

使用宏重命名安全函数不利于静态代码扫描工具定制规则，也不利于提示开发者函数的真实用途。

```cpp
// 以下全部错误
#define XXX_memcpy_s memcpy_s
#define SEC_MEM_CPY memcpy_s
#define my_snprintf_s snprintf
```

禁止的做法还包括：
- 宏重定义安全函数但忽略 destMax 参数
- 宏伪安全函数，名称为安全函数但实际不是

---

**[CRITICAL] S9.3** 必须检查安全函数返回值，返回失败时应立即返回错误。

如果安全函数返回值 != EOK，本函数一般应立即返回，不能继续执行。安全函数返回失败时，可根据场景执行：
1. 记录日志
2. 返回错误
3. 调用 abort 立即退出程序

```cpp
errno_t err = memcpy_s(destBuff, destMax, src, srcLen);
if (err != EOK) {
    Log("memcpy_s failed, err = %d\n", err);
    return FALSE;
}
```

例外：在安全函数返回值检查的错误处理代码中，如果又调用了安全函数（如 sprintf_s 记录日志），可以不进行返回值检查。

相关指南：CERT.EXP12-C

---

### S10 整数安全

**[CRITICAL] S10.1** 整数运算时做好合法性检查，防止溢出、反转、除 0。

整数存储长度固定，运算可能超过最大长度导致溢出或反转。涉及除法或求余时必须确保除数不为 0。

```cpp
size_t width = ReadSize();
size_t height = ReadSize();
if (width == 0 || height == 0 || width > MAX_WIDTH || height > MAX_HEIGHT) {
    // error
}
size_t total = width * height; // MAX_WIDTH * MAX_HEIGHT 不会溢出
```

相关指南：CERT.INT30-C, CERT.INT32-C, CERT.INT33-C, CWE-190

---

**[CRITICAL] S10.2** 整型表达式比较或赋值为更大类型之前，必须先用更大类型对其求值。

运算结果赋值给更大类型或与更大类型比较时，应先将操作数转为更大类型，避免中间结果溢出。

```cpp
unsigned int a = 0x10000000;
unsigned long long b = (unsigned long long)a * 0xab; // 正确：先提升再运算
```

---

**[CRITICAL] S10.3** 禁止对有符号整数进行位操作（~、>>、<<、&、^、|），应使用无符号整型。

位操作符应只用于无符号整型操作数。

例外：视频、音频、图像等数学运算操作可以例外。

相关指南：CERT.INT13-C, MISRA.C.2004.Rule 12.7

---

**[CRITICAL] S10.4** 整数与指针间互相转化时确保长度一致，使用 `uintptr_t`。

指针大小随平台不同而不同，应使用 uintptr_t 进行转换，禁止使用 int/unsigned int。

```cpp
char *ptr = ...;
uintptr_t number = (uintptr_t)ptr; // 正确
// unsigned int number = (unsigned int)ptr; // 错误! 64 位下丢失高位
```

相关指南：CERT.INT36-C

---

**[CRITICAL] S10.5** 循环次数如果受外部数据控制，必须校验其合法性。

防止外部数据构造导致死循环或缓冲区溢出。必须检查循环增量和实际可读长度。

---

**[WARNING] S10.6** 禁止对指针进行逻辑或位运算，使用显式比较。

对指针进行逻辑运算会导致指针性质改变，可能产生内存非法访问。

```cpp
// 错误
if (nameA) ...
if (!nameB) ...

// 正确
if (nameA != NULL) ...
if (nameB == NULL) ...
```

例外：为检查地址对齐而对地址指针进行的位运算可作为例外。

相关指南：MISRA.C.2004.Rule 12.6

---

**[WARNING] S10.7** 避免使用 `long` 类型（不同平台大小不一致），优先使用 `uint8_t`、`uint32_t`、`uint64_t` 等定长整型。

long 类型是不同平台大小最不一致的类型。有条件时使用定长整型：uint8_t、uint32_t、uint64_t 等。

---

### S11 内存管理

**[CRITICAL] S11.1** 内存申请前，对申请大小进行合法性校验，不能申请 0 长度内存。

内存申请大小可能来自外部数据，必须检查合法性，防止过多或非法申请内存。

```cpp
if (size <= 0) { /* error */ }
char *msg = (char *)malloc(size);
```

相关指南：CERT.MEM04-C, CWE-789

---

**[CRITICAL] S11.2** 内存分配后必须判断是否成功。

malloc/new 后必须检查返回值是否为 NULL。

```cpp
char *msg = (char *)malloc(size);
if (msg != NULL) {
    ...
}
```

相关指南：CERT.MEM11-C, CERT.ERR33-C, CERT.MEM52-CPP, CWE-252/391/476/690/703/754

---

**[CRITICAL] S11.3** 禁止引用未初始化的内存。malloc/new 分配的内存需在使用前初始化。

malloc/new 分配的内存未被初始化为 0，引用前必须确保已初始化。

```cpp
result = (int *)malloc(bufSize);
if (result == NULL) { return NULL; }
memset_s(result, bufSize, 0, bufSize);
```

相关指南：CERT.EXP33-C, CERT.EXP53-CPP

---

**[CRITICAL] S11.4** 内存释放之后立即赋予新值。

防止 double-free 和 use-after-free。释放后立即设置为 NULL 或分配新对象。

```cpp
free(message);
message = NULL;
```

例外：如果指针释放后能马上离开作用域，可无需赋值。

相关指南：CERT.MEM01-C, CERT.MEM50-CPP

---

**[CRITICAL] S11.5** 禁止使用 `realloc()` 函数（行为依参数不同而变化，易引发 bug）。

realloc() 根据参数不同有 3 种行为（调整大小/malloc/free），设计不良，极易引发 bug。

相关指南：CERT.MEM36-C

---

**[CRITICAL] S11.6** 禁止使用 `alloca()` 函数申请栈上内存（兼容性差、可能超出栈边界）。

POSIX 和 C99 均未定义 alloca() 行为，在栈帧里申请内存可能超过栈边界。推荐：使用 malloc 或 new 从堆中分配。

---

### S12 不安全函数

**[CRITICAL] S12.1** 禁止外部可控数据作为进程启动函数的参数（`system`、`popen`、`WinExec`、`ShellExecute`、`exec` 系列、`CreateProcess`）。

禁止外部可控数据作为 system、popen、WinExec、ShellExecute、execl/execlp/execle/execv/execvp、CreateProcess 等函数的参数，会导致命令注入漏洞。

防范措施：
- 如必须使用，采用白名单机制校验参数
- Linux/Unix 下使用 exec 系列函数，但 path/file 参数禁止使用命令解析器（如 /bin/sh）
- Windows 下使用 CreateProcess，注意 lpApplicationName 中空格问题和参数中的命令解析器（cmd, powershell）

相关指南：CERT.ENV33-C

---

**[CRITICAL] S12.2** 禁止外部可控数据作为 `dlopen`/`LoadLibrary` 等模块加载函数的参数。

防止加载攻击者预制的模块。如需使用，请使用白名单机制。

例外：对于使用了密钥、签名机制保护的动态模块，可以例外。

---

**[CRITICAL] S12.3** 禁止使用外部数据拼接 SQL 命令，使用参数化查询。

使用外部数据拼接 SQL 语句会导致 SQL 注入。

底层场景包括但不限于：mysql_query()、dbsqlexec()、SQLPrepare()、otl_stream()、ExecuteWithResSQL() 等的入参。

防范方法：
1. 参数化查询（优先考虑）
2. 对外部数据进行白名单校验
3. 对外部数据中的 SQL 特殊字符进行转义

```cpp
// 错误
sprintf_s(sql, SQL_CMD_MAX, "SELECT * FROM t WHERE name='%s'", name);
mysql_query(&conn, sql);

// 正确：参数化查询
MYSQL_STMT *stmt = mysql_stmt_init(conn);
char *query = "SELECT * FROM t WHERE name=?";
mysql_stmt_prepare(stmt, query, strlen(query));
// ... bind params ...
mysql_stmt_execute(stmt);
```

---

**[CRITICAL] S12.4** 禁止在信号处理例程中调用非异步安全函数。

信号处理例程应尽可能简化，只调用异步信号安全函数。

---

**[CRITICAL] S12.5** 禁用 `setjmp`/`longjmp`。

使程序特别复杂，不易理解，资源不能得到有效清理，无法在多线程环境下使用。

相关指南：CERT.ERR52-CPP

---

**[CRITICAL] S12.6** 禁止使用内存操作类危险函数，使用对应的安全函数替代（见禁用函数速查表）。

以下函数未考虑目标缓冲区大小，容易引入缓冲区溢出：

- 内存拷贝：memcpy(), wmemcpy(), memmove(), wmemmove()
- 内存初始化：memset()
- 字符串拷贝：strcpy(), wcscpy(), strncpy(), wcsncpy()
- 字符串拼接：strcat(), wcscat(), strncat(), wcsncat()
- 格式化输出：sprintf(), swprintf(), vsprintf(), vswprintf(), snprintf(), vsnprintf()
- 格式化输入：scanf(), wscanf(), vscanf(), vwscanf(), fscanf(), fwscanf(), vfscanf(), vfwscanf(), sscanf(), swscanf(), vsscanf(), vswscanf()
- stdin 流输入：gets()

例外（未涉及外部数据处理，内存操作完全在本函数内完成）：
1. 对固定长度的数组或结构体进行初始化：`memset(arr, 0, sizeof(arr))`
2. 函数参数中的内存初始化：`memset(buff, 0, len)`
3. 从堆中分配内存后赋初值：`memset(str, 0, len)`
4. 根据源内存大小进行同等大小的复制
5. 源内存全部是静态字符串常量（需确保目标空间足够）
6. 使用 Visual Studio 2005+ 的微软安全函数时，不必单独开发 memset_s
7. 一次拷贝可能超过 2G 连续字节，确保源和目的缓冲区长度相同且参数正确有效时

---

### S13 文件输入/输出

**[CRITICAL] S13.1** 创建文件时必须显式指定合适的文件访问权限。

不指定访问权限可能让未经授权的用户访问该文件。

```cpp
// 错误
int fd = open(fileName, O_CREAT | O_WRONLY);

// 正确
int fd = open(fileName, O_CREAT | O_WRONLY, S_IRUSR | S_IWUSR);
```

---

**[CRITICAL] S13.2** 外部路径必须规范化后再使用。

外部数据作为文件路径时，需先用 realpath（Linux）或 PathCanonicalize（Windows）进行规范化，防止路径遍历攻击（如 `../../etc/passwd`）。规范化后还需判断路径是否为合法路径。

例外：运行于控制台的命令行程序，通过控制台手工输入文件路径。

---

**[CRITICAL] S13.3** 不要在共享目录中创建临时文件（如 Linux 的 /tmp）。

临时文件应程序自身独享。不应在 Linux 的 /tmp 等共享目录下创建仅由程序自身使用的临时文件。

---

**[WARNING] S13.4** 文件操作时避免引起竞争条件（TOCTOU），不要先 access 再 fopen。

在判断文件属性和进行实际操作的时间差内可能受到攻击（TOCTOU）。

相关指南：CERT.FIO45-C

---

### S14 敏感信息处理

**[CRITICAL] S14.1** 禁用 `rand()` 产生安全用途的伪随机数，使用 `/dev/random` 或系统安全随机数接口。

请使用 /dev/random 或操作系统提供的安全随机数生成函数。

相关指南：CERT.MSC30-C, CERT.MSC50-CPP, CWE-327/330

---

**[CRITICAL] S14.2** 内存中的敏感信息（口令、密钥）使用完毕后立即清 0。

口令、密钥等敏感信息使用完毕后立即清 0。注意防止编译器优化使清理代码无效。

推荐做法：
1. 使用 `memset_s()` 安全函数
2. Windows 下使用 `SecureZeroMemory()`
3. 使用 `#pragma optimize("", off)` 指令

---

**[CRITICAL] S14.3** 严禁使用 `std::string` 存储敏感信息（string 内部可能在内存中产生多份拷贝且无法清零）。

string 类会在内存中散落多处副本且无法清 0。应使用 char 或 unsigned char 数组保存敏感信息。

---

**[CRITICAL] S14.4** 禁止在代码中明文存储私钥，使用加密混淆处理。

私钥字符串有规则可循，攻击者容易在二进制中查找。应对私钥作加密混淆处理。

```cpp
// 错误
const char *key = "08d8981afb";
#define AES_KEY "p1c42e90481346a2a0c98oia215o61ab"

// 正确
const char *key = OBFUSCATED("08d8981afb");
```

---

### S15 多线程

**[CRITICAL] S15.1** 避免使用不正确同步的共享资源并发执行，关键数据操作需要同步机制。

竞争条件违反独占性和原子性。必须使用锁或同步机制保护共享资源的访问。

相关指南：CWE-362

---

**[CRITICAL] S15.2** 多线程环境中的单例必须同步处理（使用 C++11 局部静态变量或双重检查锁定）。

单例模式在多线程环境下不安全，可能创建多个对象。

相关指南：CWE-543

---

**[CRITICAL] S15.3** 互斥锁被锁定时禁止销毁。确保互斥锁的生命周期覆盖所有使用它的线程。

被线程持有的互斥对象如果提前 destroy 或持有互斥对象的线程提前 terminate，程序行为未定义。

```cpp
// 错误：start_threads 可能在线程退出前销毁 m
void start_threads() {
    std::thread threads[maxThreads];
    std::mutex m;
    for (size_t i = 0; i < maxThreads; ++i)
        threads[i] = std::thread(do_work, i, &m);
    // m 在函数结束时销毁，但线程可能仍在使用
}

// 正确方案 1：延长互斥锁生命周期
std::mutex m; // 全局或更长生命周期
void start_threads() { ... }

// 正确方案 2：join 所有线程后再销毁
void run_threads() {
    std::thread threads[maxThreads];
    std::mutex m;
    for (size_t i = 0; i < maxThreads; ++i)
        threads[i] = std::thread(do_work, i, &m);
    for (size_t i = 0; i < maxThreads; ++i)
        threads[i].join();
}
```

相关指南：CERT CON50-CPP

---

**[CRITICAL] S15.4** 确保在异常情况下释放主动持有的锁，推荐使用 `std::lock_guard`。

lock() 和 unlock() 之间发生异常会导致互斥锁保持锁定，产生死锁。

```cpp
// 推荐：RAII 方式自动释放锁
void manipulate_shared_data(std::mutex &pm) {
    std::lock_guard<std::mutex> lk(pm);
    // 操作共享数据，异常时也能自动释放锁
}
```

解决方案还包括：在 catch 块中手动 unlock。

相关指南：CERT CON51-CPP

---

**[WARNING] S15.5** 全局变量的访问如果涉及多个线程，必须加锁或使用原子操作。

应尽可能减少全局变量使用，多线程访问必须加锁。性能敏感代码可考虑原子操作或无锁算法。

相关指南：CERT.CON43-C, CWE-366

---

### S16 可执行程序

**[CRITICAL] S16.1** 在执行程序前需要检验程序的合法性（来源、数字签名、可执行权限）。

运行程序存在安全风险，途径包括：
1. 通过超链接
2. 通过 OLE 激活
3. 自定义 URL 协议
4. 代码中主动执行

运行前需检验程序的来源、数字签名、可执行权限等安全信息。

---

# 禁用函数速查表

### 进程创建类（必须使用 ksafe 安全封装替代）

| 禁用函数 | 推荐替代 |
|----------|---------|
| `CreateProcess` | `krt::ksafe::createProcess` |
| `ShellExecute` / `ShellExecuteEx` | `krt::ksafe::shellExecute` |
| `WinExec` | `krt::ksafe::createProcess` |
| `system` | 禁用，使用 ksafe 封装 |
| `popen` | 禁用，使用 ksafe 封装 |
| `QProcess::start` | `krt::ksafe::createProcess` |
| `QDesktopServices::openUrl` | 安全函数封装 |
| `execl` / `execlp` / `execle` / `execv` / `execvp` | 确保 path 不使用命令解析器 |

### 文件位置类

| 禁用函数 | 推荐替代 |
|----------|---------|
| 通过 explorer 创建进程打开文件位置 | `krt::ksafe::exploreTo` |

### 内存操作类危险函数（使用安全函数替代）

| 危险函数 | 安全替代 |
|----------|---------|
| `memcpy` / `wmemcpy` | `memcpy_s` / `wmemcpy_s` |
| `memmove` / `wmemmove` | `memmove_s` / `wmemmove_s` |
| `memset` | `memset_s` |
| `strcpy` / `wcscpy` | `strcpy_s` / `wcscpy_s` |
| `strncpy` / `wcsncpy` | `strncpy_s` / `wcsncpy_s` |
| `strcat` / `wcscat` | `strcat_s` / `wcscat_s` |
| `strncat` / `wcsncat` | `strncat_s` / `wcsncat_s` |
| `sprintf` / `swprintf` | `sprintf_s` / `swprintf_s` |
| `vsprintf` / `vswprintf` | `vsprintf_s` / `vswprintf_s` |
| `snprintf` / `vsnprintf` | `snprintf_s` / `vsnprintf_s` |
| `scanf` / `wscanf` / `sscanf` 等 | `scanf_s` / `wscanf_s` / `sscanf_s` 等 |
| `gets` | `gets_s` 或 `fgets` |

### 内存分配类

| 禁用函数 | 推荐替代 |
|----------|---------|
| `realloc` | 使用 `malloc` + `memcpy_s` + `free` |
| `alloca` | 使用 `malloc` 或 `new` |

### 进程/线程退出类

| 禁用函数 | 推荐替代 |
|----------|---------|
| `atexit` | 资源使用完毕后立即清理 |
| `exit` / `ExitProcess` | 通过错误值传递（main 除外） |
| `abort` | 仅在致命错误处理函数中使用 |
| `pthread_exit` / `ExitThread` | 让线程函数自然返回 |
| `kill` / `TerminateProcess` | 发送停止命令，超时后才可强行终止 |

### 其他禁用函数

| 禁用函数 | 原因/替代 |
|----------|---------|
| `rand` / `srand` | 安全随机数使用 `/dev/random` 或系统安全接口 |
| `setjmp` / `longjmp` | 禁用，改用正常流程控制 |
| `dlopen` / `LoadLibrary`（外部可控参数） | 使用白名单机制 |
| `assert`（直接调用） | 使用自定义 `ASSERT` 宏 |

### 数字签名校验接口

| 场景 | 接口 | 位置 |
|------|------|------|
| office6 白名单 exe 弱校验 | `wh::CertificateVerify::VerifyZhuHaiKingsoftCertSigner` | `Coding\include\wpshost\certificate_verify.h` |
| 白名单外 exe 强校验 | `wh::CertificateVerify::verifyEmbeddedSignature` | `Coding\include\wpshost\certificate_verify.h` |
