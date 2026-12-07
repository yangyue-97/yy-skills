# 配置语义变更与存量兼容

本文件为 SKILL.md 中 [配置语义变更与存量兼容] 模块提供审查条款。

## 背景

WPS 的界面配置（面板尺寸、分割线位置、字号档位、全局缩放等）通过 `KHyperionSettings`（或等价 settings 封装）按 `beginGroup` / `endGroup` 持久化到用户机器（Windows 落到注册表）。这类值有三个特点：

- **跨版本存活**：由旧版本写入、新版本读取，中间无迁移脚本，用户升级后首次启动即命中。
- **存量不可枚举**：线上值分布不可知，不能假设其合法，也不能假设其符合新语义。
- **无类型无单位**：持久化层只存裸数值，语义（像素值 / 归一化逻辑值 / 毫秒 …）全由读写两侧的代码约定承担，类型系统无法校验。

要拦截的缺陷模式：

```text
配置键值语义变更 + 键名不版本化
  → 存量值被新语义误读
  → 双重换算 / 尺寸异常
```

**本规则来源**：线上曾发生此类缺陷——某面板宽度配置键的语义从「像素值」改为「归一化逻辑值」，但键名未变，读取侧对存量值再做一次 DPI 换算。150% 缩放下旧值 260 被算成 `260 × 150% = 390`，面板明显变宽；2K/4K 高分屏存量升级用户全平台受影响。该缺陷在测试环境未暴露（未覆盖「高分屏旧包 → 新包升级」组合），由用户反馈发现。**这是本模块默认标记为 [CRITICAL] 的依据。**

> **键名与数值仅为形态示意**：不得作为现行键名或取值清单套用；审查以本次 diff 的实际代码为准。

---

## 详细规则

识别起点：在 diff 中检索 `setValue` / `value(` / `remove(` / `beginGroup`、`KHyperionSettings` / `QSettings` / 注册表访问封装、`KLiteStyle::dpi` / `dpiScaled` / `scaleFactor`。命中任一即按下述条款逐条判定。

### CC-B1 配置值语义变更必须伴随键名版本化

**[CRITICAL]**

当同一个键的**值语义**发生变化（单位、基准、是否已归一化、是绝对量还是相对量），**必须**同时变更键名并携带版本标识，例如 `Width` → `Width_V1`。键名是存量数据的唯一标识：键名不变而语义改变，等价于把旧语义的值直接交给新语义解释，**必然**误读。

**判定**：

- diff 中某键的写入表达式新增/删除了缩放、取整、单位换算，而键名字符串字面量未变 → 命中本条款。
- 键名已变更但未带任何版本标识（如 `Width` → `LeftAreaWidth`），且无法从值域上区分新旧 → 命中 CC-B2。

**例外**：仅当读取侧能**在值域上**可靠区分新旧语义（如旧语义值域与新语义值域天然不重叠且有显式判断），且该判断在 diff 中有证据，方可放过；此时须在报告中写明区分依据。

### CC-B2 存量值必须可区分，不可区分即阻断

**[CRITICAL]**

对已发生语义变更的键，读取侧必须能判定「读到的这个值属于旧语义还是新语义」。判定手段只有下列三类，**满足其一即可**（三类互为替代，无需同时具备；三类之外的手段不作数）：

1. 键名版本化（CC-B1）——旧键根本不会被读到；
2. 显式版本记录（如并存的 `cfgVersion` / `SchemaVersion`）——在读取前先读版本号；
3. 值域哨兵（如无符号键以 `-1` / 空串标记「未设置」）——能从值本身可靠区分。

**不构成区分手段**（不得作为放过理由）：注释说明、commit message 声明、发布版本号推断、用户是否新安装的假设。

### CC-B3 新键写入时须清理旧键

**[WARNING]**

键名版本化后，旧键的存量值若继续留在用户机器上，会造成两个后果：① 后续回退安装或旧版逻辑读取到过期值；② 同一语义出现两个来源，未来维护者无法判断哪个有效。

