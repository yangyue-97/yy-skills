# 云剪切板流格式兼容（定长 struct 与重放流）

本文件为 SKILL.md 中 [云剪切板流格式兼容] 模块提供审查条款。

## 背景

`core_bundle/office/et/persist/filters/clipboard_medium_coop.h` / `.cpp` 实现的是 ET 的协作二进制中间层（`ET_CLIPBOARD_ET_COOP`，仅在 `WEB_OFFICE_ENABLE` 下注册），用于 weboffice 云剪切板的复制/粘贴。该格式导出的 `IStream` 不只在一次复制/粘贴之间传递，还会随**协作记录和命令**写入并长期保存，之后由其他客户端、其他版本、甚至不同功能开关状态的实例回放。代码中的注册与导入分支也明确标注了用途：`filters.cpp` 以“协作情况下服务器传过来的剪切板数据”注册该格式，`etpersist_clip.cpp` 的剪贴板格式分支标注为“协作模式下ET中间层”。

因此，这两份文件里以定长方式序列化的 struct 不是普通的内存布局，而是**跨版本、跨客户端、可持久化重放的线上协议**。

当前实现决定了兼容边界：

- 头文件在 `#pragma pack(1)` 区域内定义了一组 `x_*` struct / enum，文件内已有明确约定（如“为了向前兼容，必需要是4个字节”“为了向前兼容，必需要是32个字节”）。
- 记录流由 `KStream::BeginHdr` / `EndHdr` 写成 `rec_type(UINT16) + payloadLen(UINT32) + payload`；遇到不认识的记录类型，读取侧可用 `KStorer::SkipUndefinedRec` 按 `payloadLen` 整体跳过。
- 已知记录中以定长方式写入的字段/结构由 `AddData(&d, sizeof(d))` 写入，读取侧按**当前版本**的 `sizeof(d)` / `offsetof(...)` 读取，字段之间没有长度或版本号。
- 公式 token 流由 `AddFmla` 写入 **token 个数**（非 0 时还有一个偏移标志）后跟一串 token；每个 token 的固定部分长度由读取侧的 `sizeof(x_token_*)` 决定，变长部分（如字符串、handle 数据）另有 `uLen`，但 token 之间没有逐 token 的字节长度。
- 协作记录/命令会被长期保存并跨版本回放，所以兼容对象不只是“当前这次构建的新旧 exe”，还包括历史上已经写进记录和命令的流。

要拦截的缺陷模式：

```text
给流内定长 struct 增加/删除/重排成员（哪怕只加一个 bool）
  → struct 的 sizeof 变化，但流里没有记录这个变化
  → 新版本读旧流多读 N 字节 / 旧版本读新流少读 N 字节（增删方向不同，错位方向相反）
  → 后续 token、单元格、记录全部错位；流尾读不满时字段还可能保持未初始化
  → 回放旧协作记录/命令时解析越界或导入错误数据
```

**为什么“只加一个 bool”也不行**：`pack(1)` 下 struct 至少增加 1 字节。例如 `x_token_VINT` 由 1 字节类型字段 + 4 字节整数组成（5 字节），追加一个 `bool` 后变成 6 字节。写入侧 `sizeof(d)` 随之变大，读取侧也按新 `sizeof(d)` 读取：

- 新版本读旧流：旧流里没有这 1 字节，读取侧会把下一条 token/记录的开头当作这个 `bool`；若已经在流尾，`IStream::Read` 读不满，剩余字段可能保持未初始化。
- 旧版本读新流：旧读取侧只消费 5 字节，多出来的 1 字节被当作下一条 token/记录的开头，之后全部错位。

这类长度不匹配不会被 `ASSERT(uLen == 0)` 拦住——该断言只在 debug 生效，release 下会继续按错位后的游标解析。

**为什么“记录长度对得上”也不能兜底**：`payloadLen` 只覆盖整条记录的跳过，不约束记录内部某个 struct 读多少；公式 token 流更是在记录内部按 token 个数循环，读取侧遇到未知 token 时只消费 1 字节类型字段，不会跳过它的 body。因此记录级长度校验通过，不代表 token 流没有错位。

---

## 详细规则

需要扩展流内数据时，修改优先级为：**① 复用 struct 内未使用的预留位（CS-2）→ ② 使用流内自描述的新记录/长度（CS-3）→ ③ 无法兼容时更换格式标识（CS-6）**。直接扩大定长 struct 不属于任何一档，命中 CS-1。

识别起点：diff 触及 `clipboard_medium_coop.h` / `.cpp` 时，检索以下内容；命中任一即按下述条款逐条判定：

