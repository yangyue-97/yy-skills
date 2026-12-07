# WPS国际化审查规范

本文件为 SKILL.md 中[国际化]模块提供审查规则，涵盖 QLocale 收敛（krt::l10n）、UI 字体（C++ / kuip / `.ui` / `.qss` 硬编码族名）、tr() 复数翻译（numerus）、图标资源（MUI 目录与跟包）、kuip 资源接入（wps_add_resources）与快捷键键盘布局（KUIP-3.*）、域名硬编码合规、RTL 控件绘制适配（KRTLHelper）、`.ts` 翻译合规（机翻/未翻译标签）、翻译标记与源串规范（提取 API / 禁止拼接 / qm 加载）等。
[详细规则]中所有子项默认标记为[CRITICAL]；若条款标题显式标注了其他级别，则按条款标题指定级别输出。

## 审查子模块清单

审查 diff 时须逐项检查以下子模块：

| 子模块 | 条款前缀 | 审查要点 |
|--------|----------|----------|
| §1 QLocale 收敛到 krt::l10n | LC-* | diff 中 QLocale 直接格式化须收敛；§1.3 豁免场景禁止报告；§1.4 能力缺口禁止要求改为 krt::l10n |
| §2 UI 字体国际化 | UF-* | C++/kuip/.ui/.qss 字体族名硬编码（UF-1.1～1.5）；QSS/子控件单独设字体（UF-1.2）；l10n 废弃键；须走 KFontHelper::uiFontFamily() |
| §3 tr() 复数翻译（numerus） | PS-* / PL-* | `%N` 是否控制单复数、方案选择、占位符重编号、.ui 配套删除 |
| §4 图标资源国际化 | IC-* / FL-* | 含中文图标须 mui/zh_CN/；qrc 产物须跟 filelist |
| §5 kuip 国际化规则 | KUIP-* | wps_add_resources 接入；`<shortcut key>` 新增或改 key 为数字/符号 WARNING |
| §6 域名硬编码审查 | DM-* | WPS 自有域名硬编码 CRITICAL；非自有域名 WARNING；仅审查指定 bundle 内 C++ 新增/修改行 |
| §7 RTL 控件绘制适配 | RTL-* | 手绘须 KRTLHelper 镜像；禁止双重镜像、QPixmap 内镜像、hitTest 坐标镜像 |
| §8 翻译审查（.ts） | TS-* | 核心语言 zh_CN/en_US/ja_JP 禁机翻+未翻译；BC 级仅禁 unfinished；禁止手改 message；插件改源串须同步 ts |
| §9 翻译标记与源串规范 | TR-* | 提取 API 选型、禁中文源串/禁 QObject::tr/禁拼接、ui 去 translatable、qm fallback |

# 详细规则

## 1. QLocale 收敛到 krt::l10n

`krt::l10n`（`krt/l10n.h`，实现于 `core_bundle/framework/krt/l10n.cpp`）内部通过 `krt::i18n::regionLanguage()` 构建 `QLocale`，确保全局使用统一的 region 语言。直接构造 `QLocale` 会绕过该机制，导致本地化行为不一致。

审查 diff 中涉及 `QLocale` 的 C++ 代码时，须区分**应收敛的格式化用法**与**§1.3 豁免场景**；仅对 diff 新增/修改行输出意见。

### 1.1 禁止直接构造 QLocale

**[规则] LC-1.1** diff 新增/修改行中，禁止直接使用 `QLocale` 进行本地化格式化操作。

以下用法须报 CRITICAL，并建议改为 §1.2 映射表中对应的 `krt::l10n` API：

```cpp
// 错误：直接构造 QLocale 格式化
QLocale().toString(dateTime, QLocale::ShortFormat);
QLocale::system().toString(bytes, 'f', 2);
QLocale(QLocale::English).toString(QDateTime::currentDateTimeUtc(), "ddd, dd MMM yyyy HH:mm:ss") + " GMT";

// 正确
#include <krt/l10n.h>
krt::l10n::toString(dateTime, krt::l10n::ShortFormat);
krt::l10n::toString(bytes, 'f', 2);
krt::l10n::getGMTFormatDateTime();
```

**[规则] LC-1.2** diff 新增/修改行中，`QLocale::system()` 用于获取 locale 属性或格式化时，须收敛到 `krt::l10n`。

典型需收敛调用：`amText()`、`pmText()`、`name()`、`bcp47Name()`、`dayName()`、`monthName()`、`currencySymbol()`、`toCurrencyString()`、`compare()`（简单两字符串比较）、`script()`、`nativeCountryName()`、`nativeLanguageName()`。

```cpp
// 错误
return QString(QLocale::system().name());

// 正确
#include <krt/l10n.h>
return krt::l10n::name();
```

**[规则] LC-1.3 [WARNING]** diff 新增 `#include <QLocale>` 或扩大 `QLocale` 使用范围时，须确认是否应改为 `#include <krt/l10n.h>`。

若新增 include 仅服务于 §1.3 豁免场景，**禁止**报告。

### 1.2 替换映射表

审查命中 LC-1.1/LC-1.2 时，修复建议须引用下表对应 API：

| QLocale 用法 | krt::l10n 替换 | 备注 |
|---|---|---|
| `QLocale(QLocale::English).toString(QDateTime::currentDateTimeUtc(), "ddd, dd MMM yyyy HH:mm:ss") + " GMT"` | `krt::l10n::getGMTFormatDateTime()` | 仅适用于 `currentDateTimeUtc()` |
| `QLocale().toString(datetime, formatType)` / `QLocale::system().toString(datetime, ...)` | `krt::l10n::toString(datetime, format)` | `format` 使用 `krt::l10n::DateFormatType` |
| `QLocale().toString(date, formatType)` | `krt::l10n::toString(date, format)` | |
| `QLocale().toString(time, formatType)` | `krt::l10n::toString(time, format)` | |
| `QLocale().toString(整数)` | `krt::l10n::toString(整数)` | 支持 int/uint/int64/uint64/short/ushort 重载 |
| `QLocale().toString(浮点数, fmt, prec)` | `krt::l10n::toString(浮点数, fmt, prec)` | 默认：`'g'`，精度 `6` |
| `locale.dayName(day, QLocale::ShortFormat)` | `krt::l10n::dayName(day, krt::l10n::ShortFormat)` | |
| `locale.dayName(day, QLocale::LongFormat)` | `krt::l10n::dayName(day, krt::l10n::LongFormat)` | |
| `locale.monthName(month, QLocale::ShortFormat)` | `krt::l10n::monthName(month, krt::l10n::ShortFormat)` | |
| `locale.monthName(month, QLocale::LongFormat)` | `krt::l10n::monthName(month, krt::l10n::LongFormat)` | |
| `QLocale::system().amText()` | `krt::l10n::amText()` | |
| `QLocale::system().pmText()` | `krt::l10n::pmText()` | |
| `QLocale::system().name()` | `krt::l10n::name()` | |
| `locale.bcp47Name()` | `krt::l10n::bcp47Name()` | |
| `locale.currencySymbol(QLocale::CurrencySymbol)` | `krt::l10n::currencySymbol(krt::l10n::Symbol)` | 还支持 `IsoCode`、`DisplayName` |
| `locale.toCurrencyString(value)` | `krt::l10n::toCurrencyString(value)` | 支持 int64/uint64/double 重载 |
| `QCollator c; c.setLocale(QLocale::system());` | `krt::l10n::compare(strL, strR)` | 仅适用于简单的两字符串比较 |
| `locale.scriptToString(locale.script())` | `krt::l10n::script()` | |
| `locale.countryToString(locale.country())` | `krt::l10n::nativeCountryName()` | |
| `locale.languageToString(locale.language())` | `krt::l10n::nativeLanguageName()` | |

**DateFormatType 枚举映射**

| QLocale | krt::l10n |
|---|---|
| `QLocale::LongFormat` | `krt::l10n::LongFormat` |
| `QLocale::ShortFormat` | `krt::l10n::ShortFormat` |
| `QLocale::NarrowFormat` | `krt::l10n::NarrowFormat` |

### 1.3 豁免场景（禁止报告）

以下场景**禁止**输出 LC-1.1/LC-1.2 相关审查意见：

**[规则] LC-2.1** `QLocale::c()` — C locale 有特殊语义（固定小数点 `.`、无分组），用于机器可读格式的序列化/解析。

**[规则] LC-2.2** 编译日期解析 — `QLocale(QLocale::English).toDate(__DATE__, "MMM d yyyy")` 有意使用英文解析编译器的 `__DATE__` 宏。

**[规则] LC-2.3** PQ (Power Query) 特定 culture 的 locale — `QLocale(culture)` 其中 `culture` 来自用户数据；须匹配文档 culture，而非应用 region。

**[规则] LC-2.4** Qt 控件的 locale 选项 — `option.locale.setNumberOptions(QLocale::OmitGroupSeparator)` 和控件上的 `setLocale(QLocale::English)`；Qt 框架要求。

**[规则] LC-2.5** 传给 Qt 基础设施的 `QLocale::system()` — 如测试代码中 `QScreen` 的构造参数。

**[规则] LC-2.6** 语言/国家枚举比较 — `locale.language() == QLocale::Chinese` 或 `QLocale::Thai` 判断；类型级比较，非格式化操作。

**[规则] LC-2.7** HTTP 日期解析（非格式化） — `QLocale(QLocale::English).toDateTime(headers.value("Expires")...)` 用英文解析服务端响应；协议规范，非本地化。

**[规则] LC-2.8** 混合 C locale 与 system locale — 如 `str.replace(QLocale::c().amText(), QLocale::system().amText())` 中，仅 `QLocale::system()` 部分应收敛；`QLocale::c()` 部分保留。