要求：写入新键的位置**同时** `settings.remove(旧键)`；读取侧命中兜底分支（CC-B4）时也应顺带清理旧键。

```cpp
// 错误：只写新键，旧键残留
settings.setValue("Width_V1", normalizedWidth);

// 正确：写新键 + 清理旧键
settings.setValue("Width_V1", normalizedWidth);
settings.remove("Width");   // 旧键已作废，清理避免残留
```

**同语义纯改名不适用「清理」**：若键仅改名、值语义未变，旧键里仍是用户的有效值——须先 `value(旧键)` 迁移到新键再 `remove(旧键)`，直接删旧键等于把用户配置静默重置为默认值。本条「清理旧键」专指语义变更后旧值已不可信的情形。

### CC-B4 脏数据必须兜底回退默认值

**[CRITICAL] / [WARNING]**

存量值是不可信输入。读取侧必须在以下情形回退到合法默认值：值为负（该键语义下不合法）、值超出合法范围、值为旧语义残留、键不存在但存在旧键。

**分级**：

- 无兜底且导致**崩溃、功能不可用、启动失败** → **[CRITICAL]**
- 无兜底仅导致**显示异常、交互不直观** → **[WARNING]**
- 已兜底但写入回默认值后未落盘，导致每次启动重复走兜底路径 → 按 [SUGGESTION] 提出

```cpp
// 正确：读到非法值即回退默认，并写回新键、清理旧键（自愈）
int widthV1 = settings.value("Width_V1", -1).toInt();
if (widthV1 < 0)
{
	widthV1 = kPanelWidthMin;
	settings.setValue("Width_V1", widthV1);
	settings.remove("Width");
}
```

**注意**：兜底值必须是**当前语义**下的合法值（上例中是归一化逻辑宽度，不是像素宽度）；兜底时混用语义等于把缺陷从读取侧搬到写入侧。

### CC-B5 升级路径首次读取必须安全

**[CRITICAL]**

对每个语义变更的键，须验证这条具体路径：**旧版本写入过该键 → 用户升级 → 新版本首次读取**。

审查时明确回答：

- 首次读取命中的是哪个分支（版本化键不存在 → 默认值分支，还是读到了旧键 → 兜底分支）？
- 该分支的返回值在当前语义下是否合法？
- 是否会在首次读取时把默认值写回，使第二次启动起走正常路径？

无法给出上述三个答案，即视为未验证升级路径，按 [CRITICAL] 报出。

**不构成验证**：「代码逻辑上应该没问题」「与新安装路径一致」——必须落实到具体分支。

### CC-B6 已写坏的存量值必须处理

**[CRITICAL]**

若该键的**坏语义值已被线上版本写入过**用户机器，仅修代码不足以恢复——这些值已按错误语义存成了错误数值。

必须明确回答：这些存量值在新版本下如何被解读？是否需要兜底识别（如按值域判定为异常并回退默认）？若采用「一刀切回退默认」，须在报告中写明该策略，并确认回退后用户可自行恢复（如重新拖动分割线）。

**判定**：diff 修复了配置语义缺陷，但未处理已被写坏的存量值 → 命中。此类「修复上线后用户仍复现」是常见漏点。

---

### CC-C1 需要与 DPI 解耦的值必须归一化存储

**[CRITICAL]**

凡「用户手调的尺寸 / 位置」类配置，其物理像素值随系统 DPI 变化而变化（同一台机器改缩放、同一用户换机器、同一账号多设备）。这类值**必须**以归一化语义存储，与 DPI 解耦：

- **写入侧**：`normalized = qRound(pixelValue / KLiteStyle::dpi())`
- **读取侧**：`pixelValue = qRound(KLiteStyle::dpiScaled(normalized))`