- `#pragma pack` 区域内 `x_*` struct / enum 的定义变化；
- `rec_type` 枚举及其底层类型；
- `AddData` / `ReadData` 中涉及 `sizeof(...)`、`offsetof(...)` 的调用；
- `AddToken` / `ReadToken` / `AddFmla` / `ReadFmla` / `AddStr` / `ReadStr`；
- `BeginHdr` / `EndHdr` / `ReadHdr` / `SkipUndefinedRec` / `uLen` 的消费方式；
- 序列化/反序列化路径上读取功能开关、配置、平台宏或灰度条件的位置；
- 文件头的 `ET_CLIPBOARD_ET` 约定与 `ET_CLIPBOARD_ET_COOP` 格式标识。

### CS-1 流内定长 struct 的大小与布局视为协议，禁止变更

**[CRITICAL]**

凡以 `sizeof` / `offsetof` 作为定长 payload 直接进出该流的 `x_*` struct（含其基类、位域、union 成员），其**大小**和**每个字段的偏移**就是协议的一部分。以下改动全部命中，无论看起来多小：

- 增加/删除成员；
- 修改成员类型或宽度；
- 调整成员顺序；
- 修改 `#pragma pack` / 对齐方式；
- 修改继承关系或基类布局；
- 修改 union 的成员集合；
- 扩宽/收窄已有位域，或跨位域存储单元重新分配位。

`rec_type` 可以**在末尾追加新值**（旧读取侧按记录长度整体跳过），但禁止插入、重排、复用旧值或修改底层类型；修改底层类型会连带改变记录头/字段宽度。普通枚举可以在末尾追加新值，但新增 `x_token_type` 还要同时满足 CS-4 的 token 跳过能力，不能仅凭“枚举只加在末尾”就认为兼容。

**判定**：diff 中任何导致 `sizeof(x_*)` 或 `offsetof(x_*, member)` 变化的改动 → 命中。包括“仅加一个 bool/char”“把两个位域合并”“删掉一个已废弃字段”这类看似无害的改动。

文件内已有先例：`x_ETCOLORTYPE` / `x_ETTHEMETYPE` 约定为 4 字节，`x_EtColor` 约定为 32 字节。同类约定对所有以定长方式进入该流的 struct 生效。间接改变 struct 大小的改动同样命中，例如修改 `MAX_FONTNAME_CCH` / `MAX_NUMBERFMT_CCH` 等被用作数组长度的宏。

带 `std::vector` / `ks_wstring` 等容器成员、走自定义 `From` / `To` 或逐字段 `AddData` / `ReadData` 的 struct 本身不是定长 payload；但只要其中某个字段按定长方式写入，该字段的宽度、顺序和偏移同样受本条约束，不能因为外层 struct 不是 memcpy 就随意改动。

**例外**：仅当所有可能读写该流的版本（含已发布版本、已写入协作记录/命令的版本）都不再需要互通，并且已按 CS-6 更换格式标识时，才可以做不兼容变更；否则不得放过。

### CS-2 新增语义优先复用预留位，保持总大小不变

**[CRITICAL]**

需要给已有记录增加一个布尔/小范围标记时，先检查 struct 中是否还有 `reserved` / `reserve` 等未使用位。满足以下条件时优先占用预留位：

- struct 总大小不变，所有已有字段的偏移不变；
- 旧写入侧写 0；新读取侧读到 0 时按旧语义处理，看到置位才启用新语义；
- 旧读取侧必须忽略该位（不得对 `reserved` 做“必须为 0”的校验或整体比较）。

```cpp
// 改前：预留位尚未使用
struct x_SomeFixedRecord : x_Base
{
    UINT16 wValue;
    UINT16 reserved : 4;
};

// 改后：占用 1 个预留位，总大小不变
struct x_SomeFixedRecord : x_Base
{
    UINT16 wValue;
    UINT16 bNewSemantic : 1;   // 旧版本写 0，读时忽略
    UINT16 reserved : 3;
};
```

**注意**：

- 不得通过扩宽已有位域来“挤”出新位，导致位域跨存储单元或 struct 大小变化；
- 不要重新解释已有字段的位；只能使用原本未被使用的位；
- 位域布局与编译器/ABI 相关，必须保持现有工具链约定，不得跨平台假设；
- 旧读取侧忽略该位是前提。若旧代码会校验/比较 `reserved`，占用预留位不成立，应改用 CS-3。

### CS-3 确需新增数据时必须使用流内自描述的长度，禁止原地扩 struct