```cpp
// 仅 system 侧需收敛
str.replace(QLocale::c().amText(), krt::l10n::amText());
```

### 1.4 krt::l10n 能力缺口（禁止要求收敛）

**[规则] LC-3.1 [SUGGESTION]** 以下 QLocale 用法 `krt::l10n` 尚无对应封装，**禁止**在审查意见中要求改为 `krt::l10n`；可提示为 API 扩展候选：

| QLocale 用法 | 状态 |
|---|---|
| `QLocale::system().decimalPoint()` | 无封装 |
| `QLocale::system().measurementSystem()` | 无封装 |
| `QLocale::system().toDouble(text, &ok)` | 无封装（解析而非格式化） |
| `QLocale::system().dateFormat(QLocale::ShortFormat)` | 无封装（返回格式字符串，非格式化结果） |
| `QLocale().uiLanguages()` | 应使用 `krt::i18n` 相关接口 |
| `QLocale::matchingLocales(...)` | 枚举 API，无封装 |
| 对任意 locale 调用 `QLocale::languageToString(...)` / `QLocale::countryToString(...)` | `krt::l10n::nativeLanguageName()` 仅适用于当前 region |
| 使用自定义 QDateTime 参数的 GMT 格式化 | `getGMTFormatDateTime()` 仅使用 `currentDateTimeUtc()` |
| `toString(datetime, 自定义格式字符串)` | `krt::l10n::toString` 仅接受 `DateFormatType` 枚举 |

**[规则] LC-3.2 [SUGGESTION]** diff 涉及 locale 收敛改造时，影响面描述须基于改动行 blame 信息及模块归属，说明受影响的功能场景。

## 2. UI 字体国际化

审查 diff 中涉及 UI 控件字体的**新增/修改行**时，须覆盖 C++、kuip、`.ui`、`.qss` 四类载体；仅对 diff 内实际改动的字体族名相关行输出意见。

### 2.1 字体族名硬编码

#### 审查场景一览

| 载体 | 常见路径/扩展名 | 典型硬编码写法 | 对应条款 |
|------|-----------------|----------------|----------|
| C++ 源码 | `*.cpp` `*.h` | `setFamily("…")`、`QFont("…")`、`setStyleSheet("font-family:…")` | UF-1.1 |
| kuip 主题 | `*.kuip` | `<font … family="Microsoft YaHei" …/>`、`<font family="…">` | UF-1.3 |
| Qt Designer | `*.ui` | `<property name="font">` 内 `<family>…</family>` | UF-1.4 |
| QSS 样式表 | `*.qss`、资源内嵌 QSS | `font-family:`、`font:` 简写中的族名 | UF-1.5 |
| C++ 内嵌 QSS | `setStyleSheet(...)` 字符串 | 同上 | UF-1.2 |

> UI 控件字体族名应通过应用启动时的 `KFontHelper::uiFontFamily()` 全局设置生效；kuip / `.ui` / `.qss` 中写死族名会绕过该入口，导致多语言/多平台字体切换失效。

**[规则] UF-1.1** 禁止在 C++ UI 代码中硬编码字体族名。

diff 新增或修改的 C++ 代码中，不得直接写死字体族名字符串（如 `"Microsoft YaHei"`、`"Segoe UI"`、`"PingFang SC"`）用于 UI 控件。

```cpp
// 错误：硬编码字体族名
font.setFamily("Microsoft YaHei");
widget->setFont(QFont("Segoe UI", 9));
setStyleSheet("font-family: 'Arial';");

// 正确：通过统一接口获取字体
font.setFamily(KFontHelper::uiFontFamily());
```

例外：文档内容字体（非 UI 控件字体）、单元测试、通过 API 设置字体的场景。

**[规则] UF-1.3** 禁止在 kuip 中硬编码 UI 字体族名。

审查 diff 中新增或修改的 `*.kuip` 行时，`<font>` 及相关节点**不得**写死 `family`（或等价属性）为具体字体族名。字号、字重等非族名属性可保留。

```xml
<!-- 错误：kuip 写死字体族名 -->
<font name="text" family="Microsoft YaHei" pixelSize="12"/>

<!-- 正确：省略 family，由控件继承 KFontHelper::uiFontFamily() 设置的全局 UI 字体 -->
<font name="text" pixelSize="12"/>

<!-- 正确：通过 base 复用不含 family 的父 style，仅覆盖颜色等非字体属性 -->
<style class="KxFoo_Btn" base="KxBar_CommonBtn">
    <color name="text" value="CommonPalette::text-03"/>
</style>
```

**审查要点：**

1. 仅审查 diff 中**新增/修改**的 kuip 行；未改动的历史硬编码不在本条追溯范围内。
2. 新增 `<style>` 时，禁止照抄同文件内既有 style 的 `family="Microsoft YaHei"` 等写法作为模板；应省略 `family` 或 `base` 到无族名的 style。
3. diff **仅**修改 `<color>`、`<hint>`、图标等非字体属性、且未新增/修改 `family` 时，**禁止**报告 UF-1.3。

**[规则] UF-1.4** 禁止在 `.ui` 文件中为 UI 控件硬编码字体族名。

审查 diff 中新增或修改的 `*.ui` 时，不得为控件单独指定 `<family>`（含 Qt Designer 保存的 `<property name="font">` / `<property name="styleSheet">` 中的 `font-family`）。

```xml
<!-- 错误：.ui 写死字体族名 -->
<property name="font">
 <font>
  <family>Microsoft YaHei</family>
  <pointsize>12</pointsize>
 </font>
</property>

<!-- 正确：删除 font 属性块，控件继承 app 全局 UI 字体 -->
<!-- （无 <property name="font">） -->
```

**审查要点：**

1. numerus / 文案迁移导致删除 `<property name="text">` 时，若同步新增 `<property name="font">` 写死族名，仍属违规。
2. `.ui` 中 `styleSheet` 含 `font-family:` 时，按 UF-1.5 同等审查。
3. 仅修改 `geometry`、`sizePolicy` 等与字体无关属性时，**禁止**报告 UF-1.4。

**[规则] UF-1.5** 禁止在 `.qss` 文件及资源 QSS 片段中硬编码 UI 字体族名。

审查 diff 中新增或修改的独立 `*.qss`、qrc 内 QSS、主题导出的样式片段时，不得出现写死的 `font-family` / `font` 族名（含带引号、反引号及逗号回退列表）。

```css
/* 错误：.qss 写死字体族名 */
QPushButton {
    font-family: "Microsoft YaHei", "PingFang SC";
    font-size: 12px;
}

/* 正确：仅保留字号/颜色等，不写 font-family，继承全局 UI 字体 */
QPushButton {
    font-size: 12px;
    color: #242f44;
}
```

**审查要点：**

1. C++ 中 `setStyleSheet(QString(...))` 的字符串内容适用 **UF-1.2**；独立 `.qss` 文件适用本条。
2. `font-size` / `font-weight` / `color` 等非族名项可保留；仅 `font-family` 及 `font:` 简写中的族名部分禁止硬编码。
3. 文档预览、打印专用 QSS（明确标注非 UI 控件皮肤）可列入例外，须在 diff 或注释中有直接证据。

**[规则] UF-1.2** QSS 中禁止设置字体族名，子控件禁止单独设置字体。

应用启动时已通过 `KFontHelper::uiFontFamily()` 统一设置全局字体，`KFontHelper::uiFontFamily()` 是获取 UI 字体族名的唯一标准入口。子控件会自动继承全局字体，无需再单独设置。在 QSS 或子控件代码中重复设置字体族名，会绕过统一入口，导致后续全局字体变更无法生效。

```cpp
// 错误：QSS 中设置字体
setStyleSheet("font-family: 'Microsoft YaHei';");

// 错误：子控件单独设置字体族名
widget->setFont(QFont("Microsoft YaHei", 9));

// 错误：即使用了统一接口，子控件也不应单独设置
font.setFamily(KFontHelper::uiFontFamily());
widget->setFont(font);

// 正确：不设置，继承 app 启动时通过 KFontHelper::uiFontFamily() 设置的全局字体
```

### 2.2 全局字体设置

**[规则] UF-2.1 [WARNING]** 全局字体设置必须审慎。

`qApp->setFont()` / `promeApp->setFont()` 会覆盖所有未单独设置字体的控件，`getTheme()->setDefaultFont()` 会影响主题加载后的默认字体。新增或修改此类调用需审查：

1. 是否有明确的产品需求支撑（不应随意添加全局字体设置）
2. 参数来源是否为主题/配置（不应硬编码）
3. 是否考虑了对已有控件字体的覆盖影响

### 2.3 模块默认字体

**[规则] UF-3.1 [WARNING]** 模块默认字体实现须走统一接口。

各模块的 `getDefaultFont()` 实现（如 `ApplicationSkin::getDefaultFont`）是模块级字体入口：

1. 实现中应使用 `KFontHelper::uiFontFamily()`，而非硬编码字面量
2. 新增 `getDefaultFont` 重写时需评估是否应复用已有的上层实现
3. 修改返回值时需评估对该模块所有 `setDefaultFont(getDefaultFont())` 调用点的影响

### 2.4 控件字体来源

**[规则] UF-4.1 [SUGGESTION]** setFont 调用应明确字体来源。

控件 `->setFont()` / `.setFont()` 调用时，传入的 `QFont` 对象应有可追溯的来源：

- 优先来自 `KFontHelper::uiFontFamily()` 或统一封装
- 若来自局部构造的 `QFont`，需确认族名和字号的来源合理
- 排除 `QPainter::setFont()`（绘制字体，非控件 UI 字体）

