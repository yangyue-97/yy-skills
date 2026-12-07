# wps-mac-features Mac特性详细说明

本文件为 SKILL.md 中[平台特性]中[Mac特性]模块提供好/坏代码对比。
[详细规则]中所有子项皆标记为[CRITICAL]，如果子项自己标记为[WARNING]或[SUGGESTION]，则按照子项自己标记的严重程度输出。

> **注意**：Mac 平台的单进程模式（`WPS_ONEPROCESS_MODE`）相关规则已统一收录于 [wps-oneprocess-features.md](wps-oneprocess-features.md)，该文件同时适用于 Mac、OHOS、Android 三个平台。本文件仅记录 Mac 平台独有的非单进程模式规则。Mac 专业版（俗称 Mac 企业版）入口显隐见 [wps-mac-enterprise-features.md](wps-mac-enterprise-features.md)，不在本文件重复。

# 详细规则

**[规则] M1.1 禁止在 macOS 平台对 `QLocalServer` 调用 `setSocketOptions(QLocalServer::WorldAccessOption)`。**

Qt 官方文档明确指出 `WorldAccessOption` 在 macOS 上无实际效果。此外，历史踩坑经验表明该设置会导致 macOS 沙盒（Sandbox）环境下 socket 创建概率性失败。

```cpp
// 错误：在 macOS 上设置无效且有害的 WorldAccessOption
QLocalServer *server = new QLocalServer(this);
server->setSocketOptions(QLocalServer::WorldAccessOption);
server->listen(serverName);
```

推荐做法：

- macOS 平台不调用 `setSocketOptions(QLocalServer::WorldAccessOption)`，使用平台条件编译隔离该逻辑。
- 若需要跨用户访问 socket，应通过 macOS 原生的权限机制（如 entitlements、XPC Services）来实现，而非依赖 Qt 层面无效的权限设置。

```cpp
// 正确：通过条件编译避免在 macOS 上设置无效选项
QLocalServer *server = new QLocalServer(this);
#if !defined(Q_OS_MACOS)
server->setSocketOptions(QLocalServer::WorldAccessOption);
#endif
server->listen(serverName);
```

**[规则] M1.2 [WARNING] macOS 上不应使用 `QSharedMemory`。**

`QSharedMemory` 在 macOS 沙盒（Sandbox）环境下无法正常工作，业务必须考虑 macOS 上的替代方案。此外，macOS 上非必须不推荐使用共享内存，原因如下：

1. macOS 上仅可使用 POSIX 共享内存，且使用方式存在诸多限制。
2. POSIX 共享内存在 macOS 上进程退出时不会主动释放，存在大量泄漏的可能。

```cpp
// 不推荐：在 macOS 上使用 QSharedMemory
QSharedMemory sharedMem("MyAppSharedData");
if (!sharedMem.create(1024)) {
    sharedMem.attach();
}
```

推荐做法：

- macOS 平台应使用其他 IPC 机制替代共享内存，如 XPC Services、Unix Domain Socket、`NSDistributedNotificationCenter` 或文件锁等。
- 若跨平台代码中确需共享内存，应通过条件编译为 macOS 提供替代实现路径，确保沙盒环境下功能正常且无资源泄漏。

```cpp
// 正确：为 macOS 提供替代 IPC 方案
#if defined(Q_OS_MACOS)
// macOS: 使用 Unix Domain Socket 或 XPC 等替代方案
LocalSocketIPC ipc("MyAppIPC");
ipc.connectOrCreate();
#else
QSharedMemory sharedMem("MyAppSharedData");
if (!sharedMem.create(1024)) {
    sharedMem.attach();
}
#endif
```