**[CRITICAL]**

需要新增的是一段数据（而不是一个可放进预留位的标记）时，把长度写进流中，让不认识它的旧版本能够**整体跳过**。可选形态按优先级：

1. **新增记录类型（首选）**：在 `rec_type` 末尾追加新值，新增数据放进独立记录。记录头本身已有 `payloadLen`，旧读取侧在 `default` 分支用 `SkipUndefinedRec` 整体跳过；新读取侧读到就解析，读不到就按默认语义处理。

```cpp
// 旧记录保持不变，新数据放进追加的新记录
UINT32 uVersion = 1;
stream.BeginHdr(rec_NewExt);          // 记录头自带 payloadLen
stream.AddData(&uVersion, sizeof(uVersion));
stream.AddData(&payload[0], payload.size());
stream.EndHdr(rec_NewExt);
```

2. **记录内的扩展块**：若确实必须挂在已有记录内，扩展块必须自带 `uExtLen` / 版本号，并且读写两侧都要能按记录长度定位下一条记录、跳过未识别的尾部扩展。**当前实现的读取侧没有“跳过已知记录尾部剩余字节”的通用逻辑（只对未知 `rec_type` 跳过整条记录）**，因此不能直接把原地扩展当作兼容方案；除非同时改造所有读写路径并确认已发布版本也具备该能力，否则只能采用第 1 种。

**禁止**：

- 在定长 struct 尾部追加成员后继续用 `sizeof` 读写；
- 用 NUL 结尾、固定倍数或其他隐式约定代替显式长度；
- 把长度写成“当前版本的固定值”，使读取侧无法判断流里到底有没有扩展；
- 读侧拿到流内长度后不校验上界就直接分配/读取。

### CS-4 序列化与反序列化必须成对，记录类型只增不改，未知内容必须可跳过

**[CRITICAL]**

- 每个 `AddXXX` 与对应 `ReadXXX` 的字段顺序、宽度、条件分支必须一一对应；改一边必须同步改另一边。
- `rec_type` 只能追加在末尾；禁止插入、重排、复用旧值；底层类型 `UINT16` 不得修改。新增记录必须落在读取侧有 `default` 跳过分支的记录循环中；若某段读取逻辑是严格顺序（读不到预期记录就失败/回滚），新增记录不能插到该序列中间。
- 读取历史数据时，不得只凭当前 `sizeof` 定位；必须结合记录长度/扩展长度校验。读取不足时不得继续使用未初始化字段。
- 不要依赖 `ASSERT(uLen == 0)` 保证兼容：release 下断言不生效，长度不符会继续解析。
- 公式 token 流没有逐 token 字节长度，因此禁止新增带 body 的 token 类型，也禁止改变任何 `x_token_*` 的大小。旧读取侧遇到不认识的 token 只前进 1 字节类型字段，会把 token body 当成下一个 token 解析。

### CS-5 功能开关不得决定流布局，必须覆盖开关切换的四种组合

**[CRITICAL]**

任何功能开关（云开关、配置项、灰度、实验位、平台或编译宏）都可能在**复制与粘贴之间**、或**协作记录/命令的写入与回放之间**处于不同状态；导出与导入甚至可能发生在不同客户端、不同版本上。

- 开关可以决定“是否使用某种业务行为”“是否产生某类数据”，但**不得决定同一字段的字节布局**。
- 禁止以下形态：
  - 开关打开时写完整 struct、关闭时只写旧前缀，读取侧再按本地开关选择读多少；
  - 开关打开时写新增 token/字段，关闭时的旧读取侧按旧长度解析同一段流；
  - 用开关状态推断流里“有没有”某个字段，而不是从流内读取长度/版本。
- 若确实需要按开关区分格式，格式选择必须写在流里（新增记录类型、版本号或长度），读取侧以流内信息为准；本地开关只影响该数据是否被业务使用。

**必须验证的四种组合**：

| 导出侧 | 导入侧 | 典型场景 |
|--------|--------|----------|
| 开 | 开 | 同状态基线 |
| 开 | 关 | 开关打开时复制，关闭后粘贴；或协作记录/命令在打开时写入、关闭后回放 |
| 关 | 开 | 开关关闭时复制，打开后粘贴；或历史记录/命令在关闭时写入、打开后回放 |
| 关 | 关 | 同状态基线 |

只验证“开→开”“关→关”不构成通过；必须给出反方向（开→关、关→开）的实际验证结论。多客户端/多版本场景同理：不能假设复制端和粘贴端读到的是同一个本地开关值。

