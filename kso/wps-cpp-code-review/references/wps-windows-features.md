# wps-windows-features Windows特性详细说明

本文件为 SKILL.md 中[平台特性]中[Windows特性]模块提供好/坏代码对比。
[详细规则]默认标记为[CRITICAL]；若条款标题显式标注了其他级别，则按条款标题指定级别输出。

# 详细规则

**[规则] W1.1 [WARNING] 禁止在 `QLibrary::load()`/`LoadLibrary*()` 前后临时调用 `SetDllDirectory*()` 来切换 DLL 搜索目录。**

`SetDllDirectory*()` 修改的是进程级 DLL 搜索路径，不是线程局部状态。若代码在调用 `load()` 前设置目录、返回后再恢复旧值，并且进程内存在其他线程并发执行 `QLibrary::load()`/`LoadLibrary*()`，则其他线程会在错误的搜索路径下解析依赖 DLL，甚至在恢复为空串后把当前工作目录排除出搜索路径，导致后续插件加载失败。

```cpp
// 错误：围绕 load() 临时改动进程级 DLL 搜索路径
QString oldDllPath = _getDllDirectory();
_setDllDirectory(QFileInfo(filePath).absolutePath());
lib->load();
_setDllDirectory(oldDllPath);
```

推荐做法：

- 目标 DLL 与其依赖 DLL 尽量同目录部署；需要隔离搜索范围时，优先使用 `LoadLibraryEx*()` 配合 `LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR`、`LOAD_LIBRARY_SEARCH_USER_DIRS` 等 flag，而不是在加载前后切换 `SetDllDirectory*()`。
- 若依赖位于多个受信目录，应在进程初始化阶段一次性调用 `SetDefaultDllDirectories()`，并通过 `AddDllDirectory()` 注册这些目录；不要围绕单次 `load()` 做临时切换。
- 若工程受平台或兼容性约束无法使用上述 API，则应通过 manifest、固定部署结构或明确的依赖收敛方案保证搜索路径稳定，而不是依赖可并发污染的进程级临时状态。

```cpp
// 更安全：使用 LoadLibraryEx 指定搜索策略，避免临时改写进程级搜索路径
::SetDefaultDllDirectories(LOAD_LIBRARY_SEARCH_DEFAULT_DIRS |
                           LOAD_LIBRARY_SEARCH_USER_DIRS);
DLL_DIRECTORY_COOKIE pluginDirCookie = ::AddDllDirectory(pluginDir);
HMODULE module = ::LoadLibraryExW(pluginFilePath,
								  nullptr,
								  LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR |
								  LOAD_LIBRARY_SEARCH_USER_DIRS);

// pluginDirCookie 的生命周期至少覆盖该模块后续可能发生的依赖解析
```

说明：仅把目标 DLL 改成绝对路径，通常只能保证“主 DLL 自己能找到”；若其依赖 DLL 位于其它目录，仍需结合上面的目录注册或部署方案，否则依赖解析依然可能失败。

**[规则] W2.1 Windows 路径比较必须大小写不敏感。**

Windows 文件系统（NTFS/FAT）大小写不敏感，但外部来源（注册表、第三方软件写入、用户输入）中同一路径的大小写可能不一致。若使用大小写敏感的比较（`wcscmp`、`std::wstring::operator==`），会导致本应匹配的路径被判定为不同。

```cpp
// 错误：大小写敏感比较
if (wcscmp(pathA, pathB) == 0) { ... }
if (installPath == registryPath) { ... }  // std::wstring::operator==
```

```cpp
// 正确：统一转小写后比较
std::wstring a = pathA, b = pathB;
std::transform(a.begin(), a.end(), a.begin(), ::towlower);
std::transform(b.begin(), b.end(), b.begin(), ::towlower);
if (a == b) { ... }

// 或使用平台 API
if (_wcsicmp(pathA, pathB) == 0) { ... }
if (CompareStringOrdinal(pathA, -1, pathB, -1, TRUE) == CSTR_EQUAL) { ... }
```

注意：此规则仅适用于 Windows 和 macOS（默认 APFS 大小写不敏感）。Linux ext4 大小写敏感，路径比较必须保留原始大小写，不可转换。

**[规则] W2.2 Windows 路径比较前必须展开 8.3 短路径。**

Windows 支持 8.3 短文件名格式（如 `PROGRA~1`、`Admin~1`），注册表或系统 API 返回的路径可能是短路径形式。若不展开直接与长路径比较，即使指向同一文件也会判定为不同。

```cpp
// 错误：直接比较，可能一个是短路径一个是长路径
if (_wcsicmp(pathFromRegistry, installPath) == 0) { ... }
```

```cpp
// 正确：先展开短路径再比较
wchar_t longPath[MAX_PATH];
DWORD result = GetLongPathNameW(pathFromRegistry, longPath, MAX_PATH);
if (result > 0 && result < MAX_PATH) {
    if (_wcsicmp(longPath, installPath) == 0) { ... }
} else {
    // GetLongPathName 失败（文件可能已不存在），回退到原始路径比较
    if (_wcsicmp(pathFromRegistry, installPath) == 0) { ... }
}
```