```cpp
// 错误：直接存像素值，换 DPI 或改缩放后语义漂移
int pixelWidth = m_areaSplitter->sizes().first();
settings.setValue("Width", pixelWidth);

// 正确：存归一化值，与缩放解耦
int normalizedWidth = qRound(pixelWidth / KLiteStyle::dpi());
settings.setValue("Width_V1", normalizedWidth);
```

**判定**：diff 中 `setValue` 的右值是未经 `dpi()` 除算的像素/尺寸量，且该值来源是控件几何（`sizes()`、`width()`、`geometry()` 等）→ 命中。

### CC-C2 禁止双重换算

**[CRITICAL]**

一条取值链路上，缩放换算**只应发生一次**。以下均为双重换算：

- 对**像素值**再乘缩放系数：`dpiScaled(storedPixelValue)`；
- 对**已缩放值**再套一层 `scaled()` / `dpiScaled()`；
- 写入侧已归一化、读取侧又对「归一化值 × DPI」的结果再乘一次。

```cpp
// 错误：存量值是像素值，又乘一次缩放 = 双重换算
return qRound(KLiteStyle::dpiScaled(pixelWidth));

// 正确：只对归一化值做一次缩放
return qRound(KLiteStyle::dpiScaled(clampWidth(widthV1)));
```

**证据要求**：报出本条款时必须同时写明「该值在写入侧的语义是什么」（归一化 / 像素），以及证据位置（写入侧 `file:line`）。只凭读取侧一行的形状不得判定。

### CC-C3 上下限钳制必须成对出现

**[WARNING]**

尺寸、缩放、字号类的钳制，**上下限必须成对**。只写单侧（常见为只改上限、漏掉下限）会让异常存量值从缺口的另一侧漏过：负值 / 极小值不被拦截，直接进入布局计算。

```cpp
// 正确：成对钳制
auto clampWidth = [](int width)
{
	if (width < kPanelWidthMin)  return kPanelWidthMin;
	if (width > kPanelWidthMax)  return kPanelWidthMax;
	return width;
};
```

**注意**：钳制须在**归一化语义**下进行（比较两侧同为逻辑值，见 CC-C4），不得对像素值钳制后又当逻辑值用。

### CC-C4 比较与运算两侧语义必须一致

**[CRITICAL]**

`x > CONST`、`x * factor`、`qRound(x / y)` 这类运算中，两侧必须属于同一语义。混用即产生量级错误，且因两值都是普通整数，编译器与静态检查都无法发现。

典型误用：

```cpp
// 错误：pixelWidth 是像素值，maxWidth 是逻辑值
if (pixelWidth > maxWidth)
	return maxWidth;

// 正确：先把存量值归到逻辑语义，再比较
if (widthV1 > kPanelWidthMax)
	return kPanelWidthMax;
```

**审查动作**：对 diff 中每个比较/乘除表达式，标注两侧的语义来源（常量定义处 / 写入侧 / 换算函数返回值），来源不同语义即命中。仅在无法确定某一侧语义时，才允许降为 WARNING 并要求合入方举证，不得沉默放过。

> **默认值一致性**：写入侧默认值与读取侧 `value(key, default)` 的默认值必须同语义同量级；`-1` 之类的哨兵约定两侧须一致。

---

### CC-D1 影响面声明须覆盖升级兼容与存量数据

**[WARNING]**

对照本次提交的 commit message（字段规范见 `wps-commit-message` skill），`【影响面】` / `【影响平台】` / `【影响配置】` 三项必须覆盖以下四问：

| # | 必答项 | 缺失表现 |
|---|--------|----------|
| 1 | **升级兼容性**：旧版本 → 新版本是否有行为差异？ | 只写「验证原 bug」「功能正常」 |
| 2 | **存量数据 / 配置兼容**：老用户的注册表 / 配置文件值如何被解读？ | 完全未提及存量键值 |
| 3 | **平台差异**：各平台行为是否一致？ | 只写「不区分平台」但代码有平台分支 |
| 4 | **相关需求联动**：是否依赖或影响其它需求的改动？ | 未提及其它需求 |

