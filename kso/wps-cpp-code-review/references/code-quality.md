# D8 代码质量与规范 — 详解

## C++ 关键字使用审查

检查以下关键字是否被正确、充分地使用，对以下情况明确指出：

### const

- 不修改的成员函数缺 const 限定
- 不修改的引用/指针参数缺 const
- 局部变量赋值后不再修改但未声明 const
- const 成员函数内通过 `mutable` 或 `const_cast` 绕过 const 语义

### constexpr

- 编译期可求值的常量/函数未用 constexpr
- constexpr 函数体内含运行时操作导致无法编译期求值
- 头文件和CPP文件中用 `const` 定义的编译期常量应改用 constexpr

### static

- 文件内部函数/变量未用 static 或匿名命名空间限制作用域
- 类的工具函数不依赖 this 但未声明为 static 成员函数
- 头文件中误用 static 导致每个编译单元各自一份拷贝

### noexcept

- 移动构造/移动赋值缺 noexcept（影响见 [modern-cpp.md](modern-cpp.md) 移动语义章节）
- swap 函数缺 noexcept
- 析构函数显式 `noexcept(false)`
- 声明了 noexcept 但内部可能抛异常（后果见 [error-handling.md](error-handling.md) 异常安全章节）

### override

- 重写虚函数缺 override 导致签名不匹配时静默变为新函数而非编译报错（编译器可检测：`-Wsuggest-override`）

### final

- 不打算被继承的类或不打算被进一步重写的虚函数可用 final 明确意图
- 滥用 final 阻碍合理扩展

### inline

- 头文件中非模板非 constexpr 的函数定义缺 inline 导致链接重复定义
- 对大函数标记 inline 无实际内联效果反而增大代码体积

### explicit

- 单参数构造函数或转换运算符缺 explicit 导致隐式类型转换（编译器可检测：`-Wconversion` 部分覆盖）

### virtual

- 基类接口函数缺 virtual
- 派生类中冗余标注 virtual（应用 override 替代）

### mutable

- 滥用 mutable 破坏 const 语义
- 在 const 成员函数中修改状态但未声明 mutable

### 平台宏

- 在包含 Q_OBJECT 宏的 Qt 类中，禁止对 slots、signals、Q_INVOKABLE 等 Moc 处理接口使用 X_ 开头的 WPS 自定义宏，必须改用 Q_ 开头的 Qt 原生宏（如 Q_OS_LINUX），否则会导致 Moc 预处理失败进而导致链接错误。

## 可读性

### 函数长度

过长的函数难以理解、测试和维护。审查时关注：

- 超过 80 行的函数应考虑拆分（非硬性规则，视逻辑复杂度而定）
- 超过 200 行的函数几乎一定需要拆分
- 长函数中是否有可独立命名的逻辑块（提取为辅助函数可提升可读性）

### 嵌套深度

深层嵌套（>3-4 层）使代码难以追踪。常见成因和修复：

- **多层 if-else** → 提前 return（guard clause 模式）
- **嵌套循环** → 提取内层循环为独立函数
- **try-catch 嵌套** → 将内部 try-catch 提取为函数

```cpp
// 深嵌套
if (a) {
    if (b) {
        if (c) {
            do_work();
        }
    }
}

// guard clause
if (!a) return;
if (!b) return;
if (!c) return;
do_work();
```

### 认知复杂度

认知复杂度衡量的是代码理解难度，考虑：
- 控制流中断（if/else/for/while/switch/catch）
- 嵌套增加的权重
- 递归调用
- 逻辑运算符序列中的混合（`&&` 和 `||` 交替）

高认知复杂度的函数即使不长也难以理解——需要拆分或简化逻辑。

## 命名一致性

### 命名与行为对照

**编译器难以检测** — 命名语义超出静态分析能力。

不仅是函数名（详见 [wps-logic-correctness/function-naming.md](wps-logic-correctness/function-naming.md) 的函数命名章节），还包括：

- **变量名**：名为 `count` 的变量是否真的存储计数？名为 `index` 的变量是否用作下标？
- **布尔变量/函数**：`is_xxx`/`has_xxx`/`can_xxx` 前缀的布尔值，语义是否与实际逻辑一致
- **类名**：类名暗示的职责范围与实际成员/方法是否匹配（如 `Manager` 类是否真的管理资源生命期）
- **命名空间**：是否正确反映模块边界

### 缩写一致性

同一概念在同一模块中应使用一致的缩写或全称：
- 不应在同一文件中混用 `idx` 和 `index`、`cnt` 和 `count`、`buf` 和 `buffer`
- 领域术语应统一（不应交替使用 `record` 和 `row` 来指代同一概念）

### 作用域适配

- 局部变量可以用短名（如循环中的 `i`、`it`）
- 类成员和全局变量应该有描述性的名称
- 函数名长度应与其抽象层级匹配——底层工具函数可较短，高层业务函数应描述其意图

## 代码风格保持

- 不应修改已有文件的缩进风格（tab vs space、缩进宽度）
- 不应修改已有文件的换行风格（LF vs CRLF）
- 不应修改已有文件的编码格式（UTF-8 vs GBK 等）
- 如果变更中包含了与功能无关的格式变更，应单独标注为"风格"问题