### CS-6 不兼容变更必须更换剪贴板格式标识并验证回退

**[CRITICAL]**

两个文件头部的约定是：改动本文件任何代码时，都要评估是否更改 `ET_CLIPBOARD_ET` 对应的值，使修改前后的版本改走 HTML 流程。对协作中间层，对应格式标识为 `ET_CLIPBOARD_ET_COOP`（定义于 `core_bundle/include/kso/io/filterinfo_table.h`）。

若最终交付的流格式无法保持二进制兼容（例如必须改变定长 struct 布局，或必须按开关/版本区分格式且旧读取侧无法整体跳过），必须：

- 更换对应的格式标识，使新旧版本互不识别，从而回退到其他剪贴板格式；
- 验证旧版本复制→新版本粘贴、新版本复制→旧版本粘贴；
- 验证协作记录/命令中已经写入的旧流：回放路径若以格式标识路由，旧流应走旧路径或安全回退；若回放路径不经过格式标识，则必须显式拒绝无法识别的版本，不能按新布局盲目解析；
- 验证回退路径（HTML/文本等）的结果正确，不出现粘贴空内容或超出预期的格式丢失。

仅修改注释、版本号或 `rec_type` 名字，不构成隔离。

### CS-7 影响面与验证声明必须可核验

**[WARNING]**

本次提交的 commit message / CR 描述必须能回答：

- 改了哪些 struct / 记录 / token，`sizeof` 或布局是否变化？
- 新版本读旧流、旧版本读新流分别是什么行为？
- 功能开关开→关、关→开四种组合是否验证？协作记录/命令回放是否验证？
- 是否更换了格式标识？没有更换时，兼容性由哪段代码保证？

“保证兼容”“不影响旧版本”“已验证”这类表述不构成证据；必须以代码实际行为或具体验证结果为准。若 diff 改了流格式但描述中完全没有兼容性说明，报 [WARNING]。

---

## 与现有条款的边界

同一根因不重复计数；报出时选择语义最贴合的一条：

| 交叉条款 | 该条款负责 | 本模块负责 |
|----------|-----------|-----------|
| [wps-logic-correctness/interface-contract-changes.md](wps-logic-correctness/interface-contract-changes.md) | 函数签名、enum / 常量含义在当前代码内的传播影响 | 二进制流跨版本布局与重放兼容 |
| [wps-logic-correctness/behavior-equivalence.md](wps-logic-correctness/behavior-equivalence.md) | 重构前后当前代码行为是否等价 | 即使当前行为等价，历史流是否仍可解析 |
| [et-transaction.md](et-transaction.md) | 事务记录/回放的业务正确性、生命周期与归属 | 写入记录/命令的二进制流格式本身 |
| [wps-config-compat.md](wps-config-compat.md) | 持久化配置键值的语义变更与存量兼容 | 持久化二进制剪贴板流的布局兼容 |
| [memory-safety.md](memory-safety.md) | 当前代码内的缓冲区、长度、指针安全问题 | 跨版本长度错位导致的越界/未初始化读取 |

---

## 正反例（示意）

以下代码仅展示形态，struct / 记录 / 开关名均为占位，不代表现行定义。审查时关注**改动位置和长度来源**，形态相同即按对应条款报出。

### 反例：给流内 token 增加一个 bool 成员

```cpp
// 改前
struct x_token_XXX : x_token_BASE
{
    INT32 nValue;
};

// 改后：sizeof 从 5 变成 6，流里没有任何长度/版本记录这个变化
struct x_token_XXX : x_token_BASE
{
    INT32 nValue;
    bool  bNewFlag;
};
```

命中：`CS-1`（定长 struct 大小变化）。新版本读旧流会多读 1 字节，旧版本读新流会少读 1 字节，后续 token 全部错位；回放旧协作记录/命令时可能读到记录边界之外。

### 反例：原地扩 struct 后按开关选择读写长度

```cpp
// 写入侧
if (FeatureSwitchEnabled())
    stream.AddData(&d, sizeof(d));                    // 新布局
else
    stream.AddData(&d, offsetof(x_SomeRecord, bNew)); // 旧前缀

// 读取侧
if (FeatureSwitchEnabled())
    stream.ReadData(&d, sizeof(d));
else
    stream.ReadData(&d, offsetof(x_SomeRecord, bNew));
```

命中：`CS-1` + `CS-5`。复制端开关打开、粘贴端开关关闭时，写入的是新布局、读取的是旧前缀，后面所有内容错位；协作记录/命令跨开关状态回放时同样命中。开关不能用来决定字节布局。