**判定**：四项中任意一项在所有字段中均无对应描述，且本次 diff 触及持久化配置键 → 命中。命中后须在报告的问题详情中说明缺失哪一项。

**注意**：不审查 commit message 的格式是否规范（那属 `wps-commit-message` skill 职责）。影响面为空泛描述时，不得据此下调风险评级。

### CC-D2 跨平台共享路径上的配置语义变更须做平台隔离

**[CRITICAL]**

若某需求在部分平台被屏蔽（界面不展示、功能入口隐藏），而实现该需求的**底层代码路径是跨平台共享的**，则在该路径上改动配置键语义时，必须用平台宏隔离，否则被屏蔽的平台也会被改坏。

典型形态：界面字号调节需求在鸿蒙为屏蔽隔离，但相关尺寸配置键的读写代码位于共享路径，Windows / Linux 侧对键值语义的改动直接改变了鸿蒙端的解读方式，并随版本发布出去。

**判定**（三条同时成立）：

- diff 修改了某个配置键的写入值或读取解释方式；
- 该代码在共享路径上（无 `Q_OS_*` 等平台宏包裹），或原本有平台分支而 diff 删除/放宽了它；
- 而需求本身只在部分平台生效。

**审查动作**：界面层的平台屏蔽不构成代码路径隔离——被屏蔽端的用户即使看不到入口，该键仍可能被写入（析构保存、定时保存）或被读取并影响布局。报出时须给出「需求生效平台」与「代码实际生效平台」的差异证据（宏定义位置、路径归属、需求描述三者对照）。

---

### CC-E1 提交说明不构成兼容性证据

**[WARNING]**

「保证一致性」「兼容性无影响」「不影响原有逻辑」「已验证」这类表述**不构成**任何兼容性证据。审查时必须以代码实际行为为准：读写入侧表达式、读读取侧分支、读常量定义。

**判定**：提交说明含上述表述而代码中确实存在语义变更或缺失兜底 → 除按 B / C 组报出实际问题外，另报一条 [WARNING]，指明该声明与代码不符。

> **多分支提示**（流程提醒，不产出审查意见）：配置语义类改动常在 bugfix 与主干分别入库。本模块判定须对每个分支的 CR 独立执行；单次审查只看本次 diff 所在分支，不得以其它分支的情况作为报出依据。

---

## 与现有条款的边界

**同一根因不重复计数**；报出时选择语义最贴合的一条：

| 交叉条款 | 该条款负责 | 本模块负责 |
|----------|-----------|-----------|
| [wps-logic-correctness/numeric-semantics.md](wps-logic-correctness/numeric-semantics.md) | **当前代码快照内**的数值单位一致性 | **跨版本持久化值**的语义变更与存量兼容 |
| [wps-redlines.md](wps-redlines.md) R6 | 注册表读取频率、明文存储敏感信息 | 键值语义与存量兼容 |
| [wps-logic-correctness/interface-contract-changes.md](wps-logic-correctness/interface-contract-changes.md) | 函数签名、enum / 常量含义变更 | 持久化键名与键值语义 |
| [wps-logic-correctness/platform-guard-removal.md](wps-logic-correctness/platform-guard-removal.md)、[wps-logic-correctness/platform-fork-macro-removal.md](wps-logic-correctness/platform-fork-macro-removal.md) | 平台守卫移除 / 分叉宏拆除导致的首次激活 | CC-D2 只针对「配置语义变更未做平台隔离」 |

---

## 真实案例（本规则来源）

以下为来源事故的修复前 / 修复后代码（示意）。审查时关注**代码形态**——归一化位置、键名版本、钳制成对性；形态相同即按对应条款报出。

### 反例：键名未版本化 + 双重换算 + 钳制不完整