### 2.5 l10n 字体配置

**[规则] UF-5.1 [WARNING]** l10n 字体配置键名须使用标准键。

WPS 通过 `krt::l10n::getString` 获取本地化字体配置。UI 控件字体已统一由 `KFontHelper::uiFontFamily()` 提供，**不再**通过 l10n 配置；`GUI_FONT`、`GUI_DIALOG_FONT` 键已废弃删除。

当前仍支持的标准键名仅限文档/内容场景：

| 键名 | 用途 |
|------|------|
| `DEFAULT_FONT` | 默认字体（文档内容） |
| `DEFAULT_WORDART_TEXT_FONT` | 艺术字默认字体 |

使用非标准键名、已废弃键名或拼写错误的键名将导致获取为空，回退到系统默认字体。

**[规则] UF-5.2** UI 字体禁止通过 l10n 配置获取。

不得新增或保留 `getString("GUI_FONT")`、`getString("GUI_DIALOG_FONT")` 等已废弃用法；UI 字体应使用 `KFontHelper::uiFontFamily()`（见 UF-6.1）。

### 2.6 字体封装接口

**[规则] UF-6.1** 必须设置字体的场景须通过 `KFontHelper::uiFontFamily()` 获取字体族名。

大多数子控件应继承全局字体（见 UF-1.2），但在少数必须显式设置字体的场景（如 app 启动设置全局字体、`getDefaultFont` 实现），禁止硬编码或通过 `qApp->font().family()` 等非标准途径获取，必须使用 `KFontHelper::uiFontFamily()`。

```cpp
// 错误：硬编码或非标准途径
font.setFamily("Microsoft YaHei");
font.setFamily(qApp->font().family());

// 正确：通过统一接口
font.setFamily(KFontHelper::uiFontFamily());
```

例外：文档/内容场景的 l10n 配置字体（`DEFAULT_FONT`、`DEFAULT_WORDART_TEXT_FONT`，通过 `krt::l10n::getString` 获取）不受此条约束；UI 字体不在此例外范围内。

## 3. tr() 复数翻译（numerus）

### 3.1 语义判定：是否应使用 numerus

**[规则] PS-1.1** 须判断 `%N` 是否控制名词单复数。

审查每个 `tr()` 调用时，核心问题是：**当 `%N` 的值从 1 变到 2 时，句中名词的单复数形式是否需要改变？**

- 需要改变 → 应使用 `%n` numerus（见 §3.2 及以下）
- 不需要改变 → 保持 `%N`，**禁止**误用 numerus

```cpp
// 不需 numerus：%1 是演示文稿名称，"Slide" 始终单数
tr("In the %1 Slide").arg(slideName)

// 需要 numerus：%1 是文件数量
tr("Delete %1 files").arg(fileCount)  // 应改为 tr("Delete %n files", nullptr, fileCount)
```

**[规则] PS-2.1** 以下 arg 语义表明占位符代表数量，须使用 numerus。

| 触发条件 | 示例 |
|---------|------|
| `QString::number(...)` 或变量定义为 `= QString::number(...)` | `.arg(QString::number(n))` |
| 纯整数字面量 | `.arg(42)` |
| 变量声明为 int/size_t/qint64 等整数类型 | `int count = ...; .arg(count)` |
| 函数调用链末端为数量函数 | `.size()`、`.count()`、`.length()`、`.rows()`、`.columns()`、`.toInt()` |
| 变量名含 count/num/total/amount/max/min 等数量语义 | `nDeletedCount`、`fileNum` |
| 多语言翻译确认 %N 数量变化影响名词单复数 | 翻译串中随数量变化词形不同 |

**[规则] PS-2.2** HTML 包裹的数量值仍须 numerus。

若 arg 为 `QString("<font ...>%1</font>").arg(filterCount)` 等 HTML 样式包裹的计数值，HTML 仅为样式，**不影响** numerus 判定——名词单复数仍受内部计数值控制。

```cpp
// 需要 numerus：%1 最终是 filterCount，documents 单复数受其控制
.arg(QString("<font color=red>%1</font>").arg(filterCount))
```

**[规则] PS-3.1 [WARNING]** arg 为字符串类型时禁止 numerus。

以下 arg 语义表明 `%N` 是字符串/名称，**不应**复数化：

| 类别 | 触发条件 | 示例 |
|------|---------|------|
| 字符串类型 | arg 为 QString/std::string/krt::tstring/const char* 等 | `QString fileLimit = formatBytesSize(...); .arg(fileLimit)` |
| 字符串转换函数 | `krt::fromUtf16`、`QString::fromUtf8` 等 | `.arg(krt::fromUtf16(bstrName))` |
| 大小格式化函数 | `formatBytesSize()` 等返回格式化字符串 | `.arg(formatBytesSize(size))` |
| 名称/字面量 | 纯字符串字面量、`tr("literal")`、三元 `cond ? tr("A") : tr("B")` | `.arg("Union")`、`.arg(tr("photo"))` |
| 品牌/名称函数 | `getProductName()`、`getWPSDriveShortName()` 等 | `.arg(getWPSDriveShortName())` |
| 名称性函数后缀 | 函数名以 Name/Text/Type/Display/Label/Title/Desc/Path/Brand/Format/Suffix 等结尾 | `.arg(m_operationTypeText)` |
| 变量名限定词 | camelCase 后缀含 Name/Text/Label/Title/Desc/Path/Brand/Str 等 | `brandWPSOffice`、`unSupportedSuffix` |
| 等级类变量名 | 含 vip/level/tier/plan | `commonVipStr` |

**[规则] PS-3.2 [WARNING]** 类型推断优先于变量名关键词。

变量名含 count/size/num 等数量类关键词，但声明类型为 QString 且非 `QString::number()` 时，以**类型推断**为准，禁止 numerus。

```cpp
// 不需 numerus：size 是 QString 格式化大小，不控制 "file" 单复数
QString size = formatBytesSize(filesizeLimit, false, 2);
tr("...%1 single file...").arg(size)
```

**[规则] PS-3.3 [WARNING]** 以下文本模式通常不需 numerus。

| 模式 | 示例 | 说明 |
|------|------|------|
| 维度/乘积 | `%1 * %2 Table` | 描述尺寸，"Table" 为类型词 |
| 格式修饰 | `in %1 format`、`%1 format files` | %1 为格式/后缀名 |
| 序号/页码 | `page %1`、`slide %1` | %1 为页码/序号 |
| 单位量词 | `%1MB`、`%1 GB` | %1 为数值+单位 |
| 限定词修饰 | `is %1 function`、`login %1 account` | %1 为等级/类型修饰词 |

**[规则] PS-3.4 [SUGGESTION]** 代码已手动处理单复数分隔时勿重复 numerus 化。

原串中 `%N Noun / %M Nouns` 或 `%N Noun \| %M Nouns` 形式表示代码已手动区分单复数，仅 `/` 或 `|` 后的复数占位符需关注，单数侧占位符不应再 numerus 化。

**[规则] PS-4.1 [WARNING]** 审查须正确定位 `%N` 对应的 arg 参数。

占位符 `%N` 对应 `tr()` 后链式调用的第 N 个 `.arg()` 参数。须按以下顺序定位：

1. **同语句直接 `.arg()`**：提取第 N 个参数；注意 `tr()` 被 `QString(tr(...))` 等包裹时，`.arg()` 可能在外层 `)` 之后
2. **间接 arg 链**：`tr()` 结果赋给变量（含 `m_` 成员变量）后，在同函数或全文搜索该变量的 `.arg()` 调用
3. **HTML 实体**：`.ts` 中 `&amp;` 等编码与 C++ 源码不同，匹配 `tr()` 时须同时考虑原始文本与 HTML 解码文本

**[规则] PS-4.2 [WARNING]** 成员变量 arg 须查 .h 声明类型。

arg 为 `m_` 前缀成员变量时，须在同目录 `.h` 中查找声明类型后再判定字符串/整数语义。

**[规则] PS-5.1** 禁止新增 `%N` + 可数名词且 arg 为数量的非 numerus 写法。

diff 中新增或修改的 `tr("%1 files").arg(count)` 类代码（arg 为整数/数量函数/数量语义变量），须改为 `tr("%n files", nullptr, count)`。

**[规则] PS-5.2 [WARNING]** 禁止对非数量 arg 新增 numerus。

diff 中将本不需复数化的 `%N`（字符串/名称/格式修饰等，见 PS-3.1、PS-3.3）改为 `%n`，会导致翻译条目膨胀且无实际单复数需求。

### 3.2 方案选择

**[规则] PL-1.1** 须按占位符数量选择正确复数方案。

| 需复数化的占位符个数 | 方案 | 说明 |
|---------------------|------|------|
| 1 | 整句 numerus | `tr("...%n days...", nullptr, n)`，整句作为一个 numerus message |
| ≥2 | 骨架句 + 独立复数 arg | 拆分为骨架句 + 多个 `tr("%n xxx", nullptr, n)` 子翻译 |

**1 个占位符时严禁骨架拆分**。误用骨架拆分会导致骨架句 source 与旧 source 不同，lupdate 无法继承旧翻译，所有语言翻译丢失。

**[规则] PL-1.2** 禁止拼接方案替代骨架句拆分。

不得使用 `tr("...%n rows") + tr(" or %n cols...")` 等字符串拼接方案——翻译不完整，无法调序。

**[规则] PL-1.3** 禁止用手动单复数分支替代 numerus。

```cpp
// 错误：手动单复数分支
nIndex > 1 ? tr("Undo %1 Actions").arg(n) : tr("Undo %1 Action").arg(n)

// 正确：numerus 整句
tr("Undo %n Actions", nullptr, n)
```

