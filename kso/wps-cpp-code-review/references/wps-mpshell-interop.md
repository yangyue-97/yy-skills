# mpshell 胶水代码要求

本文件用于约束 `Coding/shell_bundle/mpshell` 对外头文件与各平台胶水代码之间的一致性，避免新增类型或接口未同步接入 Harmony / iOS 胶水层，导致生成代码缺失或平台编译失败。

## 审查原则

- 本文件问题默认标记为 **CRITICAL**。
- 仅适用于 `Coding/shell_bundle/mpshell/include/shell/**/*.h`、`Coding/shell_bundle/mpshell/harmony_export/coreinterop/Index.ets`、`Coding/shell_bundle/mpshell/interop/objc/CMakeLists.txt`。
- 仅当 diff 在 `include/shell` 头文件中**新增**对外声明时检查，历史存量问题不按本条报告。
- 仅对新增的 `enum`、`enum class`、`struct`、`interface` 进行检查；普通函数、成员函数、字段变化不单独触发本条。
- MI-1.1、MI-2.1 只适用于本次 diff 新增的类型声明；已有类型内部的成员、方法、参数或注释变更一律不触发这两条。
- `mpshell` interop 代码在**编译阶段自动生成**，仓库内通常看不到可直接同步修改的生成产物；审查时**禁止**要求“补生成代码”“手改 interop 定义”“补齐自动生成文件内容”。除非本次 diff 触发的是本规则已覆盖的“新增声明但缺少生成入口/构建接入”场景，否则不得把自动生成产物是否更新、是否需要重编、调用链是否会透传等推断为缺陷。
- 对 Harmony ArkTS 场景，`Index.ets` 中的 `export { T } from './src/main/ets/shell/T'` 属于生成入口声明；审查时不得因为仓库内当前看不到 `src/main/ets/shell/T.ets`、`T.ts` 或其他生成产物，就推断“导出路径无效”“文件缺失”“打包失败”。除非本次 diff 同时改动了生成脚本、生成目录映射或导出规则，并且有直接证据证明该路径不会在构建时生成，否则不得据此输出 issue。
- 若新增声明或其紧邻注释中存在 `@nointerop arkts`，表示该类型明确不进入 Harmony ArkTS 胶水层，此时不得要求在 `Index.ets` 中 export。
- 若新增 `interface` 声明或其紧邻注释中存在 `@nointerop objc`，表示该接口明确不进入 iOS ObjC 胶水层，此时不得要求在 `interop/objc/CMakeLists.txt` 的 `_generated_files` 中补充对应 `.mm`。
- 报告前必须同时核实：1）新增声明真实位于 `Coding/shell_bundle/mpshell/include/shell`；2）对应平台胶水文件的新版本中确实缺失所需接入；3）该声明没有对应平台的 `@nointerop` 例外标记。
- 若变更的是**已有类型**而非新增声明，即使该类型会参与 interop 自动生成，也只能按通用代码审查原则审查本次改动本身；不得把生成系统的潜在行为、编译期自动生成步骤、外部重编要求或调用方是否已同步当作本规则 issue 输出。

## 审查器自检

若你准备基于以下理由输出 issue，请先停止并重新核对本文件：

- 仓库中搜不到 `src/main/ets/shell/<Type>.ets`
- 当前 worktree 看不到自动生成产物
- 导出路径对应文件在源码树中不存在
- 怀疑生成代码不会产出，但尚无生成入口缺失的直接证据

上述理由单独存在时，均不足以构成 issue。

## 条款

### MI-1 Harmony ArkTS export 必须同步

**[CRITICAL] MI-1.1** 当 `Coding/shell_bundle/mpshell/include/shell/*.h` 中新增 `enum`、`enum class`、`struct`、`interface` 等对外类型，且未标注 `@nointerop arkts` 时，必须同步在 `Coding/shell_bundle/mpshell/harmony_export/coreinterop/Index.ets` 中新增对应 `export`。