```cpp
// 写入侧：值语义从「像素值」改为「归一化值」，键名未变
- settings.setValue("Width", pixelWidth);                 // 旧：存像素值
+ int normalizedWidth = qRound(pixelWidth / KLiteStyle::dpi());
+ settings.setValue("Width", normalizedWidth);            // 新：存归一化值（键名未变）

// 读取侧：只改上限比较，漏了下限钳制；存量像素值直接参与换算
- else if (pixelWidth > dpiScaled(maxWidth))               // 旧：像素值比像素值
+ else if (pixelWidth > maxWidth)                         // 新：逻辑值比逻辑值
      return dpiScaled(maxWidth);
- return pixelWidth;                                      // 旧：直接返回像素值
+ return qRound(dpiScaled(pixelWidth));                   // 存量像素值 × 缩放 = 双重换算
```

命中项：`CC-B1`（键名未版本化）、`CC-B2`（存量值不可区分）、`CC-C2`（双重换算）、`CC-C3`（缺下限钳制）、`CC-C4`（比较两侧语义混用）、`CC-D1`（影响面声明缺失）。

**典型后果**：高分辨率 + 大缩放档位的存量用户升级后，旧像素值被按新语义再次换算，尺寸异常放大；因测试环境未覆盖「高分屏旧包 → 新包升级」组合而延迟暴露。

### 正例：键版本化 + 旧键清理 + 成对钳制 + 脏数据兜底

```cpp
// 写入侧：存归一化宽度（与 DPI 解耦），并清理旧键
KPanelAreaWidget::~KPanelAreaWidget()
{
	if (m_areaSplitter == nullptr)
		return;

	if (m_areaSplitter->sizes().size() > 0)
	{
		int pixelWidth = m_areaSplitter->sizes().first();
		// 除以 dpi 缩放比保存归一化宽度，使记忆值与缩放解耦
		int normalizedWidth = qRound(pixelWidth / KLiteStyle::dpi());
		KHyperionSettings settings;
		settings.beginGroup("panelWidthGroup");
		settings.setValue("Width_V1", normalizedWidth);
		// 旧键已作废，清理掉避免残留
		settings.remove("Width");
	}
}

// 读取侧：成对钳制 + 脏数据回退默认 + 只认新键
int getPanelWidth()
{
	KHyperionSettings settings;
	settings.beginGroup("panelWidthGroup");

	// 归一化宽度钳制到逻辑上下限，避免脏数据导致显示异常
	auto clampWidth = [](int width)
	{
		if (width < kPanelWidthMin)  return kPanelWidthMin;
		if (width > kPanelWidthMax)  return kPanelWidthMax;
		return width;
	};

	// 统一只认新键 Width_V1：不存在（新安装或旧数据）时一刀切用默认最小宽度，
	// 并清理旧的像素值键，避免语义混用
	int widthV1 = settings.value("Width_V1", -1).toInt();
	if (widthV1 < 0)
	{
		widthV1 = kPanelWidthMin;
		settings.setValue("Width_V1", widthV1);
		settings.remove("Width");
	}
	settings.endGroup();

	return qRound(KLiteStyle::dpiScaled(clampWidth(widthV1)));
}
```

合规项（本例已满足、无需报出）：`CC-B1` / `CC-B2`（键版本化 `Width_V1`）、`CC-B3`（两侧清理旧键）、`CC-B4`（读到负值回退默认并写回）、`CC-B5`（升级首次读取落到默认最小宽度）、`CC-C1`（归一化存储与解耦）、`CC-C2`（只在读取侧做一次缩放，无双重换算）、`CC-C3`（上下限成对）、`CC-C4`（比较两侧同为归一化逻辑值）。

**注意正例中的取舍**：存量已被写坏的像素值不做语义还原，一刀切回退默认最小宽度，由用户重新拖动分割线恢复（拖动后会以新语义写回 `Width_V1`）。这是可接受策略，但**必须在提交说明的影响面中写明**，否则用户会报「升级后宽度被重置」。该取舍对应 `CC-B6`。

---

## 分级速查

