# 宏展开的逻辑陷阱

> 触发条件见 [wps-logic-correctness.md](../wps-logic-correctness.md)「宏展开的逻辑陷阱」。

**编译器难以检测** — 宏在预处理阶段展开，展开后的逻辑错误不会产生编译警告。

- **参数未加括号**：`#define SQUARE(x) x*x` → `SQUARE(1+2)` 展开为 `1+2*1+2 = 5`，应为 `((x)*(x))`
- **参数多次求值**：`#define MAX(a,b) ((a)>(b)?(a):(b))` → `MAX(i++, j)` 中 `i` 被递增两次
- **多行宏缺 `do { ... } while(0)`**：`if (cond) MULTI_STMT_MACRO();` 中只有宏的第一条语句受 if 控制
