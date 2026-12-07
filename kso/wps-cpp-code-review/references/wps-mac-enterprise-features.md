# Mac 专业版入口审查规范

本文件为 SKILL.md 中[专业版入口]·[Mac专业版入口]提供可引用审查条款。产品名统一称 **专业版**；**仅 Mac 专业版俗称 Mac 企业版**，下文写专业版。覆盖 Mac **国内专业版**（cfg 路径仍为 `enterprise/cn_mac.cfg`）入口显隐：cfg 合并链、kuip `idKey`、`filter`/`support`、专业版 filelist、applist、menubar。

条款按 **当前主干**（`shell_bundle` / `resource_bundle` / `plugin_bundle`）核对。历史 patch 里的 key 名、kuip `platform=mac`、`OldSpeaker` 必显等已过时，**以本文件示范为准**。

[详细规则]中 **ME-C\*** 为 [CRITICAL]；**ME-W\*** 为 [WARNING]。

本项审查 **cfg / kuip / kui / filelist / applist** 以及 `krt::kcmc::support` / `filter`。不得因「非 C++」跳过。

## 触发范围

仅当 diff 或已读取的最小必要上下文出现以下内容时检查：

- `shell2/auth/cfgs/**`（尤其 `enterprise/cn_mac.cfg`、`enterprise/cn.cfg`、`default.cfg`、`common/cn.cfg`、`common/cn_mac.cfg`、`unified/**`）
- `**/*.kuip`、`**/*.kui` 中的 `idKey`、`filter=`、命令显隐
- `shell_bundle/tools/mac/installerbuild/tools/filelist/version_enterprise_cn/filelist.txt`
- `plugin_bundle/shell2/plugincfg/data_cfg/kapplist/applist.xml`
- `shell2/auth/enterprise/CMakeLists.txt` 的 `wps_get_l10n_config_files`
- C++ 中 `krt::kcmc::support(` / `krt::kcmc::filter(`、menubar `QAction::NoRole`

未触及则禁止输出本文件条款；覆盖清单记「无发现」。

## 最小必要上下文

对每个 **Mac 可见入口**，报告前必须核验：

1. `default.cfg` 是否声明该 key 及默认值
2. `enterprise/cn_mac.cfg` 的 `[default]` / `[zh_CN]` / `[en_US]` / `[zh_HK]` 最终值（当前文件四段都在）
3. 插件类：`version_enterprise_cn/filelist.txt`；applist 是否带 `support:Key=`

Mac 国内专业版 dat 链（后覆盖前，见 `auth/cfgs/CMakeLists.txt` `product_enterprise_cn_new`）：

```
default.cfg → enterprise/cn.cfg → enterprise/cn_mac.cfg
```

**不含** `common/cn.cfg`、`common/cn_mac.cfg`。国际专业版另叠加 `unified/i18n_pro.cfg` → `enterprise/i18n_cn_mac.cfg`。国内专业版改 `unified/mac/i18n_2b.cfg` **不会**进这条链。

语义：

| 字段 | 谁读 | 含义 |
|------|------|------|
| `filter:true` | kuip `idKey` / kcmc filter | **隐藏**入口 |
| `filter:false` | 同上 | **显示**入口 |
| `support` | `krt::kcmc::support("Key")`、applist `support:Key=` | 能力/加载开关，**不是** idKey 显隐 |

先看消费方再配字段：kuip `idKey` 配 `filter`；C++ `support()` / applist `support:` 配 `support`。两条路径可同时存在（如 `WppNewSlideSpecial` 主干同时写了 filter 与 support）。

kuip 平台过滤当前多用 **`platform=darwin`**（Mac+iOS）。`platform=mac` 仍出现在 applist。审查时两者都视为可能命中 Mac，不要只搜 `mac`。

## 禁止报告

- 无法指出具体 `idKey` / 文件行时，禁止写「可能漏配专业版」。
- 修复类 diff 只在 `enterprise/cn_mac.cfg` / kuip **补**过滤、未新放开入口：不报 ME-C\*。
- kuip 已 `platform!=darwin` 且无 Mac 可见路径：不报。
- 只改个人/国际版 cfg，且 grep 专业版最终值已正确：不报 ME-C2。
- `file:line` 必须在本次 diff 内；缺 cfg 标在新增入口的 kuip/cfg 行，描述里写应补的段。

## 当前主干正确形态（抄这个，不要抄历史 patch）

`enterprise/cn_mac.cfg` 现存约定：