```text
改动触及持久化配置键（setValue / value / remove / beginGroup）?
├── 键的值语义是否改变（单位 / 基准 / 是否归一化）?
│   ├── 是 → 键名是否版本化? 
│   │        ├── 否 → ❌ CC-B1/B2 [CRITICAL] 阻断
│   │        └── 是 → 是否清理旧键? 是否有兜底? 
│   │                 ├── 缺旧键清理 → ⚠️ CC-B3 [WARNING]
│   │                 ├── 缺兜底 → ❌ CC-B4 [CRITICAL]（崩溃/不可用）/ [WARNING]（仅显示异常）
│   │                 └── 升级后首次读取落到非法值 → ❌ CC-B5 [CRITICAL]
│   └── 否 → 键新增 / 改名 / 删除？同语义改名须迁移旧值（CC-B3），语义变更按上列判定
└── （独立维度，与上一项**分别检查**，同一改动可同时命中）值是否参与 DPI / 缩放换算?
    ├── setValue 存未归一化像素值 → ❌ CC-C1 [CRITICAL] 未与 DPI 解耦
    ├── 对像素值再乘缩放 → ❌ CC-C2 [CRITICAL] 双重换算
    ├── 比较两侧语义混用 → ❌ CC-C4 [CRITICAL]
    └── 钳制只写单侧 → ⚠️ CC-C3 [WARNING]

改动在跨平台共享路径上，需求却只在部分平台生效?
└── 未做平台宏隔离 → ❌ CC-D2 [CRITICAL]

提交影响面不含升级兼容 / 存量数据 / 平台差异 / 需求联动?
└── ⚠️ CC-D1 [WARNING]，且不得据此下调风险评级

该键的坏语义值已被线上版本写入过用户机器?
├── 新版本能识别并回退 → ✅ 安全（须在影响面写明）
└── 未处理 → ❌ CC-B6 [CRITICAL]，修复上线后用户仍会复现

提交说明称「兼容性无影响 / 已验证」但代码确有语义变更或缺兜底?
└── ⚠️ CC-E1 [WARNING]，以代码实际行为为准
```

---

## 审查检查清单

当 diff 中出现以下关键词 / 模式时，触发本模块审查：

| 触发信号 | 检查项 |
|----------|--------|
| `setValue` | 值语义是否变化（CC-B1）？存量值可否区分（CC-B2）？是否顺带清理旧键（CC-B3）？ |
| `value(` / `value<` | 默认值语义是否与写入侧一致？非法值是否有兜底（CC-B4）？升级首次读取是否安全（CC-B5）？ |
| `remove(` / `removeGroup` | 是否覆盖全部应清理的旧键（CC-B3）？同语义改名是否先迁移再清理（CC-B3）？ |
| `beginGroup` / `endGroup` | 分组是否配对？group 名是否随键名一起版本化？ |
| `KHyperionSettings` / `QSettings` / 注册表访问封装 | 读写点是否已清点，语义是否一致？ |
| `KLiteStyle::dpi` / `dpiScaled` / `scaleFactor` / `scaled(` | 是否对像素值再乘缩放（CC-C2）？归一化是否双向闭合（CC-C1）？ |
| 尺寸 / 位置类配置键（`*Width` / `*Height` / `*Size` / `*Pos`） | 是否归一化存储（CC-C1）？ |
| `*Min` / `*Max` / `*Default` 常量参与比较 | 上下限是否成对（CC-C3）？两侧语义是否一致（CC-C4）？ |
| `Q_OS_*` / `WIN` / `LINUX` / `DARWIN` / `ANDROID` / `OHOS` / `IOS` 在配置读写处 | 跨平台共享路径的配置语义变更是否已隔离（CC-D2）？ |
| commit message 的 `【影响面】` / `【影响平台】` / `【影响配置】` | 四项是否齐全（CC-D1）？ |
| 提交说明含「保证一致性」「兼容性无影响」「验证原 bug」 | 与代码行为是否相符（CC-E1）？ |
| diff 属 bugfix 且涉及配置键 | 坏语义存量值是否已处理（CC-B6）？ |