### 3.3 占位符与 .arg() 链

**[规则] PL-2.1** 多 `%x` 源串仅复数化目标占位符，其余须重编号。

当 source 含多个 `%x` 但仅其中一个需复数化时，只将被复数化的 `%x` 改为 `%n`，其余占位符从 `%1` 起按原顺序重编号；`.arg()` 链同步调整（复数值改为 `tr()` 第三参数，去掉对应 `.arg()`）。

```cpp
// 仅 %2 需复数化
// 改造前
tr("%1 cannot exceed %2 words.").arg(name).arg(maxWords)
// 改造后
tr("%1 cannot exceed %n words.", nullptr, maxWords).arg(name)
```

**[规则] PL-2.2** `%n` 必须对应数量变量，禁止变量错位。

改造后须逐项核对：
- `%n` 在字符串中的位置是否对应需复数化的名词（如 pictures/files/pages）
- `nullptr` 后的第三参数是否为原 `%x` 对应的数量变量
- 剩余 `.arg()` 顺序是否与字符串中 `%1`/`%2` 位置一一对应

```cpp
// 错误：%1 与 %n 位置、变量均反了
tr("There are %1 pictures exceeding %nMB", nullptr, sizeVar).arg(countVar)

// 正确：%2→%n，%1 保持
tr("There are %n pictures exceeding %1MB", nullptr, countVar).arg(sizeVar)
```

**[规则] PL-2.3** numerus 调用须使用正确 `tr()` 签名。

- source 使用英文**复数形式**（如 "Actions" 而非 "Action"）
- 第二参数为 `nullptr`
- 第三参数为 int 数量值
- 删除对数量值的 `.arg(n)`（Qt 自动处理 `%n`）

### 3.4 多复数骨架句

**[规则] PL-3.1 [WARNING]** 骨架句 + 复数 arg 须使用 disambiguation 第二参数。

- **骨架句**：第二参数为 `"Full sentence: <骨架句全文>"`
- **各复数 arg**：第二参数为 `"Part of: <骨架句全文>"`
- 第二参数中的骨架句文本须与实际骨架句 `tr()` 第一参数**完全一致**

```cpp
tr("Filter range exceeds %1 or %2, ...",
   "Full sentence: Filter range exceeds %1 or %2, ...")
    .arg(tr("%n rows",
            "Part of: Filter range exceeds %1 or %2, ...",
            rows))
    .arg(tr("%n columns",
            "Part of: Filter range exceeds %1 or %2, ...",
            cols))
```

**[规则] PL-3.2** 骨架句拆分须严格保留原始空格。

骨架句中 `%1`/`%2` 替代原名词短语位置时，**严格保留原始空格**（不增不减）；连接词（如 "or"）留在骨架句中。

### 3.5 numerus 改动中的源串约束

**[规则] PL-4.1** numerus 相关改动中，`tr()` 源串除占位符外不得变更。

diff 涉及 `%n` numerus 化（含 `%x` → `%n`、占位符重编号、添加 `nullptr` 与数量第三参数）时，`tr()` 第一参数**仅允许**上述占位符与参数形式调整，**禁止**同时修改措辞、拼写、标点及前后空格。违反会导致 source 与 TS 旧条目不匹配，lupdate 无法继承已有翻译。

允许的调整：`.arg()` 链重排、复数数量改为 `tr()` 第三参数。

```cpp
// 错误：numerus 化同时修正拼写
- tr("Undo %1 Action").arg(n)
+ tr("Undo %n actions", nullptr, n)

// 正确：仅做占位符与参数调整
- tr("Undo %1 Actions").arg(n)
+ tr("Undo %n Actions", nullptr, n)
```

### 3.6 .ui 文件配套

**[规则] PL-5.1 [WARNING]** .ui 文本迁移至 C++ numerus 时须删除 .ui 中对应字符串。

diff 同时涉及 `.ui` 与 `.cpp` 的 numerus 迁移时：
1. 删除 `.ui` 中待改造字符串所在的整个 `<property name="text">` 块，防止 lupdate 生成冲突的非 numerus 条目
2. 在同名 `.cpp` 中改为 `tr()` numerus 形式，仅做 `%x` → `%n` 占位符替换

```cpp
// 错误：仍从 .ui 取文本再 .arg()
m_ui->lbInfo->setText(m_ui->lbInfo->text().arg(m_nCount));

// 正确
m_ui->lbInfo->setText(tr("Click OK, the %n selected  names will be deleted", nullptr, m_nCount));
```

## 4. 图标资源国际化

审查图标相关 diff 时按顺序检查：**MUI 路径 → qrc 编译（CMakeLists）→ 安装包跟包（filelist）**。路径正确但 filelist 未同步，运行时仍会缺图标。

### 4.1 MUI 目录放置

**[规则] IC-1.1** 含中文的图标须放在 `mui/` 目录下。

diff 新增或修改的图标资源（`.bmp`、`.png`、`.svg` 等）若含非英文字符（简中 OCR 判定为置信中文），路径**必须**位于 `mui/` 目录树内，不得放在模块根目录或其他非 `mui` 路径。

**[规则] IC-1.2** 含简中的图标须放在 `mui/zh_CN/` 下。

含置信中文的图标**必须**位于 `mui/zh_CN/`（大小写不敏感，如 `mui/zh_cn`），**禁止**仅放在 `mui/default/` 或其他语言目录（如 `mui/en_US/`）。

```text
// 错误：含中文图标在非 mui 路径
Coding/plugin_bundle/.../res/icons/save_cn.png

// 错误：含中文图标在 mui/default
.../mui/default/icons/save_cn.png

// 正确
.../mui/zh_CN/icons/save_cn.png
```

**[规则] IC-1.3 [SUGGESTION]** 小尺寸图标与格式边界。

宽、高均 ≤32px 的图标 OCR 检测价值有限；`.icns`、`.gif` 不在常规 OCR 扫描范围内。审查时若 diff 涉及此类文件且路径违规，仍按 IC-1.1、IC-1.2 判定。

### 4.2 qrc 编译与 filelist 跟包

图标放入 `mui/zh_CN/` 后，通常通过 `wps_custom_compile(qrc ...)` 编译为 `icons_svg.data` 等产物。diff 涉及 qrc 编译或 OUTPUT 变更时，须同步审查 filelist。

**[规则] FL-1.1** 图标 qrc 产物在 Win/Linux/OHOS/Android 上须跟 filelist。

`wps_custom_compile(qrc ...)` 不带 `WPS_ADD_INSTALL` 时，编译产物**不会**自动打入安装包。在 Win/Linux/OHOS/Android 平台，即使 CMakeLists 中存在 `WPS_ADD_INSTALL`，打包流程也会清空 `WPS_ADD_INSTALL_PACKAGES`（`wps.cmake` 注释：Windows/OHOS/LINUX make package not depends WPS_ADD_INSTALL），**仍须**通过 filelist 跟包。

diff 新增或变更图标 qrc 的 `OUTPUT`（如 `office6/addons/模块/mui/zh_CN/icons_svg.data`）时，须检查对应平台 filelist 是否已同步更新。

```cmake
# 典型图标 qrc 编译（无 WPS_ADD_INSTALL → 必须改 filelist）
wps_custom_compile(qrc
    INPUT mui/zh_CN/icons.qrc
    OUTPUT office6/addons/kadvancedprintentry/mui/zh_CN/icons_svg.data
)
```

**[规则] FL-1.2 [WARNING]** Mac 上图标 qrc 可依赖 `WPS_ADD_INSTALL` 自动安装。

Mac 平台 `WPS_ADD_INSTALL` 会调用 `wps_apple_install_resource` 自动安装资源；但仍须确认 Mac filelist（`shell_bundle/tools/mac/installerbuild/tools/filelist/`）是否需要同步更新。

**[规则] FL-1.3 [WARNING]** 图标/MUI 资源须写入 `i18n_filelist.txt`。

`OUTPUT` 路径含 `mui/<locale>/`（如 IC-1.2 要求的 `mui/zh_CN/`）时，属于国际化/多语言资源，应优先检查 `i18n_filelist.txt`（及对应语言 filelist）是否已同步，而非仅改 `unified_filelist.txt`。

| 资源类型 | 目标 filelist（Linux 示例） |
|---------|---------------------------|
| 通用资源 | `unified_filelist.txt` |
| 图标/MUI 多语言资源 | `i18n_filelist.txt` 及对应语言 filelist |
| 仅国内版 | `domestic_filelist.txt` |
| 仅海外版 | `oversea_filelist.txt` |

**[规则] FL-2.1** 模块未跟包时禁止为图标单独添加 filelist 条目。

若目标平台 filelist 中**完全没有**该模块的任何条目（`.so`、`.qm`、`.data` 等均无），说明该模块不在此平台跟包，**禁止**仅为新增 `icons_svg.data` 等图标产物单独添加 filelist 条目。

**[规则] FL-2.2 [SUGGESTION]** `mui/zh_CN/` 目录级条目已覆盖时勿重复添加图标文件。

若 filelist 中已有 `/office6/addons/模块名/mui/zh_CN/` 目录级条目，该目录下新增的 `icons_svg.data` 已被覆盖，无需再单独列出。注意：`mui/default/*` 通配符**不覆盖** `mui/zh_CN/`（IC-1.2 禁止将含中文图标放在 default）。

**[规则] FL-2.3** 图标 filelist 条目格式须与 OUTPUT 路径一致。

filelist 条目须与 CMakeLists `OUTPUT` 及 IC-1.2 的 `mui/zh_CN/` 路径一致：

