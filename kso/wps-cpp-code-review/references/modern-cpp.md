# D4 现代 C++ 特性（C++11/14/17）— 详解

按特性族组织，每族覆盖从 C++11 到 C++17 的演进和常见陷阱。

## 移动语义与值类别

### moved-from 对象状态

标准库保证 moved-from 对象处于"合法但未指定"的状态——可以析构和赋值，但不应读取其值或调用依赖特定状态的成员函数。

常见错误：`std::move` 后继续使用源对象的值（如读取 moved-from 的 `std::string` 的内容）。

### std::move 对 const 无效

`std::move(const_obj)` 产生 `const T&&`，无法匹配移动构造函数（接受 `T&&`），退化为拷贝——静默的性能陷阱，无编译错误。

### 移动构造缺 noexcept

`std::vector` 扩容时，如果元素的移动构造不是 `noexcept`，会退化为拷贝以保证强异常安全。移动构造和移动赋值应尽可能声明 `noexcept`。

### C++17 保证的 copy elision

C++17 起，特定场景（如返回纯右值 prvalue）保证 copy elision，即使拷贝/移动构造被删除也能编译通过。但命名变量的返回（NRVO）仍然是可选优化，不应依赖。

## 智能指针与所有权

### unique_ptr 转移

- `std::move(uptr)` 后源指针为空——后续使用源指针是逻辑错误
- 工厂函数应返回 `unique_ptr` 表示调用方获得所有权
- 函数参数用 `unique_ptr` 表示接管所有权，用裸指针/引用表示借用

### shared_ptr 线程安全边界

`shared_ptr` 的引用计数操作是线程安全的，但：
- 同一个 `shared_ptr` 实例被多个线程同时读写（如一个线程 `reset()`，另一个线程拷贝）是数据竞争
- 多个线程通过各自的 `shared_ptr` 拷贝访问同一对象——对象本身的并发访问不受保护

### enable_shared_from_this

- 必须通过 `shared_ptr` 管理的对象才能调用 `shared_from_this()`；栈对象或裸 new 对象调用会导致未定义行为
- 构造函数中不能调用 `shared_from_this()`——此时 `weak_ptr` 尚未初始化

另见 [memory-safety.md](memory-safety.md) 中智能指针误用和循环引用的详细讨论。

## Lambda 与闭包

### 引用捕获逃逸

**编译器难以检测** — Lambda 的逃逸路径在编译期难以完整追踪。

Lambda 通过引用捕获（`[&]` 或 `[&var]`）局部变量，如果 Lambda 的生命期超过被捕获变量——悬垂引用：

- 返回 Lambda 给调用方
- 将 Lambda 注册为异步回调（定时器、线程池任务、信号槽）
- 将 Lambda 存入容器供稍后调用

规则：**逃逸 Lambda 禁止引用捕获局部变量**，应改为值捕获或 C++14 init capture。

### this 隐式捕获

`[=]` 值捕获会隐式捕获 `this` 指针（而非成员变量的拷贝）。若 Lambda 生命期超过对象，`this` 悬垂。

C++17 的 `[*this]` 捕获对象的拷贝，避免悬垂。

### C++14 Init Capture

```cpp
auto lambda = [ptr = std::move(uptr)]() { use(ptr); };
```

init capture 允许移动捕获、重命名、表达式初始化——解决了 C++11 中 Lambda 无法移动捕获的限制。

## 类型推导

### auto 丢失顶层 const 和引用

```cpp
const int& ref = get_value();
auto x = ref;  // x 是 int，不是 const int&
```

`auto` 推导遵循模板参数推导规则——丢弃顶层 const 和引用。需要保留时显式写 `const auto&` 或 `auto&`。

### decltype(auto) vs auto

`decltype(auto)` 保留表达式的值类别（左值引用/右值引用/值），用于完美转发返回值。误用可能返回局部变量的引用：

```cpp
decltype(auto) f() {
    int x = 42;
    return (x);  // decltype((x)) 是 int&，返回悬垂引用！
}
```

注意带括号的变量名 `(x)` 在 `decltype` 中被视为左值表达式。

### C++17 Structured Bindings

```cpp
auto [a, b] = get_pair();  // a, b 绑定到 pair 的拷贝
auto& [a, b] = get_pair(); // 若 get_pair() 返回引用则绑定到原对象
auto&& [a, b] = get_pair(); // 绑定到临时对象，生命期延长
```

陷阱：`auto [a, b] = get_pair()` 中 a 和 b 是绑定到**隐藏变量**的成员的引用（而非独立变量）——`decltype(a)` 可能不是你预期的类型。

## std 工具类

### std::optional

- `value()` 在无值时抛 `std::bad_optional_access`——在禁用异常的项目中不可用
- `operator*` 和 `operator->` 在无值时是 UB——不抛异常，直接未定义行为
- `value_or(default)` 是安全的访问方式
- `optional<T&>` 在 C++17 中不存在

### std::variant

- `std::get<T>(v)` 在类型不匹配时抛 `std::bad_variant_access`
- `std::get_if<T>(&v)` 返回指针，类型不匹配时返回 nullptr——更安全
- `std::visit` 强制处理所有类型——推荐使用

### std::string_view

**编译器难以检测** — 生命期依赖运行时的数据流。

- 不持有数据，仅持有指针和长度——底层数据销毁后 string_view 悬垂
- 从临时 `std::string` 构造 string_view → 语句结束后悬垂
- string_view 不保证以 '\0' 结尾——传给期望 C 字符串的 API 需先转换
- 函数参数用 `string_view` 替代 `const string&` 可以避免不必要的 string 构造，但返回值用 `string_view` 需要谨慎考虑生命期

## 初始化

### 统一初始化（Brace Initialization）

Most vexing parse：
```cpp
Foo f();      // 声明函数，不是构造对象
Foo f{};      // 构造对象——花括号初始化避免歧义
```

但花括号初始化优先匹配 `std::initializer_list` 构造函数：
```cpp
std::vector<int> v{10};    // 包含一个元素 10
std::vector<int> v(10);    // 包含 10 个默认值
```

### Narrowing Conversion

花括号初始化禁止窄化转换（编译器直接报错）：
```cpp
int x = 3.14;    // OK，隐式截断
int x{3.14};     // 编译错误——narrowing conversion
```

这是花括号初始化的安全优势，但在使用宏或模板时可能导致意外编译失败。

### C++17 聚合初始化放宽

C++17 允许带基类的聚合初始化：
```cpp
struct Base { int x; };
struct Derived : Base { int y; };
Derived d{{1}, 2};  // C++17 起合法
```

注意：有用户声明的构造函数的类不是聚合——`= default` 的构造函数在 C++17 中也使类不再是聚合（C++20 修改了这一规则）。