- **全语言隐藏**：写在 `[default]`，`filter:true`（合同助手、公文校对、密文、提取表格）。
- **仅简体显示**：写在 `[zh_CN]` `filter:false`（或 `support:true`），**并且** `[en_US]` / `[zh_HK]` 显式关掉。
- **专业版应保留**：`[default]` 放开（保护 tab、新建幻灯片、截图 `ShowVipEntry`）；朗读走 **`AISpeaker_TextSpeech`**，不是 `OldSpeaker`。

# 详细规则

## ME-C 必须合入前修复

**[规则] ME-C1 [CRITICAL]** 新增或恢复 Mac 可见入口，未在 `default.cfg` 声明 key，且未在 `enterprise/cn_mac.cfg` 给出专业版显隐。

当前合同助手（应屏蔽）：

```xml
<!-- resource: commands/wps/ongmani/CT_Tools.kuip；PDF 侧 CT_Tools.kuip 同样 idKey -->
<KAppCommand id="app_kcontract_tab" appId="kcontractpanel"
    filter="platform=win32,darwin;lang=zh_CN" idKey="KcontractPanelCommand"/>
```

```ini
; enterprise/cn_mac.cfg [default]
KcontractPanelCommand = {"filter" : true}
```

仅 kuip `lang=zh_CN` **不够**（个人版/其它链仍可能露出）；专业版必须有 idKey + cfg。

**[规则] ME-C2 [CRITICAL]** 意图改 **Mac 专业版**，却只改 `common/cn.cfg` 或 `common/cn_mac.cfg`。

专业版 dat 读不到这两份。例如 `common/cn.cfg` 里 `InsertFlowMind = {"support" : true}` **不会**让 Mac 专业版加载脑图插件；专业版仍继承 `default.cfg` 的 `InsertFlowMind = {"support" : false}`。

**[规则] ME-C3 [CRITICAL]** 仅 zh_CN 该显示（或繁英必须隐藏）时，只写在 `[default]` 的 `filter:false` / `support:true`，未在 `[en_US]`/`[zh_HK]` 关掉。

`[default]` 会被繁英继承。成对 key 要四段都核到（如 `EtContentProtectImg` 在 `[default]` 已 `filter:true`，`EtContentProtectImgMutiLang` 必须在 `[en_US]`/`[zh_HK]` 同样关掉）。

```ini
; 错误：只写 [default]，繁英泄漏
[default]
EtAiDataAnaEntrance = {"filter" : false}

; 正确（当前 enterprise/cn_mac.cfg）
[zh_CN]
EtAiDataAnaEntrance = {"filter" : false}
EtAIWriteFormula = {"filter" : false, "support" : true}
CommonShowWPSAI = {"support" : true}
CommonTpCopilot = {"filter" : false}

[en_US]
EtAiDataAnaEntrance = {"filter" : true}
EtAIWriteFormula = {"filter" : true, "support" : false}
CommonShowWPSAI = {"support" : false}
CommonTpCopilot = {"filter" : true}
EtContentProtectImgMutiLang = {"filter" : true}

[zh_HK]
; 与 en_US 同组 AI/划词 key 同样关掉
```

**[规则] ME-C4 [CRITICAL]** kuip 新增 `idKey`，本次 patch 无 `default.cfg` 对应项，且 default 为显示、专业版未屏蔽。

Win 常靠 `common/cn.cfg` 放开，Mac 专业版没有该文件。当前文档定稿 Mac 块已带 idKey，专业版在 `enterprise/cn.cfg` 关 `PdfDocFinalizedMgr`：

```xml
<!-- commands/ufd/ongmani/CT_Protect.kuip：Mac 块必须有 idKey，不能只给 Win 块 -->
<KOfdHideAppQuickMenuCommand ... filter="platform=darwin,android"
    idKey="PdfCTProtectAppKdocfinalizedmgrListTab">
```

新 Mac 块若漏 idKey，专业版无法关。

**[规则] ME-C5 [CRITICAL]** 插件入口改显隐后未同步 `version_enterprise_cn/filelist.txt`。

当前文件里的真实写法：

```
; 应打包（拆分合并前端）
Contents/Resources/office6/addons/kwebsplitmerge/wps/* => .../kwebsplitmerge

; 应排除（增值 / 脑图插件）
!Contents/Frameworks/office6/addons/batchprint/*
!Contents/Resources/office6/addons/kinsertprocesson/*
```

