# D3 并发与多线程安全 — 详解

## 数据竞争

**编译器难以检测** — 数据竞争依赖运行时线程调度，静态分析只能覆盖简单场景。ThreadSanitizer 可动态检测但需运行时触发。

当两个线程同时访问同一内存位置，且至少一个是写操作，且没有同步机制时，构成数据竞争（data race），属于未定义行为。

### 共享可变状态识别

审查时对每个被多线程访问的变量问三个问题：
1. 谁在写？（哪些线程/回调会修改它）
2. 谁在读？（哪些线程/回调会读取它）
3. 有什么同步？（锁 / 原子 / happens-before 关系）

三个问题中任一个答不上来，即为可疑数据竞争。

### const 不等于线程安全

`const` 成员函数内如果通过 `mutable` 成员修改状态，仍然存在数据竞争风险。典型场景：`mutable` 缓存、`mutable` 计数器、`mutable std::mutex`（这个反而是正确用法——用于保护其他 mutable 成员）。

### 常见竞争模式

- 对 `std::map`/`std::vector` 等非线程安全容器的并发读写
- 对 bool 标志位的无锁读写（即使是单个 bool，无同步也是 UB）
- 回调/信号处理函数中访问共享状态
- `shared_ptr` 并发访问陷阱——详见 [modern-cpp.md](modern-cpp.md) 的 shared_ptr 线程安全边界

## 锁

### 锁序一致性与死锁

**编译器难以检测** — 锁的获取顺序依赖运行时执行路径。

当需要同时持有多把锁时，所有获取路径必须遵循相同顺序。违反锁序是死锁的首要原因。

检查方法：画出代码中所有锁的获取顺序关系，确认无环。

C++17 `std::scoped_lock` 可同时获取多把锁并自动避免死锁（内部使用 `std::lock` 的 deadlock avoidance 算法）。

### 锁粒度

- **过粗**：持锁跨越不需要保护的操作 → 性能瓶颈和资源争用。精确的锁作用域设计详见 [error-handling.md](error-handling.md) 的 RAII 作用域精确性
- **过细**：拆分过细导致多步操作之间状态不一致 → 逻辑错误

原则：锁保护的是**不变量**，获取和释放锁的边界应对应不变量的建立和检验点。

### RAII 锁

- `std::lock_guard`：最简单，不支持手动 unlock
- `std::unique_lock`：支持延迟加锁、手动 unlock/relock、与条件变量配合
- `std::scoped_lock`（C++17）：支持同时锁多个互斥量

常见错误：

- 创建了匿名临时 lock_guard（`std::lock_guard<std::mutex>(mtx);`），立即析构，未实际保护后续代码
- `unique_lock` 手动 `unlock()` 后忘记在需要时 relock
- 在持锁区间内调用可能获取同一把锁的函数 → 若非递归锁则死锁

## 原子操作

### memory_order 选择

| memory_order | 语义 | 典型用途 |
|-------------|------|---------|
| `relaxed` | 仅保证原子性，无顺序约束 | 计数器、统计信息 |
| `acquire` | 当前线程后续读写不会被重排到此操作之前 | 读端配合 release |
| `release` | 当前线程之前的读写不会被重排到此操作之后 | 写端配合 acquire |
| `acq_rel` | 同时具备 acquire 和 release | read-modify-write 操作 |
| `seq_cst` | 全局顺序一致（默认） | 无特殊性能需求时的安全选择 |

审查要点：
- 默认 `seq_cst` 是最安全的选择，降级到 `relaxed`/`acquire`/`release` 需要充分理由
- `relaxed` 仅适用于不依赖操作顺序的场景（如独立的计数器累加）
- acquire/release 必须配对使用——单独 release 不保证对端可见

### 原子操作的复合性

单个原子操作是线程安全的，但多个原子操作的组合不是：

```cpp
if (counter.load() > 0) {   // 读取
    counter.fetch_sub(1);     // 修改
}
// 另一线程可能在 load 和 fetch_sub 之间将 counter 减到 0
```

需要 compare_exchange 或锁来保证 check-then-act 的原子性。

## 条件变量

### spurious wakeup

条件变量的 `wait()` 可能在没有 `notify` 的情况下返回。必须在循环中检查条件：

```cpp
// 正确
std::unique_lock lock(mtx);
cv.wait(lock, [&]{ return ready; });

// 错误——spurious wakeup 后条件可能不满足
cv.wait(lock);
```

### notify 时机

- `notify_one`/`notify_all` 应在修改完共享状态**之后**调用
- 在持锁状态下 notify 是安全的，但可能导致被唤醒线程立即阻塞在锁上——性能敏感时可在 unlock 后 notify

## 线程安全初始化

### Meyers Singleton（C++11 起线程安全）

```cpp
Foo& instance() {
    static Foo foo;  // C++11 保证线程安全的初始化
    return foo;
}
```

C++11 之前的代码中此模式不是线程安全的——需确认项目的 C++ 标准版本。

### std::call_once

适用于非 singleton 场景的一次性初始化，配合 `std::once_flag` 使用。`once_flag` 必须是静态或全局生命期。

## TOCTOU（Time-of-Check to Time-of-Use）

检查条件与使用结果之间存在时间窗口，其他线程可能在窗口内改变状态：

```cpp
if (map.count(key)) {       // check
    auto& val = map[key];   // use — 另一线程可能已删除 key
}
```

修复方式：将检查和使用合并为单个原子操作，或在整个 check-use 区间持锁。

文件系统操作中同样存在 TOCTOU：先 `access()` 检查权限再 `open()`——在两次调用之间文件属性可能被修改。

锁外做完观察（如文件哈希）再进锁修改共享表时，必须在锁内复核「观察对象仍是当前代」（例如 `m_records.value(id) == record`）。详见专项 **TS-03**。

## 编译器注解 + 专项 skill（并行）

宏与锁包装：`Coding/core_bundle/office/include/thread_safety/`（`WPS_GUARDED_BY`、`annotated_*.h` 等）。  
门禁：**Clang** `-Wthread-safety`（`WPS_THREAD_SAFETY_ANALYSIS`）；不用 MSVC `/analyze`。

编译器拦不住的条款 → [wps-thread-safety-review](../wps-thread-safety-review/SKILL.md) / [ts-rules.md](../wps-thread-safety-review/references/ts-rules.md)：

| 编号 | 摘要 | 默认级别 |
|------|------|----------|
| TS-01 | 共享状态：锁 / 主线程封闭 / 合法单字段原子 | WARNING / CRITICAL |
| TS-02 | 禁止持锁 I/O、重计算、同步 wait | CRITICAL |
| TS-03 | 锁外观察后锁内须复核（TOCTOU） | CRITICAL |
| TS-04 | `master_sta` / `current_thread_apartment` 误用 | CRITICAL |
| TS-05 | 异步遥测寿命（优先 `GetComWeak`+`try_lock`） | WARNING |
| TS-06 | getter 返回可写内部指针 | WARNING |
| TS-07 | 注解与实现不一致 | SUGGESTION / WARNING |
| TS-08 | 跨线程移交后双端访问 | CRITICAL |

涉及 `office/drawing/media/cache/**`、锁、`ks_apartment`、异步 `post`、跨线程移交时：**必须**按 TS-01～TS-08 检查。
