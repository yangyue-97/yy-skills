# 接口契约变更的传播影响

> 触发条件见 [wps-logic-correctness.md](../wps-logic-correctness.md)「接口契约变更的传播影响」。

**编译器难以检测** — 当默认参数或隐式转换使调用方仍能编译通过时，行为变化完全静默。

**审查执行要求**：当审查触发条件满足时，**必须**执行以下步骤，不可省略：

1. **全局搜索调用方**：对每个签名变更的函数，搜索全部调用点（文本搜索、调用图工具、IDE 引用查找等均可），范围包括 diff 内和 diff 外的文件。不得仅检查 diff 内出现的调用点，也不得因函数可见性（public/private/protected）而省略此步骤——private 函数在同一类的不同成员函数中也可能被调用，而这些调用点不一定出现在 diff 中。
2. **逐一对齐参数**：对每个调用点，将实参逐一与新签名形参对齐，检查是否存在参数位移（删除参数后后续实参绑定到错误的形参）、类型隐式转换（如指针转 bool、整数类型截断）、默认值语义变化（旧默认值与新默认值含义是否一致）等问题。
3. **虚函数签名变更额外检查**：若变更为纯虚接口或虚函数签名，须搜索所有派生类的 override 实现，确认签名是否同步更新。缺少 override/final 关键字时，签名不匹配不会产生编译错误。

## 默认参数变更

修改函数默认参数的值时，所有依赖默认值的调用方行为静默变化：

```cpp
// 原函数
void applyFormat(int style, bool recursive = false);

// 修改后 — 默认值从 false 改为 true
void applyFormat(int style, bool recursive = true);

// 调用方（diff 外，未修改）— 行为静默从非递归变为递归
applyFormat(STYLE_BOLD);
```

## 删除参数导致参数位移

删除函数参数时，若后续参数有默认值，遗漏的调用方仍能编译通过但参数绑定错位：

```cpp
// 原函数
void setMargin(int left, int top, int right = 0, int bottom = 0);

// 修改后 — 删除了 top 参数
void setMargin(int left, int right = 0, int bottom = 0);

// 遗漏的调用方 — 仍能编译，但语义完全错误
setMargin(10, 20, 30);  // 原意: left=10, top=20, right=30
                         // 现在: left=10, right=20, bottom=30
```

类似场景：删除参数后剩余参数类型恰好兼容（如 int 隐式转 bool），编译无报错：

```cpp
// 原函数
void render(Widget* w, int flags, bool animate = false);

// 修改后 — 删除 flags
void render(Widget* w, bool animate = false);

// 遗漏的调用方
render(myWidget, RENDER_FLAG_FULL);  // RENDER_FLAG_FULL(=3) 隐式转为 bool(true)
```

## 新增参数带默认值

新增参数时老调用方无感知。若新参数的默认值不适用于所有现有调用场景，部分调用方需要显式传入新值但未更新。

## 返回值语义变更

- bool 返回值含义从"是否成功"变为"是否需要继续"，调用方 `if (!result)` 逻辑反转
- 返回值类型从 int 错误码变为指针，0/nullptr 的含义不同
- 原来保证非空的返回值现在可能为空

## enum/常量含义变更

- 新增 enum 值：switch-case 未覆盖新值、`if (val == A || val == B)` 遗漏新值
- 修改 enum 值的含义：使用旧值的代码逻辑不再正确
- 修改常量数值：依赖该常量做边界检查的代码行为变化

## 虚函数签名变更

基类虚函数签名修改后，派生类的 override 静默失效变为独立的新函数（无 override 关键字时编译器不报错）。结果：通过基类指针调用时执行的是基类版本而非派生类的预期重写。