```
# OUTPUT: office6/addons/模块/mui/zh_CN/icons_svg.data
/office6/addons/模块/mui/zh_CN/icons_svg.data => /office6/addons/模块/mui/zh_CN/
```

**[规则] FL-2.4 [WARNING]** Mac 图标 filelist 须使用 `Contents/Resources/` 前缀。

```
Contents/Resources/office6/addons/模块/mui/zh_CN/icons_svg.data
```

**[规则] FL-2.5 [WARNING]** 须检查图标 qrc 的 CMakeLists 平台分支 OUTPUT 差异。

同一图标 qrc 可能在 `if(APPLE)` / `if(WIN32)` / `if(LINUX)` 分支中使用不同 `OUTPUT`（如 Mac 用 `office6/addons/模块/mui/`，Win/Linux 用 `office6/mui/`）。审查 diff 时须逐平台核对 OUTPUT 与 filelist 是否匹配。

**[规则] FL-2.6 [SUGGESTION]** 模块 filelist 通配符已覆盖时不必逐文件添加图标。

模块 filelist 使用 `模块名/*` 根级通配符时，新图标产物自动覆盖；若模块采用逐文件列出方式，新增的 `icons_svg.data` 须显式添加 filelist 条目。

## 5. kuip 国际化规则

审查 diff 中 `.kuip` 相关改动，包括：CMakeLists 中 `wps_add_resources` 资源接入方式（未按路径接入对应 formatter/checker 将导致**编译失败**），以及快捷键配置的多语言键盘布局适配性。

### 5.1 skins 路径下的 kuip

**[规则] KUIP-1.1** `skins/` 路径下的 kuip 须接入 `skinformatter`，或同时接入 `xmlchecker` 与 `xmlformatter`。

以下两种写法均合法，任选其一：

```cmake
# 方式 A：仅 skinformatter
wps_add_resources(
    SETUP_COMMAND skinformatter
    "skins/2019pcz/common_common.kuip"
)

# 方式 B：xmlchecker + xmlformatter
wps_add_resources(
    VERIFY_COMMAND xmlchecker
    SETUP_COMMAND xmlformatter
    "skins/2019pcz/common_common.kuip"
)
```

**[规则] KUIP-1.2** `skins/` 路径下的 kuip **禁止**仅接入 `xmlformatter` 而不接入 `skinformatter` 或 `xmlchecker`；也**禁止**完全缺少 formatter/checker 接入。

### 5.2 非 skins 路径下的 kuip

**[规则] KUIP-2.1** 非 `skins/` 路径下的 kuip 须同时接入 `xmlchecker` 与 `xmlformatter`。

```cmake
# 正确：非 skins 路径
wps_add_resources(
    VERIFY_COMMAND xmlchecker
    SETUP_COMMAND xmlformatter
    res/commands/pdf_standalone/classics/Full_Screen.kuip
)
```

**[规则] KUIP-2.2** 非 `skins/` 路径下的 kuip **禁止**使用 `skinformatter`；**禁止**缺少 `xmlchecker` 或 `xmlformatter` 任一接入。

### 5.3 快捷键与多语言键盘布局

不同键盘布局（法语 AZERTY、德语 QWERTZ、阿拉伯语等）下，**数字键与标点符号键的物理位置**与美式 QWERTY 不一致；字母键、功能键 F1–F12、导航键（Esc、Home、方向键等）在各布局间相对更稳定。`kblayout` 布局映射的合法性由编译期 `xmlchecker`（`check_kuip_kblayout_shortcuts`）门禁校验，**禁止**在代码审查中重复输出 KUIP-3.2 / KUIP-3.3 类意见。

审查 diff 中无 `kblayout` 的 `<shortcut key="...">` 时，对**新增整行**或**修改行中 `key` 改为数字/符号末键**的情形识别末键类型并评估布局风险。仅上述情形输出意见；仅改其他属性、删除行**禁止**报告。

#### 5.3.1 审查范围

**[规则] KUIP-3.0** 本节**仅**审查无 `kblayout` 的 `<shortcut key="...">` 的 `key` 属性（KUIP-3.1）。**仅** `<shortcuts>` 块内默认快捷键绑定；**不涉及** `shortcutHint`、`customAttribute`、`kblayout` 布局映射合规（后者由 `xmlchecker` 编译门禁覆盖，审查时**禁止**重复报告）。

| diff 情形 | 是否输出 KUIP-3.1 |
|-----------|-------------------|
| **新增**无 `kblayout` 的 `<shortcut>` 整行，且 `key` 末键为数字/符号 | 是 |
| **修改**已有 `<shortcut>` 行，且 diff 中 `key` 值变为数字/符号末键 | 是 |
| **修改**已有 `<shortcut>` 行，但**未改** `key`（仅改 `cmd`、`filter`、`id` 等） | **禁止** |
| **修改**已有 `<shortcut>` 行，且 `key` 改为字母/功能键/导航键 | **禁止** |
| **删除** `<shortcut>` 行 | **禁止** |
| 改动 Command 的 `shortcutHint` / `customAttribute` | **禁止** |

#### 5.3.2 数字/符号末键须 WARNING

**[规则] KUIP-3.1 [WARNING]** 下列无 `kblayout` 的 `<shortcut key="...">` 若 `key` **末键**为数字或符号，须报 WARNING，并说明多语言键盘布局下物理键位可能不一致，建议改用更通用的快捷键：

1. diff **新增**的 `<shortcut>` 整行
2. diff **修改**的 `<shortcut>` 行，且相对删除侧（`-` 行）**变更了** `key` 属性，且新 `key` 末键为数字或符号

**审查范围（严格）**：仅无 `kblayout` 的 `<shortcut>` 的 `key` 属性。`shortcutHint`、`customAttribute`、Command 上的 `*_layout_key` **禁止**纳入 KUIP-3.1。diff 修改 `<shortcut>` 行但**未改** `key`（仅改 `cmd`、`filter`、`id` 等）时**禁止**报告。

**豁免（禁止报告 KUIP-3.1）**：

**[规则] KUIP-3.1a** `<shortcut>` 行带 `kblayout` 属性时**禁止**输出 KUIP-3.1 WARNING，因其已是针对特定键盘布局的映射配置：

```xml
<!-- 禁止报告：法语布局专属映射 -->
<shortcut key="Alt+Ctrl+)" kblayout="fr" cmd="GrowFont"/>
```

**末键判定**：取 `key` 属性值最后一个 `+` 之后的 token（与 `xmlchecker._is_character_or_digit_key` 一致）。trim 后满足以下任一即命中：

1. **数字键**：`0`–`9`
2. **符号键**：与 `xmlchecker._KBLAYOUT_SYMBOL_KEYS` 一致，含 `'`、`*`、`+`、`,`、`-`、`.`、`/`、`;`、`=`、`[`、`\`、]`、`(`、`)`、`【`、`】`、`，`、`。` 等

```xml
<!-- WARNING：diff 新增，默认键末键为数字 -->
<shortcut key="Alt+Shift+9" cmd="ShowLevelOnOutlining_9"/>

<!-- WARNING：diff 新增，默认键末键为符号 -->
<shortcut key="Ctrl+=" cmd="Subscript"/>

<!-- WARNING：diff 修改 key（- Ctrl+B → + Ctrl+=） -->
- <shortcut key="Ctrl+B" cmd="Bold"/>
+ <shortcut key="Ctrl+=" cmd="Bold"/>

<!-- 禁止报告：diff 仅改 cmd/filter，key 未变 -->
- <shortcut key="Ctrl+B" cmd="Bold"/>
+ <shortcut key="Ctrl+B" cmd="Bold2"/>

<!-- 禁止报告：diff 将 key 改为字母/功能键（改进） -->
- <shortcut key="Ctrl+=" cmd="Subscript"/>
+ <shortcut key="Ctrl+B" cmd="Subscript"/>

<!-- 禁止报告：Command 展示用 shortcutHint -->
<KxValueCommand shortcutHint="Alt+Shift+3" .../>
```

**建议替代（优先选用）**：

| 类别 | 示例 | 说明 |
|------|------|------|
| 字母键 | `Ctrl+B`、`Alt+Shift+A` | 各拉丁布局字母区相对一致；非拉丁布局仍可能需 `kblayout` |
| 功能键 | `F1`–`F12`、`Alt+F11` | 物理位置固定 |
| 导航/编辑键 | `Esc`、`Home`、`End`、`Left`/`Right`/`Up`/`Down`、`PageUp`/`PageDown`、`Insert`、`Delete`、`Backspace`、`Tab`、`Space`、`Return`/`Enter` | 方向键与系统级导航键 |

```xml
<!-- 更稳妥的 <shortcut> 默认键：字母或功能键 -->
<shortcut key="Alt+F11" cmd="DevelopEditor"/>
<shortcut key="Ctrl+B" cmd="Bold"/>
<shortcut key="Shift+Alt+Left" cmd="PromoteOnOutlining"/>
```

**审查要点**：

1. `Meta+` / `Ctrl+` 等平台修饰符前缀不影响末键判定；`filter="platform=darwin"` 等同平台变体分别审查 diff 中新增行或 `key` 变更后的新值。
2. 修改行须对比 diff 的 `-` / `+` 两侧 `key` 属性：仅当 `key` 实际变更且新值末键为数字/符号时报告；`-` 行与新值相同则**禁止**报告（属未改 `key`）。
3. 命中 KUIP-3.1 时，修复建议中可提示评估是否改为字母/功能键/导航键；若业务必须使用数字/符号键，由开发者按布局需求配置 `kblayout`（合规性由 `xmlchecker` 编译门禁保障，审查**禁止**重复校验）。
4. 新 `key` 为字母/功能键/导航键时（含新增或修改改进），**禁止**报告。