### 正例一：占用预留位

```cpp
// 总大小不变，已有字段偏移不变
struct x_SomeFixedRecord : x_Base
{
    UINT16 wValue;
    UINT16 bNewSemantic : 1;   // 旧数据为 0，旧读取侧忽略
    UINT16 reserved : 3;
};
```

满足：`CS-1` / `CS-2`。前提是旧读取侧确实忽略该位；若旧代码校验 `reserved == 0`，此方案不成立。

### 正例二：新增记录类型 + 长度

```cpp
// rec_type 只在末尾追加
enum rec_type : UINT16
{
    // ... 原有值保持不变 ...
    rec_NewExt,
};

// 写入：旧记录不动，新数据放进新记录
stream.BeginHdr(rec_NewExt);
stream.AddData(&uVersion, sizeof(uVersion));
stream.AddData(&payload[0], payload.size());
stream.EndHdr(rec_NewExt);
```

满足：`CS-3` / `CS-4`。旧读取侧不认识 `rec_NewExt`，按记录头 `payloadLen` 整体跳过；新读取侧读不到该记录时按默认语义处理。若该记录必须参与严格顺序的读取流程，需确认旧路径确实有 `default` 跳过分支。

---

## 审查检查清单

| 触发信号 | 检查项 |
|----------|--------|
| `clipboard_medium_coop.h` 中 `x_*` struct / enum 定义 | 是否改变 `sizeof` / 字段偏移（CS-1）？是否有可用预留位（CS-2）？是否应改为新记录（CS-3）？ |
| `#pragma pack` / 对齐 / 继承关系 | 是否改变布局（CS-1）？ |
| `rec_type` 及其底层类型 | 是否只在末尾追加（CS-4）？是否插入/重排/改宽度（CS-1/CS-4）？ |
| `AddData(..., sizeof(...))` / `ReadData(..., sizeof(...))` | 读写两侧是否同步（CS-1/CS-4）？是否按流内长度而非本地 `sizeof` 定位（CS-3）？ |
| `offsetof(...)` 参与写入/读取 | 字段偏移是否变化（CS-1）？截断写入是否有版本/长度标记（CS-3）？ |
| `AddToken` / `ReadToken` / `AddFmla` / `ReadFmla` | token struct 是否变化（CS-1）？是否新增带 body 的 token 类型（CS-4）？ |
| `BeginHdr` / `EndHdr` / `ReadHdr` / `SkipUndefinedRec` / `uLen` | 未知记录是否可跳过（CS-4）？是否只依赖 `ASSERT(uLen == 0)`（CS-4）？ |
| 序列化/反序列化路径上的功能开关 / 配置 / 灰度 / 平台宏 | 是否决定字节布局（CS-5）？是否验证开→关、关→开（CS-5）？ |
| 文件头 `ET_CLIPBOARD_ET` 约定、`ET_CLIPBOARD_ET_COOP` | 不兼容变更是否更换格式标识并验证回退（CS-6）？ |
| 协作记录 / 命令的回放路径 | 旧流能否被识别或安全拒绝（CS-5/CS-6）？ |
| commit message 的兼容性声明 | 是否可核验（CS-7）？ |

---

## 分级速查

```text
diff 是否改动 clipboard_medium_coop.cpp/.h 的流格式?
├── 定长 struct 增删成员 / 改类型 / 改顺序 / 改 pack
│   └── ❌ CS-1 [CRITICAL]
├── 只占用 reserved 位，且总大小/已有偏移不变，旧读取侧忽略该位
│   └── ✅ CS-2（否则 ❌ CS-1/CS-2）
├── 新增数据
│   ├── 有 reserved 位可复用 → ✅ CS-2
│   ├── 新增 rec_type + 记录头长度 → ✅ CS-3/CS-4
│   └── 原地扩 struct / 追加成员 → ❌ CS-3 [CRITICAL]
├── rec_type 插入 / 重排 / 复用旧值 / 改底层类型
│   └── ❌ CS-4 [CRITICAL]
├── 新增带 body 的 token 类型，或改变任意 x_token_* 大小
│   └── ❌ CS-4 [CRITICAL]
├── 功能开关决定字段长度 / 布局
│   ├── 只验证开→开、关→关 → ❌ CS-5 [CRITICAL]
│   └── 开关只影响业务语义，布局由流内信息决定 → ✅ CS-5
├── 不兼容变更未更换格式标识
│   └── ❌ CS-6 [CRITICAL]
└── 影响面 / 验证声明缺失或不可核验
    └── ⚠️ CS-7 [WARNING]
```
