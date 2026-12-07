# 数据流完整性

> 触发条件见 [wps-logic-correctness.md](../wps-logic-correctness.md)「数据流完整性」。

**编译器部分可检测** — `-Wunused-variable` 和 `-Wunused-but-set-variable` 可覆盖简单场景，但跨分支、跨函数的数据流断裂通常需要人工审查。

## 计算结果被覆盖

变量被赋值后，在使用前又被无条件重新赋值——前一次计算成为死代码：

```cpp
int result = expensiveCompute(input);
if (someCondition) {
    result = fallbackValue;  // 前面的计算被浪费
}
// 若 someCondition 恒为 true，则 expensiveCompute 永远不生效
```

## 中间结果丢失

函数返回值未被接收，或接收后未沿调用链传播：

- 赋值语句右侧调用了有返回值的函数但用 `(void)` 或直接丢弃
- 错误码在调用链中间某层被吞没，上层认为操作成功
- 从容器 `find` 得到迭代器但只判断了非 end，未保存用于后续操作

## 输入未消费

函数参数被声明但从未在函数体中读取——常见于重构后参数残留。编译器可能产生 warning 但容易被忽略。若参数名与函数逻辑相关（如 `callback` 参数未调用），可能是逻辑遗漏而非仅仅是多余参数。