## 6. 域名硬编码审查规则

国际版不得硬编码访问国内域名，须满足合规要求。主干已启用硬编码门禁作为合入卡点；审查 diff 时按本节范围与分级输出意见。

### 6.1 检查范围

**[规则] DM-0.1** 仅审查指定 bundle 内 C/C++/ObjC 源码的新增与修改行。

| 维度 | 范围 |
|------|------|
| 仓库 | WPS 代码仓库 |
| 目标 bundle | `api_bundle`、`core_bundle`、`foundation_bundle`、`io_bundle`、`misc_bundle`、`plugin_bundle`、`resource_bundle`、`shell_bundle` |
| 排除路径 | `test_bundle`、`toolchain`、`thirdparty_supervisor` |
| 文件类型 | `.h`、`.c`、`.cpp`、`.m`、`.mm` |
| 改动类型 | 仅 diff 中**新增**与**修改**的代码行；**删除**的代码不审查、不报告 |

diff 文件路径不在上述 bundle 范围内，或文件扩展名不在上述类型内，**禁止**输出域名硬编码相关意见。

### 6.2 门禁规则

**[规则] DM-1.1 [CRITICAL]** 禁止新增或修改 WPS 自有域名（预置域名）硬编码。

**预置域名**指主干硬编码门禁（`check_domainurl.py`，与 krepo-ng CR base-check 一致）维护的 **WPS 自有域名清单**，来源为：

1. **静态清单**：门禁配置中的固定域名（如 `wps.cn`、`kdocs.cn`、`kingsoft.com`、`wps365.com` 等 WPS/金山体系域名，当前约 38 个）
2. **动态清单**：`core_bundle/framework/ksolite/kdomainmgr/res/*.cfg` 中注册的域名

diff 新增/修改行中出现上述清单内域名的**字面量硬编码**（字符串或 URL 中的域名部分），且**未**命中 §6.2 白名单降级规则时，须报 **CRITICAL**，与门禁 ERROR 级别等效，阻断合入。

```cpp
// 错误：WPS 自有域名直接硬编码，未走 DomainMgr / getLocalDomainUrl
QString url = "https://account.wps.cn/api/user";

// 正确：通过域名服务动态获取
QString url = kcoreApp->getDomainMgr()->getDomainUrl("account");
```

与 [references/wps-redlines.md](wps-redlines.md) 红线 R6.3（禁止 URL 地址硬编码）一致；WPS 自有域名属于国际版合规的**最高优先级**卡点。

**[规则] DM-2.1 [WARNING]** 非 WPS 自有域名硬编码须警告。

diff 新增/修改行中出现**不在** WPS 自有域名清单内的字面量硬编码（含任意公网 `https://` URL、第三方域名等），须报 WARNING，并建议改为配置、`getLocalDomainUrl` 或 auth 等动态获取方式。

**[规则] DM-2.2 [SUGGESTION]** `wps.cn` / `wps365.com` 根域名且前后为双引号时降低报告等级。

当 DM-2.1 命中且硬编码内容为 `"wps.cn"` 或 `"wps365.com"`（前后均为双引号的字符串字面量）时，**降低一级**报告等级：由 WARNING 降为 SUGGESTION。仍须在问题详情中说明存在硬编码，但不得按 WARNING/CRITICAL 阻断合入。

**[规则] DM-2.3 [WARNING]** 请求头 `Origin` 硬编码设置须警告。

diff 新增/修改行中对 HTTP 请求头 `Origin` 进行硬编码赋值或设置（含字面量域名、固定 URL），须报 WARNING，并建议改为按区域/环境动态构造。

### 6.3 提示项

以下情形报 SUGGESTION，供人工确认，**不得**升格为 CRITICAL 或 WARNING，除非同时命中 §6.2 禁止/警告规则。

**[规则] DM-3.1 [SUGGESTION]** `getLocalDomainUrl` 接口调用。

diff 新增/修改行调用 `getLocalDomainUrl` 时，提示审查调用上下文是否正确（参数、返回值用途、是否仍拼接国内域名等），确认无合规风险。

**[规则] DM-3.2 [SUGGESTION]** 其他明确需要硬编码域名的场景。

diff 能证明属于产品/协议明确要求的硬编码域名场景（如第三方固定 endpoint、证书固定域名等，且有注释或文档依据）时，报 SUGGESTION 提示人工确认必要性，**禁止**在无证据时推断为合法例外。

## 7. RTL 控件绘制适配

自定义控件 / QStyle / Delegate 的手绘逻辑须支持 RTL（阿拉伯语、希伯来语等从右到左布局）。使用 `KRTLHelper`（`#include <public_header/kliteui/krtlhelper.h>`）在**绘制前**镜像几何对象，**禁止**重写整套 LTR 布局公式。

审查 diff 涉及 `paintEvent`、`paint`、`drawControl`、`drawPrimitive`、`QStyledItemDelegate::paint` 等手绘代码时，须追踪完整绘制链（含 QStyle 委托的 drawer 实现），并区分 §7.3 豁免场景。

### 7.1 适用范围

**[规则] RTL-0.1** 本节适用于 diff 中新增或修改的手绘代码。

| 场景 | 说明 |
|------|------|
| 手绘入口 | `QWidget::paintEvent`、`QStyle`/`QProxyStyle::drawControl`/`drawPrimitive`、`QStyledItemDelegate::paint` 等 |
| 几何对象 | `QRect`/`QRectF`、`QPoint`/`QPointF`、`QLine`/`QLineF`、`QMargins` 传入 `QPainter`、`QIcon::paint`、`KDrawHelpFunc::draw*` |
| 布局阶段 | 仍按 LTR 习惯计算子区域（`adjust`、`move`、`setLeft` 等）；RTL 镜像仅在**调用 QPainter 前**对「原子绘制单元」相对**父参考 rect**（多为 `option->rect`）执行 |
| 绘制链追踪 | `paintEvent` 委托 `style()->drawControl(CE_*/CC_*)` 时，须继续读取 KWPSStyle 各 variant（2012/2013/2016/2018）中对应 drawer，直至实际 `QPainter` 调用；**禁止**假设「委托 QStyle = 无需审查」 |

diff 仅改键盘事件（`keyPressEvent` 等键位映射）而无手绘变更时，**禁止**输出 RTL 绘制相关意见。

### 7.2 KRTLHelper 使用要求

**[规则] RTL-1.1** diff 新增/修改的手绘调用中，传入 `QPainter`/`QIcon::paint` 的几何对象须经 `KRTLHelper` 变换。

须报 CRITICAL 的典型遗漏：`p->drawRect(rc)`、`drawText`、`drawPixmap`、`QIcon::paint(&p, rc, ...)` 等直接使用 LTR 逻辑坐标且未紧邻 `toVisual*`/`makeVisual*` 变换。

```cpp
// 错误：LTR 坐标直接绘制
p->drawText(rcText, flags, text);

// 正确：绘制前镜像（LTR 时 toVisualRect 原样返回）
p->drawText(KRTLHelper::toVisualRect(option->rect, rcText), flags, text);
```

**[规则] RTL-1.2** RTL 适配须采用「布局不变、绘制前镜像」，**禁止**为 RTL 重写全部 `setLeft`/`textLeft` 分支。

**[规则] RTL-1.3 [WARNING]** **禁止**用 `if (isRightToLeft())` 包裹 `KRTLHelper::toVisual*`/`makeVisual*`。

`KRTLHelper` 接口接受 `direction` 参数（默认 `KRTLHelper::layoutDirection()`），LTR 时安全返回原几何。**例外**：交换自定义方向枚举（如 `TopLeftCorner` ↔ `TopRightCorner`）且 `KRTLHelper` 无法处理时，须在问题详情中给出上游追溯证据。

**[规则] RTL-1.4 [WARNING]** 修改 `.cpp`/`.h` 时须保持与原文件一致的 **UTF-8 BOM** 与 **CRLF** 行尾（见 SKILL.md「其他特性」）。

### 7.3 禁止双重镜像

以下情形须报 **CRITICAL**：

**[规则] RTL-2.1** 对上游已 RTL 镜像的变量再次 `toVisual*`/`makeVisual*`。

审查前须向上追溯 `arg.rect`、`context.layout.iconPos`、`option->fileButton_conner` 等来源；若 `calcLayout`/布局函数已含 `if (direction == Qt::RightToLeft)`、`if (m_layout & stRTL)` 或 `QStyle::visualRect`，**禁止**在绘制函数再次镜像。

**[规则] RTL-2.2** 子类重复处理父类/样式引擎已镜像的 margin/padding。

若基类（如 `KDesignStyle::initLayoutInfo`、`KDAbstractDrawer::translateLayout`）或父控件已对 layout rect 做 RTL 处理，子类再写 `if (isRightToLeft()) setLeft else setRight` 会导致双重镜像。

**[规则] RTL-2.3** 对 `event->pos()` 做 `toVisualPoint` 后传入 `QStyle::hitTestComplexControl`。

`QStyle` 已按 `QStyleOption` 方向处理 hit test；镜像鼠标坐标会导致 RTL 下 hit test 失效。

**[规则] RTL-2.4** 在 `QPixmap` 内部绘制阶段应用 RTL 变换。

绘制到 `QPixmap` 使用 pixmap 本地坐标系 `(0,0)`，**禁止**对 `pixPainter` 的几何做镜像；仅在最终 `p->drawPixmap(widgetRect, pix, ...)` 时对 widget 侧 rect 做 `KRTLHelper` 变换。

