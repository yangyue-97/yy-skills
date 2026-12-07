# 模块依赖方向

本文件用于定义 WPS 工程内常见模块的依赖方向约束，重点检查新增 `#include`、新增导出头引用、跨模块符号使用、构建依赖和链接依赖是否违反既有分层。

## 审查原则

- 依赖方向问题默认标记为 **CRITICAL**。
- 反向依赖一旦成立，即使当前只新增了头文件包含、前置声明落地为 include、导出头暴露、CMake 链接项或工程依赖，也应直接报告。
- 判断必须基于 diff 内直接证据：新增 `#include`、新增模块路径、新增 `target_link_libraries` / `wps_link_packages`、新增工程依赖、或新增跨层导出接口引用。
- 若某模块是否允许依赖另一模块无法在少量上下文内确认，则不要猜测；仅对本文件已明确列出的依赖关系输出 issue。

## 常见模块分层

### MD-1 core_bundle 与应用层

`core_bundle` 属于内核模块，`shell_bundle` / `plugin_bundle` 属于应用层。

**[CRITICAL] MD-1.1** 禁止 `core_bundle` 新增对 `shell_bundle` 的依赖。

- 禁止新增 `#include "Coding/shell_bundle/..."`
- 禁止新增 `#include <kxshare/...>`、`#include <kcomctl/...>` 等由 `shell_bundle` 导出的头
- 禁止新增对 `shell_bundle` 内符号、类型、函数、宏的直接引用
- 禁止在构建脚本、工程文件中新增指向 `shell_bundle` 产物的链接依赖

```cpp
// 错误：core 直接包含 shell 导出头
#include "Coding/shell_bundle/shell2/include/kxshare/kcrashreloadstartuptrace.h"

// 错误：core 直接依赖 shell 导出接口
#include <kxshare/kcrashreloadstartuptrace.h>
```

**[CRITICAL] MD-1.2** 禁止 `core_bundle` 新增对 `plugin_bundle` 的依赖。

- 禁止新增 `#include "Coding/plugin_bundle/..."`
- 禁止新增对 `plugin_bundle` 导出头、导出符号、链接产物的依赖

### MD-2 kprometheus 特殊约束

`kprometheus` 虽位于 `shell_bundle`，但按项目约定不得依赖 `kso` / `kxshare`；其中 `kxshare` 的对应产物为 `kshell`。

**[CRITICAL] MD-2.1** 禁止 `kprometheus` 新增对 `kxshare` / `kshell` 的依赖。

- 禁止新增 `#include <kxshare/...>`
- 禁止新增对 `kxshare` 导出符号的直接调用
- 禁止在构建脚本中新增到 `kshell` / `kxshare` 相关产物的链接依赖

```cpp
// 错误：kprometheus 直接依赖 kxshare
#include <kxshare/kcrashreloadstartuptrace.h>
```

```cmake
# 错误：kprometheus 新增对 kshell 的链接
wps_link_packages(kshell)
```

**[CRITICAL] MD-2.2** 禁止 `kprometheus` 新增对 `kso` 的依赖。

- 禁止新增 `#include <kso/...>`
- 禁止新增对 `kso` 导出符号的直接引用
- 禁止在构建脚本中新增到 `kso` 的链接依赖

### MD-3 mpshell 轻量化约束

`Coding/shell_bundle/mpshell` 虽位于 `shell_bundle` 仓库，但按项目约定属于面向移动场景的 core 应用模块，应保持体积小、依赖少；除 demo 目录外，禁止向 shell 层继续叠加依赖。

**[CRITICAL] MD-3.1** 禁止 `mpshell` 非 demo 代码依赖 shell 层模块。

- 适用范围：`Coding/shell_bundle/mpshell/**` 下除 `demo/**` 外的代码与构建文件
- 禁止新增 `#include <kxshare/...>`、`#include <kcomctl/...>` 及其他 shell 层导出头
- 禁止新增对 shell 层导出符号、类型、函数、宏的直接引用
- 禁止在构建脚本中新增到 shell 层产物的链接依赖
- `demo/**` 下的示例代码允许依赖 shell 层模块，不按本条报告

```cpp
// 错误：mpshell 非 demo 代码直接依赖 shell 层头文件
#include <kxshare/some_shell_feature.h>
#include <kcomctl/some_widget_helper.h>
```

```cmake
# 错误：mpshell 非 demo 目标新增 shell 层链接
wps_link_packages(kshell ksolite)
```

**[CRITICAL] MD-3.2** 禁止 `mpshell` 非 demo 代码依赖 `QtWidgets`，仅允许 `QtCore` / `QtGui`。

- 适用范围：`Coding/shell_bundle/mpshell/**` 下除 `demo/**` 外的代码与构建文件
- 禁止新增 `#include <QtWidgets/...>`、`#include <QWidget>`、`#include <QApplication>` 等 `QtWidgets` 头
- 禁止在构建脚本中新增 `Qt5::Widgets`、`Qt6::Widgets` 或同类 Widgets 模块依赖
- 允许依赖 `QtCore`、`QtGui`
- `demo/**` 下的示例代码允许使用 `QtWidgets`

```cpp
// 错误：mpshell 非 demo 代码直接包含 QtWidgets
#include <QWidget>
#include <QtWidgets/QPushButton>
```

```cmake
# 错误：mpshell 非 demo 目标新增 QtWidgets 依赖
wps_use_packages(Qt5Widgets)
```

## 建议修复方向

- 将公共接口下沉到允许双方依赖的公共层
- 通过抽象接口、回调注入、注册机制或中间服务解耦
- 保持内核模块只向下沉公共层依赖，不直接触达应用层实现