- 直接风险：Harmony 平台 ArkTS interop 层无法解析新增类型，编译阶段会因类型未导出而失败。
- 问题定位应标在新增类型所在的头文件行号，并在描述中明确指出 `Index.ets` 未同步 export。
- 若一个头文件中一次新增多个类型，应逐个核对 `Index.ets` 是否分别导出；缺一个报一个。
- 若 `Index.ets` 已 export 了同名类型，但路径仍指向旧文件或错误文件，仍按本条报告。
- 对 MI-1.1，审查结论只取决于：新增类型是否已在 `harmony_export/coreinterop/Index.ets` 中增加对应 `export`，以及是否存在 `@nointerop arkts` 例外。只要 `export` 已补齐，默认视为 Harmony 接入已完成；不得继续以“生成文件不可见”“下游类型未同步”“当前仓库中搜不到同名 ets 文件”为由追加 issue。
- 报告 MI-1.1 前，必须同时满足以下条件：1）diff 中在 `include/shell/**/*.h` 新增了对外类型；2）该新增类型没有 `@nointerop arkts`；3）`harmony_export/coreinterop/Index.ets` 的新版本中确实没有对应 `export`，或 `export` 指向了明显错误的旧类型名/旧文件名；4）不得把“当前仓库中 grep 不到生成文件”“生成目录为空”“发布目录未见同名文件”作为第 3 条的替代证据。

错误示例：

```cpp
// Coding/shell_bundle/mpshell/include/shell/wps.h
struct ShellWpsClipboardInfo
{
    bool hasHtml = false;
    std::u16string html;
};
```

```ts
// Coding/shell_bundle/mpshell/harmony_export/coreinterop/Index.ets
// 缺少：export { ShellWpsClipboardInfo } from './src/main/ets/shell/ShellWpsClipboardInfo'
```

正确示例：

```ts
// Coding/shell_bundle/mpshell/harmony_export/coreinterop/Index.ets
export { ShellWpsClipboardInfo } from './src/main/ets/shell/ShellWpsClipboardInfo'
```

非缺陷示例：

```cpp
// Coding/shell_bundle/mpshell/include/shell/et.h
struct ShellEtFindMatchInfo
{
    int32_t currentIndex = 0;
    int32_t totalCount = 0;
};
```

```ts
// Coding/shell_bundle/mpshell/harmony_export/coreinterop/Index.ets
export { ShellEtFindMatchInfo } from './src/main/ets/shell/ShellEtFindMatchInfo'
```

说明：即使仓库内暂时看不到 `src/main/ets/shell/ShellEtFindMatchInfo` 的实体文件，只要该路径属于编译阶段自动生成产物，且本次 diff 已补齐 `Index.ets` export，就不得报告“文件缺失”“路径无效”或“会打包失败”。

### MI-2 iOS ObjC `_generated_files` 必须同步新增 interface

**[CRITICAL] MI-2.1** 当 `Coding/shell_bundle/mpshell/include/shell/*.h` 中新增 `interface`，且未标注 `@nointerop objc` 时，必须同步在 `Coding/shell_bundle/mpshell/interop/objc/CMakeLists.txt` 的 `_generated_files` 中补充对应生成文件条目。

- 直接风险：iOS interop 构建目标不会把该接口对应的自动生成 `.mm` 纳入构建，导致胶水层缺文件或编译失败。
- 问题定位应标在新增 `interface` 所在的头文件行号，并在描述中明确指出 `_generated_files` 未补充。
- 审查时至少核对该接口对应的 `${_interop_out_dir}/impl/<InterfaceName>.mm` 是否已加入 `_generated_files`。
- 若仓库内已有同类接口都按该模式维护 `_generated_files`，新增接口缺失时可直接按本条报告；不得以“生成脚本可能自动发现”作为放过理由，因为当前 CMake 明确手工枚举 `_generated_files`。

错误示例：

```cpp
// Coding/shell_bundle/mpshell/include/shell/host.h
interface IPWpsViewEventNotify : IPShellProxy
{
    virtual void onPasteFinished() = 0;
};
```

```cmake
# Coding/shell_bundle/mpshell/interop/objc/CMakeLists.txt
set(_generated_files
    ${_interop_out_dir}/impl/IPWpsShellView.mm
    # 缺少 ${_interop_out_dir}/impl/IPWpsViewEventNotify.mm
)
```

正确示例：

```cmake
set(_generated_files
    ${_interop_out_dir}/impl/IPWpsShellView.mm
    ${_interop_out_dir}/impl/IPWpsViewEventNotify.mm
)
```

补充说明：只有在新增声明前的注释中明确写出对应平台的 `@nointerop` 标记时，才允许不接入该平台胶水。

- `@nointerop arkts`：允许不在 `Index.ets` export。
- `@nointerop objc`：允许不在 `interop/objc/CMakeLists.txt` 的 `_generated_files` 中添加对应接口生成文件。
- 若没有明确注释，审查时默认该声明属于公共 interop 面，必须完成对应平台接入。

示例：

```cpp
/**
 * @nointerop arkts
 * @nointerop objc
 */
interface IPSomeNativeOnlyType : IPShellProxy
{
    virtual void nativeOnly() = 0;
};
```
