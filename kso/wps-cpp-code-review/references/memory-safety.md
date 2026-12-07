# D2 内存与资源安全 — 详解

## 手动内存管理配对

- `new` 与 `delete`、`new[]` 与 `delete[]`、`malloc` 与 `free` 必须严格配对
- `new[]` 分配但用 `delete`（非数组形式）释放：UB，通常只调用首元素析构
- 在构造函数中 `new` 多个成员时，若中间某个 `new` 抛异常，已分配的前序成员不会被自动释放——应使用智能指针成员或在构造函数中保证异常安全
- 自定义分配器（如 `AlgAlloc`/`AlgFree`）必须与对应的释放函数配对，禁止混用

## 智能指针误用

### shared_ptr 循环引用

- 两个对象互相持有 `shared_ptr` 指向对方 → 引用计数永远不归零 → 内存泄漏
- 检测方法：在对象关系图中寻找环路；父→子用 `shared_ptr`，子→父应用 `weak_ptr`
- `weak_ptr` 使用前必须 `lock()` 并检查返回值

### unique_ptr 所有权陷阱

- `release()` 返回裸指针并放弃所有权——调用方必须负责 delete，否则泄漏
- `get()` 返回裸指针但不转移所有权——禁止对 `get()` 返回值执行 delete
- 将 `unique_ptr` 传入接受裸指针的旧 API 时，确保 `unique_ptr` 的生命期覆盖裸指针的整个使用周期

### make_shared/make_unique vs 裸 new

```cpp
// 异常不安全：若 g() 抛异常，new Foo 可能泄漏
f(shared_ptr<Foo>(new Foo), g());

// 异常安全
f(make_shared<Foo>(), g());
```

`make_shared` 额外好处：单次分配（控制块 + 对象），减少内存碎片。代价：`weak_ptr` 存在时整块内存延迟释放。

## 悬空指针与引用

### 返回局部变量的引用/指针

函数返回指向栈上局部变量的引用或指针——函数返回后栈帧销毁，指针悬空。直接返回时编译器可检测（`-Wreturn-local-addr`），但通过间接路径（如先存入成员变量再返回）可能绕过警告。

### 容器操作后迭代器/指针/引用失效

**编译器难以检测** — 失效依赖运行时状态（容器是否扩容、rehash）。

| 容器 | 导致失效的操作 | 失效范围 |
|------|---------------|---------|
| `vector` | `push_back`/`insert`/`resize` 触发扩容 | 所有迭代器/指针/引用 |
| `vector` | `erase` | 被删除位置及之后的迭代器 |
| `deque` | 在首尾以外位置 insert/erase | 所有迭代器 |
| `map`/`set` | `erase` | 仅被删除元素的迭代器 |
| `unordered_map`/`unordered_set` | `insert` 触发 rehash | 所有迭代器 |

常见错误模式：在 range-for 中删除元素；`erase` 后继续使用旧迭代器而非 `erase` 的返回值。

### KLibrary/QLibrary 局部对象与缓存指针

通过局部 `KLibrary` 或 `QLibrary` 对象加载动态库，并将库中获取的指针（函数指针、对象指针等）缓存到成员变量或更长生命周期的变量中时，**不得**报告悬空指针风险。原因：`KLibrary`/`QLibrary` 析构时**不会卸载库**，库始终保持加载状态，缓存的指针不会因局部对象析构而悬空。只有显式调用 `unload()` 才会真正卸载库。若存在显式 `unload()` 调用，且调用后仍继续使用从该库获取的指针，才属于真实的悬空指针问题。

### string_view 指向临时对象

`string_view` 不持有数据，指向已销毁的临时对象即为悬垂。详见 [modern-cpp.md](modern-cpp.md) 的 std::string_view 章节。

## 缓冲区溢出

### 元素个数 vs 字节数混淆

`memcpy(dst, src, count)` 的第三参数是**字节数**。对非 char 类型数组，必须乘以 `sizeof(element_type)`。指针差值得到的是元素个数而非字节数——直接传入 memcpy 是典型错误。另见 [wps-logic-correctness/numeric-semantics.md](wps-logic-correctness/numeric-semantics.md) 的数值语义章节。

### memcpy/memmove 长度与容量校验

- **source size 不超过有效数据**：memcpy/memmove 的复制长度不得超过源区域实际有效数据长度
- **destination 容量充足**：复制长度不得超过目标缓冲区剩余容量
- **区间操作后指针更新一致性**：memmove/memcpy 后相关的 begin/end 指针更新量须与实际移动/拷贝的长度一致；移动了 N 个元素，对应指针偏移也必须是 N

### 数组越界常见模式

- 循环条件 `<=` 应为 `<`（off-by-one）
- 外部输入未校验直接作为数组下标
- 负数赋给 `size_t` 类型后变为极大值

## 字符串操作安全

字符串操作是缓冲区溢出和内存访问错误的高发区。

