# 函数调用参数顺序

> 触发条件见 [wps-logic-correctness.md](../wps-logic-correctness.md)「函数调用参数顺序」。

**编译器难以检测** — 类型相同的参数互换后编译器无法区分。

当函数有多个类型相同或相容的参数时，重点检查调用处是否传反了顺序：

- **同类型参数对调**：如 `copy(src, dst, len)` 误写为 `copy(dst, src, len)`；`memcpy(dest, src, n)` 的 dest/src 写反
- **语义对照**：将实参变量名/表达式的含义与形参名逐一对照，若实参名暗示的语义与对应形参名矛盾（如把名为 `width` 的变量传给了 `height` 形参），则高度可疑
- **易混淆的数值对**：源/目标（src/dst）、最小/最大（min/max）等。行/列、宽/高、x/y、起始/结束等语义混淆详见 [numeric-semantics.md](numeric-semantics.md)
- **布尔参数**：多个 bool 参数在调用处以字面量 `true`/`false` 传入，无法从调用处看出各参数含义，容易填反
