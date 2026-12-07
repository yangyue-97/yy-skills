# D5 错误处理与异常安全 — 详解

## 异常安全三等级

**编译器难以检测** — 异常安全等级是语义层面的契约，超出编译器能力。

每个函数（尤其是公开 API）都隐含一个异常安全承诺。审查时需判断函数实际达到的等级是否与其应承诺的等级匹配。

| 等级 | 保证 | 要求 |
|------|------|------|
| **nothrow** | 绝不抛出异常 | 析构函数、swap、移动操作、释放资源的函数 |
| **strong** | 操作失败时状态完全回滚到操作前 | 修改共享状态的关键操作（如容器插入、事务性更新） |
| **basic** | 不泄漏资源、不破坏不变量，但状态可能已改变 | 所有函数的最低要求 |

### 审查要点

- 析构函数必须是 nothrow——析构抛异常在栈展开期间导致 `std::terminate`
- swap 函数应该是 nothrow——很多 strong guarantee 的实现依赖"copy-and-swap"idiom
- 移动构造/移动赋值应该是 nothrow（另见 [modern-cpp.md](modern-cpp.md) 移动语义章节）
- 声明了 `noexcept` 但内部可能抛异常 → 运行时直接 `std::terminate`，比不标 noexcept 更危险

### 违反 strong guarantee 的常见模式

```cpp
void update(Data& data, const Input& input) {
    data.field_a = compute_a(input);  // 修改了 data
    data.field_b = compute_b(input);  // 若此处抛异常，data 处于半修改状态
}
```

修复方式：先在临时对象上计算，全部成功后 swap 或一次性赋值。

## RAII 完备性审查

RAII（Resource Acquisition Is Initialization）是 C++ 资源管理的核心模式。审查时检查：

### 资源获取是否都有 RAII 包装

对每个资源获取操作（new / open / lock / connect / create），确认：
1. 有对应的 RAII 包装类管理生命期
2. 或者在同一作用域内有明确的释放路径且所有 return/throw 路径都能执行到

### 异常路径上的清理遗漏

```cpp
void process() {
    FILE* f = fopen("data.txt", "r");
    auto* buf = new char[1024];
    read(f, buf);    // 若 read 抛异常：f 和 buf 都泄漏
    delete[] buf;
    fclose(f);
}
```

修复：使用 `std::unique_ptr<FILE, decltype(&fclose)>` 和 `std::unique_ptr<char[]>`。

### 多资源获取的顺序问题

获取多个资源时，若中间某个获取失败或抛异常，已获取的资源必须释放：

```cpp
void init() {
    auto a = acquire_A();  // 成功
    auto b = acquire_B();  // 抛异常 → a 泄漏（若非 RAII）
    auto c = acquire_C();
}
```

每个资源都应在获取时立即交给 RAII 管理器。

### RAII 作用域精确性

**编译器难以检测** — RAII 对象的作用域不仅要覆盖资源使用期，还应尽量**精确匹配**资源的实际需要时段。作用域过宽不只是性能问题，也增加死锁和资源争用风险。

```cpp
void process() {
    std::lock_guard<std::mutex> lock(mtx);
    auto data = read_data();      // 需要锁保护
    heavy_computation(data);       // 不需要锁，但锁仍被持有
    write_to_disk(data);           // 不需要锁，但锁仍被持有
}
```

修复方式：用显式 `{}` 限定 RAII 对象的生命周期：

```cpp
void process() {
    Data data;
    {
        std::lock_guard<std::mutex> lock(mtx);
        data = read_data();
    }  // 锁在此处释放
    heavy_computation(data);
    write_to_disk(data);
}
```

或使用 `unique_lock` 手动 unlock：

```cpp
void process() {
    std::unique_lock<std::mutex> lock(mtx);
    auto data = read_data();
    lock.unlock();
    heavy_computation(data);
    write_to_disk(data);
}
```

常见需要关注的场景：
- lock_guard/unique_lock 持锁跨越不需要锁保护的耗时操作（I/O、计算、网络调用）
- 文件句柄在读取完毕后仍持有，阻塞其他进程访问
- 数据库连接在查询完成后仍占用，消耗连接池资源
- 临时分配的大块内存在使用完毕后仍未释放，峰值内存偏高

另见 [concurrency.md](concurrency.md) 的锁粒度讨论和 [performance.md](performance.md) 的锁竞争章节。

## 错误码传播

### 传播链完整性

函数调用链中，每一层的错误码都应该被检查和正确传播。常见遗漏：

- 调用返回 `HRESULT` 的函数但未用 `SUCCEEDED`/`FAILED` 检查
- 调用返回 `errno` 的函数但未检查返回值
- 中间层函数捕获了错误但只做了部分处理，未向上传播
- 将不同的错误码体系混用（如将 errno 直接当 HRESULT 返回）

### HRESULT 检查

- 禁止直接与 0 比较或用布尔判断——`S_FALSE` (= 1) 也是成功码，但 `if (hr)` 会误判为失败
- 必须使用 `SUCCEEDED(hr)` / `FAILED(hr)` 宏
- `S_OK` vs `S_FALSE`：都是成功，但语义不同——调用方需要区分处理

### 错误码被忽略

- 没有被检查的返回值：C++17 的 `[[nodiscard]]` 属性可以在编译期捕获（编译器可检测：`-Wunused-result`）
- `(void)result;` 显式忽略——需确认是有意为之且有充分理由
- 链式调用中间环节的错误被吞没

## 空 catch 与错误吞没

### catch(...) {}

捕获所有异常并丢弃——这几乎永远是错误的。异常被吞没后，调用方认为操作成功，可能基于错误的假设继续执行。

合法的极少数场景：析构函数中最后手段的异常抑制、线程入口函数的顶层兜底。

### catch 后未处理

```cpp
try {
    critical_operation();
} catch (const std::exception& e) {
    log(e.what());
    // 然后呢？继续执行？返回错误码？重新抛出？
    // 如果继续执行，后续代码是否能容忍 critical_operation 失败？
}
```

审查 catch 块时问：被捕获的异常是否被恰当处理了？后续执行路径是否安全？

## 析构函数中的异常

C++11 起，析构函数默认是 `noexcept(true)`。析构函数中抛异常：

- 若不在栈展开过程中 → 正常传播（但仍不推荐）
- 若在栈展开过程中（另一个异常正在传播）→ `std::terminate()`

析构函数中的资源释放失败应该：
1. 记录日志（如果日志系统本身不会抛异常）
2. 吞掉异常
3. 绝不向外传播

## 错误处理风格一致性

同一模块/组件应保持一致的错误处理风格：

- 全异常：用 try-catch，RAII 管理资源
- 全错误码：检查每个返回值，goto cleanup 或 early return
- 混合：明确哪些层使用异常、哪些层使用错误码、边界处如何转换

同一函数中混合异常和错误码（如部分调用检查返回值、部分调用依赖异常）容易导致遗漏。
