# 循环逻辑

> 触发条件见 [wps-logic-correctness.md](../wps-logic-correctness.md)「循环逻辑」。

**编译器难以检测** — 循环的逻辑正确性依赖循环不变量，超出编译器分析范围。

## 循环变量在体内被意外修改

for 循环的循环变量在循环体内被额外递增/递减或重新赋值，导致跳过元素或无限循环：

```cpp
for (int i = 0; i < n; ++i) {
    if (shouldSkip(items[i])) {
        ++i;  // 危险：与 for 的 ++i 叠加，跳过了下一个元素
        continue;
    }
    process(items[i]);
}
```

## break/continue 的层级

嵌套循环中 break 只退出最内层循环。若意图是退出外层循环，需使用标志变量、goto、或提取为函数后 return：

```cpp
for (int i = 0; i < rows; ++i) {
    for (int j = 0; j < cols; ++j) {
        if (found(i, j)) {
            break;  // 只退出内层循环，外层继续
        }
    }
}
```

## 循环不变量外提错误

将表达式从循环内提到循环外以优化性能时，若表达式实际依赖循环变量或循环体的副作用，则外提后语义改变。

## 空集合边界

循环体假设集合至少有一个元素（如在循环前取 `front()`/`back()`），但集合可能为空。或循环后直接使用循环变量的最终值，但当循环零次执行时该值未被赋予有意义的内容。