- **空指针构造 string**：用空指针构造 `std::string` 导致崩溃；`getenv`/`strstr`/`strchr` 等可能返回 NULL 的结果直接用于字符串操作。**例外**：`QLatin1String(const char*)` 和 `QString(const char*)` 的构造函数对空指针是安全的（Qt 规范保证），不应报告此类问题
- **缓冲区溢出**：字符串长度与缓冲区大小不一致导致截断或溢出；`snprintf`/`sprintf_s` 的 size 参数是否包含 '\0'
- **宽窄字符长度混淆**：宽字符字节数与字符数混淆（字节数 = 字符数 * `sizeof(wchar_t)`）；编码转换时长度计算错误；UTF-8 多字节字符被按单字节截断
- **缺少 '\0' 结尾**：`strncpy`/`wcsncpy` 在源长度 >= 目标长度时不会自动追加 '\0'；手动拼接或截取后未补 '\0'；固定长度缓冲区填满后末尾未预留 '\0' 位置——导致后续 `strlen`/`strcpy` 等函数越界读取
- **空指针与空字符串混淆**：未区分空指针与空字符串（`""`）——空指针传入字符串函数导致崩溃，空字符串传入则可能产生非预期的逻辑结果

## 栈上大对象

栈空间有限（默认 1-8 MB），在栈上分配大数组或大结构体可能导致栈溢出。递归函数中尤其危险——每层递归都会累积栈帧。大对象应使用堆分配。

## 迭代器失效

除上述容器操作导致的失效外，还需注意：

- 多线程环境下一个线程修改容器、另一个线程遍历 → 未定义行为（另见 [concurrency.md](concurrency.md)）
- 算法（如 `std::remove`）可能使尾部迭代器失效——`remove` 不改变容器大小，返回新的逻辑末尾，需配合 `erase` 使用（erase-remove idiom）

## 跨平台类型尺寸混用：INT32/int32_t 与 LONG/long 隐式转换

**根本原因**：WPS Office 同时支持 Windows（LLP64）和 Linux/macOS（LP64）。
`LONG`/`long` 在 Windows 上为 **32 位**，在 Linux/macOS 上为 **64 位**。
将 `INT32`/`int32_t` 与 `LONG`/`long` 混用时，Windows 上编译通过且运行正常，但 Linux/macOS 上因类型尺寸不匹配而导致内存踩踏（写越界或读越界）。

### 危险模式

**模式一 [CRITICAL]：指针强转后写入（内存踩踏高危）**

```cpp
// 错误：Linux 上 sizeof(LONG)==8，p[0] 写入 8 字节，但 arr 每个槽位仅 4 字节
INT32 arr[4];
LONG* p = (LONG*)arr;
p[0] = value;         // 覆盖了 arr[0] 和 arr[1] 共 8 字节
```

**模式二 [CRITICAL]：函数参数按 LONG* 写入 INT32 缓冲区**

```cpp
// 错误：Linux 上写入 10×8=80 字节，实际缓冲区只有 10×4=40 字节
void FillBuffer(LONG* buf, int count);
INT32 data[10];
FillBuffer((LONG*)data, 10);  // 栈/堆溢出
```

**模式三 [WARNING]：结构体跨平台布局不一致**

混用 `LONG`/`long` 与 `INT32`/`int32_t` 的结构体，在 Windows（LLP64）和 Linux/macOS（LP64）上字段偏移和总大小不同。涉及跨平台序列化、IPC、文件读写时字段错位。

```cpp
// 警告：Windows sizeof==8，Linux sizeof==12（LONG 占 8 字节）
struct Record {
    LONG  width;   // Windows: 4 字节; Linux: 8 字节
    INT32 height;  // 始终 4 字节
};
```

**模式四 [CRITICAL]：隐式赋值转换（值本身不截断，但后续以指针传递会触发模式一/二）**

```cpp
INT32 count = GetCount();
LONG* p = (LONG*)&count;  // 危险：后续对 p 的写操作将踩踏相邻内存
```

### 正确做法

- **优先使用固定宽度类型**：用 `INT32`/`int32_t`（32 位）或 `INT64`/`int64_t`（64 位）替代 `LONG`/`long`。
- **Win32 API 隔离**：仅在 `#ifdef _WIN32` 区块内与需要 `LONG` 的 Win32 API 交互，并用显式 `static_cast<LONG>()` 转换。
- **大小断言保障**：若结构体必须混用，用 `static_assert` 锁住预期尺寸，防止平台差异静默通过。

```cpp
// 正确：全程使用固定宽度类型
INT32 arr[4];
arr[0] = value;

// 正确：与 Win32 API 交互在隔离层做显式转换
#ifdef _WIN32
    LONG winVal = static_cast<LONG>(value);  // Windows 上 LONG==INT32，安全
    SomeWin32Api(&winVal);
#endif

// 正确：结构体尺寸断言
struct Record {
    INT32 width;
    INT32 height;
};
static_assert(sizeof(Record) == 8, "Record layout must be 8 bytes on all platforms");
```

## 非内存资源泄漏

文件句柄、socket、互斥锁、数据库连接、GPU 资源等也需要配对释放。关键检查点：

- 是否有 RAII 包装（`std::fstream`、`std::lock_guard`、自定义 guard）
- **异常路径**：在 RAII 包装之前如果代码可能抛异常，资源是否会泄漏
- **早期 return**：多个 return 路径是否都正确释放了资源
- **错误分支**：if-error-goto-cleanup 模式中 cleanup 是否覆盖所有已获取的资源

另见 [error-handling.md](error-handling.md) 的 RAII 完备性审查。