**[规则] ME-C6 [CRITICAL]** `applist.xml` 只写 `platform=mac`（或去掉 support 闸门），未用 cfg，Mac 专业版 dat 上仍可加载。

当前脑图入口：

```xml
<app appId="kinsertpo" pluginName="kinsertprocesson"
     filter="platform=win32,mac,ohos;support:InsertFlowMind=true"/>
```

```ini
; default.cfg（专业版链会继承；enterprise/cn_mac.cfg 无需再写一遍，除非要覆盖）
InsertFlowMind = {"support" : false}
```

不要只改 platform 就当专业版已关。个人版放开在 `common/cn.cfg`，与专业版无关。

**[规则] ME-C7 [CRITICAL]** 消费方读 `filter`（kuip `idKey`），却只改 `support`；或反过来。

以消费方为准，不要用历史「一律改 filter」一刀切：

```ini
; kuip：idKey="WppNewSlideSpecial" → 必须有 filter
; 当前 enterprise/cn_mac.cfg [default]（同时保留 support 给 C++）
WppNewSlideSpecial = {"filter" : false, "support" : true, "setqtspyName": true}

; C++ 回调读 support（cn_mac.cfg 注释写明）：配 support，不是 filter
; [zh_CN] CommonShowWPSAI = {"support" : true}
; [en_US]/[zh_HK] CommonShowWPSAI = {"support" : false}
```

**[规则] ME-C8 [CRITICAL]** Mac menubar 子项已 filter，父菜单仍可见，未给父级补 idKey/cfg。

当前示范：

```xml
<!-- ufd/PopupMenu.kuip menubar -->
<command idQ="Settings" idKey="PDFMenubarSettings" filter="platform=darwin"/>
```

```ini
; 英文系统菜单名 Settings 会露出来，关在 [en_US]（不是 [default]）
[en_US]
PDFMenubarSettings = {"filter" : true}

; ET 编辑-清除：父项 idKey + [default] 隐藏
; EtEditClearDuplicates / EtEditSelectiveClear = {"filter" : true}
```

**[规则] ME-C9 [CRITICAL]** 目标是 **Mac 国内专业版**，却只改 `unified/mac/i18n_2b.cfg` 等非 `enterprise/` 专业版链文件。

提取表格必须以 `enterprise/cn_mac.cfg` 为准（主干已有）：

```ini
; enterprise/cn_mac.cfg [default]
PDFExtractTable = {"filter" : true}
```

`unified/mac/i18n_2b.cfg` 里也有 `PDFExtractTable`，那是**另一条产品链**，不能代替国内专业版。

**[规则] ME-C10 [CRITICAL]** 新增 `krt::kcmc::support("X")`（或等价）控显隐，但 `enterprise/cn_mac.cfg` 未配 `X` 的 `support`，或与 `filter` 各写一套导致专业版/个人版分叉。

与 ME-C7 一起看：`CommonShowWPSAI` 走 support 是当前设计，不是缺陷。缺陷是 **C++ 读 support、cfg 只写了 filter**（或反过来）。

## ME-W 强烈建议修复或在说明里给出验证

**[规则] ME-W1 [WARNING]** 只用 kuip `filter=platform/category/lang`，没有 idKey + cfg。`category=personal` 盖不住专业版。优先 idKey（见 ME-C1 合同助手）。

**[规则] ME-W2 [WARNING]** 改 `default.cfg` 全局默认，未推导专业版 dat 最终值（default → enterprise/cn.cfg → cn_mac.cfg）。

**[规则] ME-W3 [WARNING]** 同一 CR 混国际版 + 专业版，说明未分产品列回归范围。

**[规则] ME-W4 [WARNING]** 删除或放宽 `enterprise/cn_mac.cfg` 的 `filter:true`（放开入口），说明未列 zh_CN / en_US / zh_HK × WPS / ET / WPP / PDF。

**[规则] ME-W5 [WARNING]** 动了 `[default]` 或 `[zh_CN]` 的 AI / VIP / 增值 key，未改 `[en_US]`/`[zh_HK]`，且未证明繁英最终仍隐藏。

**[规则] ME-W6 [WARNING]** 代理 Command 换成真实 Command / 插件后，原 idKey 或 `support:` 闸门失效。当前脑图以 applist `support:InsertFlowMind=true` + filelist `!kinsertprocesson` 为准，不要再要求已不存在的 `KxProcessonCommand::update`。

