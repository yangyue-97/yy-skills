---
name: wps-word-js-coding-standards
description: >
  Enforces WPS Word (文字) JavaScript coding standards and performance rules
  for writing/rewriting JSAPI scripts or kwpsapiex advanced API code.
  Caches expensive collection properties outside loops; uses Item(1)+Next()
  instead of Paragraphs.Item(i) for sequential traversal (O(N²) trap).
  Splits Agent IIFE rules from product-library rules.
  Use when writing/editing WPS Word JSAPI, client_execute_wps_jsapi_v8 scripts,
  kwpsapiex/wps.js/wpsapiex.js, paragraph/Range traversal, or JSAPI performance.
---

# WPS 文字 JS 编码规范

编写或改写 **WPS 文字** JS 前必须遵循本 skill。不管 API 查阅（那是 `wps-jsapi` / `jsapisearch` / wiki 的职责）。

## 1. 场景判定（先做）

| 场景 | 特征 | 遵守 |
|------|------|------|
| **Agent 脚本** | 交给 `client_execute_wps_jsapi_v8`；IIFE + `JSON.stringify` | §2 性能 + §3 |
| **产品库** | 改 `kwpsapiex/wps.js`、`wpsapiex.js` 等封装源码 | §2 性能 + §4 |

未判定前禁止动笔。禁止把 §3 的「禁注释」套到产品库。

## 2. 共用性能规则（强制，除非标明建议）

跨对象模型属性读取可能很贵。循环内重复读同一集合属性是首要禁区。

| ID | 规则 | 强度 |
|----|------|------|
| P1 | 缓存集合 `Count`：禁止在 `for` 条件里反复读 `.Count` | 强制 |
| P2 | 缓存集合引用：循环前 `var paras = doc.Paragraphs` | 强制 |
| P3 | 缓存文档入口：禁止循环内反复 `Application.ActiveDocument` | 强制 |
| P4 | `Tables` / `Sections` / `Shapes` / `InlineShapes` / `Comments` 等 `.Count` 同 P1 | 强制 |
| P5 | 插入/删除等结构变更后：重取 Count，或倒序处理 | 强制 |
| P6 | 同一脚本避免多次全量段落扫描；能 Range/Find 定位则不用全表扫 | 强制 |
| P7 | 同一对象多属性：先存局部变量，避免重复 `Item`/`Range` 往返 | 强制 |
| P8 | 能用 Range/Find/高级 API 批量完成时，避免无意义逐段等价操作 | 建议 |
| P9 | 顺序遍历先取 `Item(1)`，循环内用 `Next()` 推进；禁止 `paras.Item(i)` | 强制 |

### 坏 → 好（P1 + P2 + P9）

坏：

```javascript
for (var i = 1; i <= doc.Paragraphs.Count; i++) {
  var t = doc.Paragraphs.Item(i).Range.Text;
}
```

好：

```javascript
var paras = doc.Paragraphs;
var n = paras.Count;
if (n > 0) {
  var p = paras.Item(1);
  for (var i = 1; i <= n; i++) {
    var t = p.Range.Text;
    if (i < n) p = p.Next();
  }
}
```

### P9：为什么不能循环 `Item(i)`

WPS Word 的 `Paragraphs.Item(i)` 不是常量成本随机访问，而是按索引从头推进；成本随 i 增大，循环中逐项 `Item(i)` 会退化为 O(N²)。实测万段文档（约 1.37 万段、1983 个标题）旧实现耗时约 83 秒，改为 `Item(1)` + `Next()` 后同类读取约 0.9 秒。

- 顺序遍历统一写法：先 `var p = paras.Item(1)`，循环体末尾 `if (i < n) p = p.Next()`。
- 只有确实要随机访问第 i 项时才用 `Item(i)`；能顺序走就不在循环里用 `Item(i)`。
- 最后一轮不要再调用 `Next()`。
- 其它提供 `Next()` 的集合按同样思路实现，并以实测为准。

## 3. Agent 脚本必守

- 格式：`JSON.stringify((function(){ ... return {...}; })())`
- 开头：`var doc = Application.ActiveDocument;`（聚焦文档配合工具参数 `filePath`）
- **禁止**：`//` 与 `/* */`、`try-catch`、`ActiveXObject` / `WScript` / `require`
- **避免**：`.Activate()`；非用户明确要求时避免 `.Select()` / `.GoTo()`
- 集合索引从 **1** 开始
- 结构变更：按索引/位置**降序**，或每次操作后重新定位
- 有高级 API 覆盖时优先高级 API
- 改文档时返回含 `verify` 字段

本节示例中的说明性注释仅出现在本 skill 文档中；真正发给执行器的脚本必须去掉所有注释。

## 4. 产品库必守（`wps.js` / `kwpsapiex`）

- **允许** JSDoc、注释、与现有封装一致的内部错误处理
- 保持返回信封：`{ok, message, data}`（与仓库现有函数一致）
- 集合索引从 **1** 开始；遍历必须遵守 §2，顺序遍历用 `Item(1)` + `Next()`（见 P9）
- **不要求**外层 `JSON.stringify` IIFE
- 新代码风格对齐同文件邻近函数（参数校验、命名、返回结构）

## 5. 写完自检（全部勾选再交付）

- [ ] 循环条件/体内无重复 `.Count`、无重复取同一集合
- [ ] 已缓存 `doc` 与集合引用
- [ ] 顺序遍历使用 `Item(1)` + `Next()`，循环内无 `paras.Item(i)`；随机访问才用 `Item(i)`（P9）
- [ ] 结构变更后 Count/索引策略正确（重取或倒序）
- [ ] 已按场景遵守 §3 或 §4（未把 Agent 禁注释套到产品库）