**[规则] RTL-2.5** 对 `QPainter` 使用全局 `scale(-1, 1)` 等变换替代 `KRTLHelper` 几何镜像（Mode D 局部 `makeVisualPainter` + `save`/`restore` 除外）。

### 7.4 豁免场景（禁止误报）

**[规则] RTL-3.1** 以下情形**禁止**要求补充 KRTLHelper 或报告 RTL 缺陷：

| 豁免 | 说明 |
|------|------|
| 整控件背景 | rect 等于 `option->rect`/`widget->rect()`，水平镜像后不变 |
| 对称/居中元素 | `Qt::AlignCenter`、`moveCenter` 等，镜像无视觉效果；仅含单个居中图标的按钮**禁止**翻转 icon rect |
| 已有 RTL 逻辑 | 代码已检查 `option->direction == Qt::RightToLeft` 或使用 `QStyle::visualRect` |
| 基类已处理 | drawer 基类（如 `KWpsStyleKwToolButton`）已用 `makeVisualPainter`/`toVisualRect` |
| 固定方向元素 | 品牌 Logo、协议规定方向的箭头等明确不应镜像的元素 |
| 键盘映射 | 仅涉及 `Qt::Key_Left`/`Key_Right` 交换，无手绘变更 |

**[规则] RTL-3.2 [WARNING]** 声称「无需 RTL 修改」时，须在问题详情或审查结论中给出**绘制链追溯**证据（含跳过的 CE/CC drawer 及原因），**禁止**无证据推断。

### 7.5 KRTLHelper API 参考

审查命中 RTL-1.1 时，修复建议须引用下表。`parentRect` 始终为**第一参数**；`dir` 可省略（默认 `KRTLHelper::layoutDirection()`）。

| 类型 | 返回副本 | 原地修改 |
|------|----------|----------|
| `QRect` | `toVisualRect(parent, rect, dir)` | `makeVisualRect(parent, rect, dir)` |
| `QRectF` | `toVisualRectF` | `makeVisualRectF` |
| `QPoint` | `toVisualPoint` | `makeVisualPoint` |
| `QPointF` | `toVisualPointF` | `makeVisualPointF` |
| `QLine` | `toVisualLine` | `makeVisualLine` |
| `QLineF` | `toVisualLineF` | `makeVisualLineF` |
| `QMargins` | `toVisualMargins(margins, dir)` | `makeVisualMargins(margins, dir)` |
| `Qt::Alignment` | `toVisualAlignment(alignment, dir)` | — |
| `QPainter` | — | `makeVisualPainter(parent, painter, dir)` |

### 7.6 变换模式（修复建议）

| 模式 | 适用 | 要点 |
|------|------|------|
| A 单 draw + 临时 rect | 单次绘制 | `QRect tmp = rc; KRTLHelper::makeVisualRect(option->rect, tmp);` 再绘制 |
| B 内联 toVisualRect | 单次绘制 | `p->drawText(KRTLHelper::toVisualRect(option->rect, rcText), ...)` |
| C 嵌套局部父 rect | 子块多步 adjust | 以该块**首个区域**为 boundingRect 做相对镜像 |
| D 局部 painter 镜像 | 带 `roundFlags` 等方向性 Path | `save(); makeVisualPainter(subRect, p); drawPath; restore()` |
| E 分隔线重算 | 上游 rect 已翻转 | 按翻转后几何重算 `QLine` 端点，而非盲 flip |
| F 输入输出镜像 | 复杂 popup/tooltip 定位 | 镜像输入点 → 跑原 LTR 逻辑 → 镜像输出并交换方向标志 |
| G margins | `setTextMargins` 等 | `setTextMargins(KRTLHelper::toVisualMargins(QMargins(l,t,r,b), dir))`；native 控件且父类未处理时适用 |
| H QPixmap 两阶段 | 先画 pixmap 再贴图 | Stage1 pixmap 内不镜像；Stage2 `drawPixmap` 前对 widget 侧 rect 镜像 |

## 8. 翻译审查规范（.ts）

diff 涉及 `.ts` 文件时，须按本节做翻译标签合规审查（与 krepo-ng CR 在线门禁一致）：

- **核心语言**（仅 `zh_CN`、`en_US`、`ja_JP`）：禁止机翻标签 **且** 禁止未翻译标签 → TS-1.1、TS-2.1
- **BC 级语言**（除上述三者外的所有 locale，含 `zh_TW`、`zh_HK`、`de_DE` 等）：禁止未翻译标签 → TS-2.1

命中上述规则须报 **CRITICAL**（禁止合入）。问题详情须含：**违规条款**、**locale**、**标签类型**（机翻 / 未翻译）、所在 `<message>` 的 **`<source>` 文本**。

### 8.1 检查范围

**[规则] TS-0.1** 仅审查 diff 中**新增或修改**的 `.ts` 内容；**删除**机翻/未翻译标签的修复性改动**禁止**报告。核心语言范围**禁止**自行扩展。

| 维度 | 范围 |
|------|------|
| 文件类型 | `.ts`（Qt 翻译文件） |
| 改动类型 | diff 中新增/修改的 `<message>` 块或其内部子标签 |
| 语言判定 | 从文件路径/文件名提取 locale（如 `xxx_zh_CN.ts` → `zh_CN`，`mui/de_DE/yyy.ts` → `de_DE`；大小写不敏感、精确匹配） |
| 核心语言 | 仅 `zh_CN`（简中）、`en_US`（英文）、`ja_JP`（日语）→ TS-1.1（禁止机翻）、TS-2.1（禁止未翻译） |
| BC 级语言 | 除上述三者外的所有 locale（如 `zh_TW`、`zh_HK`、`de_DE`、`fr_FR`、`ru_RU` 等）→ TS-2.1（禁止未翻译） |

### 8.2 机翻标签（核心语言）

**[规则] TS-1.1 [CRITICAL]** 核心语言 `.ts` 的 diff **禁止**新增或保留机翻标签。

diff 新增/修改行在 `<message>` 内出现以下机翻标识时，须报 CRITICAL，禁止合入：

```xml
<!-- 机翻标识（精确匹配） -->
<translatorcomment>machine translate</translatorcomment>
```

```xml
<!-- 示例：核心语言（如 en_US）禁止出现机翻标签 -->
<message>
    <source>Multiple pictures exist</source>
    <translatorcomment>machine translate</translatorcomment>
    <translation>Multiple pictures exist</translation>
</message>
```

判定要点：

1. 机翻标签须出现在 diff **新增或修改**的 `<message>` 块内（含整块新增 message，或向已有 message 插入/保留 `<translatorcomment>`）
2. `<translatorcomment>` 文本须为 **`machine translate`**（与 krepo-ng / 机翻工具链一致，**禁止**自行扩展同义字符串）
3. 复数条目（`numerus="yes"`）中，机翻标签位于 `<source>` 之后、`<translation>` 之前，规则相同
4. diff **删除** `<translatorcomment>machine translate</translatorcomment>` 视为合规修复，**禁止**报告

### 8.3 未翻译标签

**[规则] TS-2.1 [CRITICAL]** `.ts` 的 diff **禁止**新增或保留未翻译标签（核心语言与 BC 级语言均适用）。

diff 新增/修改行在 `<message>` 内出现以下未翻译标识时，须报 CRITICAL，禁止合入：

```xml
<!-- 未翻译标识 -->
<translation type="unfinished"></translation>
```

```xml
<!-- 示例：BC 级语言（如 de_DE）禁止 unfinished -->
<message>
    <source>Please enter</source>
    <translation type="unfinished"></translation>
</message>
```

```xml
<!-- 示例：核心语言（如 zh_CN）同样禁止 unfinished -->
<message>
    <source>Please enter</source>
    <translation type="unfinished"></translation>
</message>
```

判定要点：

1. `<translation>` 标签含 **`type="unfinished"`** 属性即视为未翻译（含空内容或非空内容）
2. 复数条目 `<translation type="unfinished">` 内 `<numerusform>` 为空或全空，同样命中
3. diff 将 `type="unfinished"` **移除**且填入有效译文，视为合规修复，**禁止**报告

### 8.4 禁止手改 .ts message

**[规则] TS-3.1 [CRITICAL]** **禁止**在 `.ts` 中手动增删 `<message>`（含手工粘贴 source、手工删条目、手工改 context 名）。

`.ts` 由 lupdate / 项目 `update_ts.py` 从源码与 `.ui` 提取生成。diff 中出现与源码 `tr`/`kCachedTr`/`qtTrId`/`translate`/`QT_*_NOOP` 标记无关的 message 增删时，须报 CRITICAL，并建议：改源码标记后跑提取脚本，再提交脚本产物。

**[规则] TS-3.2 [WARNING]** 插件 diff 增删改了 `tr`/`translate` 等源串，但同变更未更新对应 `.ts`（或无可证明的提取脚本产物）时，须报 WARNING（插件宜在 `mui` 下跑 `update_ts.py`；非插件依赖 tscheck）。

**豁免（禁止报告）**：

| 豁免 | 说明 |
|------|------|
| 脚本产物 | 同 diff 含 `update_ts`/`lupdate` 相关脚本或可证明为脚本批量更新的多 locale 同步改动 |
| 译文填写 | 仅改 `<translation>` 内容、移除 `unfinished`/机翻标签（§8.2 / §8.3 合规修复） |
| numerus 配套 | 与 §3 numerus 改造配套、且 source 与 C++/`.ui` 一致的条目调整 |

## 9. 翻译标记与源串规范

审查 diff 中涉及用户可见文案、`.qm` 加载、`.ui` `translatable` 的新增/修改行时，须按本节检查。与 §3（numerus）、§8（`.ts` 标签）互补：本节管**如何标记与加载**，§3/§8 管复数与译文标签合规。