**[规则] ME-W7 [WARNING]** filelist 已 `!` 排除插件，kuip 仍可能画出入口，且专业版对该 idKey 不是 `filter:true`。batchprint 当前是 **filelist 排除 +** `idKey="PdfViewportNoneAppBatchprintRightmenu"`（`default.cfg` 已 `filter:true`）。

**[规则] ME-W8 [WARNING]** 误关专业版 **应保留** 的能力。以当前 `cn_mac.cfg` 为准，不要用去年的 OldSpeaker 清单：

| 能力 | 当前专业版 |
|------|------------|
| 朗读 | `AISpeaker_TextSpeech = {"filter": false}`；`AISpeaker` / `OldSpeaker` 均为 `filter:true`（藏 AI/旧入口） |
| AI 数据分析（仅简体） | `[zh_CN] EtAiDataAnaEntrance filter:false`，繁英 `true` |
| WPP 新建幻灯片 | `WppNewSlideSpecial filter:false` |
| 截图取字 | `ScreenGrab.ShowVipEntry: true`（false 会导致子按钮不创建） |
| PDF 保护 tab | `PdfProtectTab filter:false`；密文 `PdfRedact filter:true` |
| 拆分合并资源 | filelist 含 `kwebsplitmerge/wps/*` |

**[规则] ME-W9 [WARNING]** 本 patch 只加 kuip `idKey`，`default.cfg` / `enterprise/cn_mac.cfg` 在另一提交且未证明同批合入。

**[规则] ME-W10 [WARNING]** 改 `enterprise/CMakeLists.txt` 的 `wps_get_l10n_config_files(... LANGS default zh_CN zh_TW zh_HK en_US)`，未说明对 **zh_TW 兜底** 的影响。

`PHONETIC_GUIDE_SUPPORT` 已不在 cfg 里。拼音相关现存 key：`PhoneticGuideChangeCase`、`PhoneticSymbolChangeCase`、`PhoneticSymbolEx`、`ChangeCaseGalleryMac`（在 `default.cfg` / `common/cn_mac.cfg`）。删掉 `zh_TW` 仍可能让繁体 UI（`zh_HK`）丢掉依赖 zh_TW 段的 CT 配置。

# 审查步骤（内部执行，勿当用户报告输出）

1. 列出 diff 中的 kuip/kui、cfg、filelist、applist、C++ 显隐。
2. 每个 Mac 可见入口：读 `default.cfg` + `enterprise/cn.cfg` + `enterprise/cn_mac.cfg` 四段，写出最终 `filter`/`support`。
3. 对照消费方：idKey → filter；`kcmc::support` / applist `support:` → support。
4. 插件：filelist 包含或 `!` 排除。
5. menubar / applist：ME-C6、ME-C8、ME-W6。
6. 仅当条款与证据同时成立时输出。

# 条款速查

| 编号 | 级别 | 一句话 |
|------|------|--------|
| ME-C1 | CRITICAL | 新入口无 default + enterprise 显隐 |
| ME-C2 | CRITICAL | 误改 common/cn*.cfg 当专业版 |
| ME-C3 | CRITICAL | 仅简体显示却写在 `[default]`，繁英泄漏 |
| ME-C4 | CRITICAL | 新 idKey 无 default，专业版未屏蔽 |
| ME-C5 | CRITICAL | 专业版 filelist 漏打包或未排除 |
| ME-C6 | CRITICAL | applist 仅 platform，无 `support:`/cfg |
| ME-C7 | CRITICAL | filter/support 与消费方不匹配 |
| ME-C8 | CRITICAL | menubar 父子未一起过滤 |
| ME-C9 | CRITICAL | 国内专业版改错 i18n_2b 链 |
| ME-C10 | CRITICAL | C++ support 与 cfg 字段分叉 |
| ME-W1 | WARNING | 只用 kuip platform/category |
| ME-W2 | WARNING | 改 default 未推导专业版最终值 |
| ME-W3 | WARNING | 国际版/专业版混 CR |
| ME-W4 | WARNING | 放开入口无三语言×四组件矩阵 |
| ME-W5 | WARNING | 动了 default/zh_CN 未核繁英 |
| ME-W6 | WARNING | 代理改真实命令后闸门失效 |
| ME-W7 | WARNING | filelist 排除但入口仍显示 |
| ME-W8 | WARNING | 误伤专业版应保留能力 |
| ME-W9 | WARNING | idKey 与 cfg 分提交未关联 |
| ME-W10 | WARNING | 删 zh_TW L10N 兜底 |