### 9.1 基本禁令

**[规则] TR-1.1 [CRITICAL]** **禁止**使用中文（或其它目标语言）作为 `tr` / `kCachedTr` / `qtTrId` / `QCoreApplication::translate` / `QT_*_NOOP` 的源串。

源串须为英文（或既有工程约定的中性英文 key），由 `.ts` 提供各语言译文。diff 新增/修改行出现中文源串时须报 CRITICAL。

```cpp
// 错误：中文源串
qDebug() << QObject::tr("打开失败");
setText(tr("打开失败"));

// 正确：英文源串 + 翻译
qDebug("open failed");  // 调试日志通常无需 tr，见 TR-1.3
setText(tr("Open failed"));
```

**[规则] TR-1.2 [CRITICAL]** **禁止**直接使用 `QObject::tr(...)`。

- `QObject` 子类内：使用成员 `tr(...)`（推荐，见 §9.2）
- 非 `QObject` 子类但依赖 Qt：使用 `QCoreApplication::translate(...)` 或 `krt::kCachedTr`（按场景选型）
- 内核/无 QObject：使用 `krt::kCachedTr`（见 §9.2）

```cpp
// 错误
timeStr = QString("%1 %2").arg(QObject::tr("Today")).arg(...);

// 正确（QObject 子类内）
timeStr = tr("Today %1").arg(...);  // 整句翻译，见 TR-2.1
```

**[规则] TR-1.3 [CRITICAL]** **禁止**对不应翻译的内容随意加 `tr` / `QObject::tr`。

典型误用（须报 CRITICAL）：

| 场景 | 说明 |
|------|------|
| 调试日志 | `qDebug() << tr("...")` / `QObject::tr("打开失败")` 等仅开发可见输出 |
| 协议/内部 key | 配置键、枚举名、IPC 字段名、文件格式魔数等 |
| 已是译文结果 | 对已翻译字符串再次 `tr` |
| 纯数字/格式占位 | `"01"`、`"yyyy"` 等无语言学意义的字面量（`.ui` 见 TR-3.1） |

```cpp
// 代码来源：office/newchart/src/datasource/rpc/kctdatasourcerpcproxy.cpp
// 错误：调试失败信息不应 tr
if (!tempFile.open(QIODevice::WriteOnly|QIODevice::Text))
{
    qDebug() << QObject::tr("打开失败");
}
```

### 9.2 提取翻译 API 选型

**[规则] TR-1.4** 新增/修改用户可见文案时，须按下表选型标记；用错 API 类别须报 CRITICAL。

| API | 适用场景 | 放置/约定 |
|-----|----------|-----------|
| `tr(...)` | `QObject` 子类中标记待翻译串（**推荐**） | 类内成员 `tr`，源串英文 |
| `krt::kCachedTr` | 内核翻译、不依赖 `QObject` | 文案经头文件宏转换，放在 `Coding/include/kso/l10n`，使用 `krt::kCachedTr` |
| `qtTrId` | `kui`/`kuip` 中 command 的 tips | tips 放在 `shell2/include/tips`，**id 禁止重复** |
| `QCoreApplication::translate` | 依赖 Qt 但**非** `QObject` 子类 | 显式 context + source |
| `QT_TR_NOOP` / `QT_TRANSLATE_NOOP` | 源串来自配置（如 cfg），或 `tr` 需传递变量/延迟翻译 | 标记处提取，使用处再 `tr`/`translate` |

```cpp
// QObject 子类：tr
setWindowTitle(tr("Document Properties"));

// 内核：kCachedTr（头文件在 Coding/include/kso/l10n）
text = krt::kCachedTr("SomeKernelMessage");

// kuip tips：qtTrId（id 全局唯一）
tip = qtTrId("tip_xxx_unique_id");

// 非 QObject：translate
text = QCoreApplication::translate("MyContext", "Open failed");

// 配置/延迟：NOOP 标记，使用处再翻译
static const char *msg = QT_TR_NOOP("Open failed");
// ...
tr(msg);
```

**[规则] TR-1.5 [WARNING]** `qtTrId` 的 id 在工程内须唯一。diff 新增与已有 tips id 重复时须报 WARNING（能证明重复时；仅凭命名风格猜测**禁止**报告）。

### 9.3 禁止拼接翻译串

**[规则] TR-2.1 [CRITICAL]** **禁止**拼接翻译串。多语语序/词形无法在拼接后正确翻译。

禁止形态包括但不限于：

| 禁止写法 | 说明 |
|----------|------|
| `tr("...") + tr("...")` | 两段独立翻译后拼接 |
| `QString("%1 %2").arg(tr("Today")).arg(time)` | 把已翻译片段当零件拼句 |
| `tr("%1year%2month%3day").arg(y).arg(m).arg(d)` | 伪占位、无空格/语序灵活性，多语无法译 |
| `tr("...%1...").arg(tr("..."))` | 内层 tr 结果塞入外层占位（与 §3 骨架句合法模式区分，见下） |

```cpp
// 代码来源：shell2/photo/app/viewer/pvtipwidget.cpp
// 错误：拼接式源串，多语无法翻译
QString timeStr = tr("%1year%2month%3day")
    .arg(currentDate.year())
    .arg(currentDate.month())
    .arg(currentDate.day());

// 代码来源：shell2/kcomctl/src/rainbowwidget/krbrecentfilepage.cpp
// 错误：零件拼接
timeStr = QString("%1 %2").arg(QObject::tr("Today")).arg(targetTime.toStringEx("hh:mm"));
timeStr = QString("%1 %2").arg(QObject::tr("Yesterday")).arg(targetTime.toStringEx("hh:mm"));

// 正确方向：整句翻译 + 占位符（语序由译文调整）
timeStr = tr("Today %1").arg(targetTime.toStringEx("hh:mm"));
timeStr = tr("%1-%2-%3")  // 或使用 krt::l10n::toString(date, ...) 做本地化日期
    .arg(year).arg(month).arg(day);
```

**与 §3 骨架句的边界**：§3.4 允许多复数场景使用「骨架句 + `tr("%n xxx", ..., n)` 子翻译」的 `.arg(tr(...))`。该模式**仅**在 numerus 多数量词且遵守 PL-* 时合法；日常日期/「今天+时间」等**禁止**套用零件拼接。

**[规则] TR-2.2 [WARNING]** `tr` 源串含 `%1`/`%2` 时，须确认多语可调序、可省略；避免把另一段需翻译文本经 `.arg(tr(...))` 塞入（非 §3 合法骨架）。源串设计不便翻译时须报 WARNING。

### 9.4 `.ui` 中不需翻译的 text

**[规则] TR-3.1 [CRITICAL]** `.ui` 中**不需要翻译**的 `text`（纯数字、日期格式占位、固定符号等）须去掉 `translatable`（设为 `false` 或按 Qt Designer 约定关闭），否则 lupdate 会生成无意义 message。

```xml
<!-- 来源问题：shell2/mui/de_DE/ts/kxshare.ts ← kxshare/src/dialog/kxdocumentidcalcdlg.ui -->
<!-- 错误：无意义 message 进入 ts -->
<message>
    <source>01</source>
    <translation>01</translation>
</message>
<message>
    <source>yyyy</source>
    <translation>yyyy</translation>
</message>
```

diff 新增/修改 `.ui` 仍对 `"01"`/`"02"`/`"yyyy"` 等保持默认可翻译，或 diff 的 `.ts` 因此新增此类 message 时，须报 CRITICAL，并建议在 `.ui` 关闭 translatable 后重新提取。

### 9.5 `.qm` 加载与 fallback

**[规则] TR-4.1 [CRITICAL]** 加载 `.qm` **禁止**写死单一语言路径；须通过 `krt::i18n::uiLanguages()`（或等价 fallback 列表）按列表安装翻译器，**禁止**用 `languages()` / `language()` 充当界面语言。可参考 `KAppTranslators::setup`（`krt/kapptranslators.cpp`）：取 `uiLanguages()`，从后往前 `installTranslator`，以支持 fallback。

```cpp
// 代码来源：shell2/photo/app/pub/global.cpp
// 错误：写死语言，未走 krt::i18n
char* photo_lang = "zh_CN";
...
s_langPath = KFileUtils::getModuleDirPath() + QDir::separator() + "mui"
    + QDir::separator() + photo_lang;

// 正确方向（示意，对齐 KAppTranslators::setup）
QStringList languages = krt::i18n::uiLanguages();
for (int i = languages.count() - 1; i >= 0; --i) {
    const QString& lng = languages.at(i);
    // 按 lng 解析 mui 目录并 append/install qm
}
```

### 9.6 审查建议汇总（SUGGESTION）

**[规则] TR-5.1 [SUGGESTION]** 以下改进在 diff 相关时可作为 SUGGESTION 提示，**不得**单独升格为 CRITICAL（除非同时命中 TR-1～TR-4 禁止项）：

1. 统一 `uiLanguage` 取界面语言、`uiLanguages` 加载 qm；完善 krtlite 取语言
2. 增删改 `tr` 源串后及时跑脚本更新 `.ts`（插件尤其重要，见 TS-3.2；非插件依赖 tscheck）
3. 插件 CMake 增加 pre-build `update_ts` 与全语言 `lrelease` 宏
4. 设计 `tr` 源串时考虑多语可译性，尤其含 `%1`/`%2` 时避免 `tr("...%1...").arg(tr("..."))`
5. 禁止 `tr("...")+tr("...")` 等拼接（与 TR-2.1 一致，已命中则报 CRITICAL 而非本条）
