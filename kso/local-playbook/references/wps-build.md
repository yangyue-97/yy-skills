# WPS 编译与分支操作

来源：`yy.ps1` 的函数封装。以下命令均可在 pwsh 中直接调用。

## 目录布局

- **分支根**：`E:\branch\<分支目录>`（现有：`master_kso_v12`、`func_v12_cowork_unified_branch`、`func_v12_wps_advanced_jsapi_branch`、`worktree-m`、`wps_pc_client_hybrid_fe`）
- 分支根下：`Coding\`（源码，内含 api/core/foundation/io/misc/plugin/resource/shell/test 等 *_bundle）+ `debug\` / `release\` / `debug_x64\` / `release_x64\`（构建目录，目录名即构建类型）
- **构建产物 office6**：`<分支根>\<构建目录>\wps_build\WPSOffice\office6`
- **安装版 office6**：注册表 `HKLM:\SOFTWARE\kingsoft\Office\6.0\Common` 的 `InstallRoot`（当前指向 `C:\Users\yangyue\AppData\Local\Kingsoft\WPS Office\<版本号>`）+ `\office6`

## 定位函数（不要手拼路径）

- `Get-WpsBuildRoot`：从当前目录向上找含 `Coding` 的目录 → 返回所在构建目录（如 `E:\branch\master_kso_v12\debug`）
- `Get-WpsBranchRoot`：同时含 `.git` 和 `Coding` 的祖先 → 分支根
- `Get-WpsPath -TargetDir Coding|debug|release|debug64|release64|office6|<xxx>_bundle|toolchain`
- `cdw <TargetDir>`：`Set-WpsLocation` 的别名，直接跳目录

## 新分支初始化（一条龙）

```powershell
Initialize-WpsBranch -BranchName func_v12_wps_advanced_jsapi_20260810_branch -BuildType Debug
```

行为：目录名 = 分支名去掉 `_\d{8}` 日期段 → 新建目录 → `krepo-ng init -b <分支> .` → `krepo-ng sync`（会问是否关单分支模式）→ `Start-CMake` → `krepo-ng build`。

## 配置与首次编译（Start-CMake，在分支根执行，需有 Coding\）

```powershell
Start-CMake -BuildType Debug      # krepo-ng config --new --build-type debug --cmake-argn="-DWPS_DISABLE_PERMISSIVE=ON" -P .
                                  # 然后 cd debug，krepo-ng install --3rd、install --sdk
```

BuildType 四选一：`Debug` / `Release`（额外 `-DWPS_PLUGIN_TEST=1 -DWPS_CXX_OPT_NONE=1`）/ `Debug64` / `Release64`（arch x64，目录 debug_x64 / release_x64）。

## 增量编译（make）

```powershell
make                    # 在分支根：自动进 wps_build 跑 .\make.bat；在构建目录内则直接跑
make -Projs <目标>       # 只编指定工程
make -StopWps           # 先停 WPS 再编译
```

其它常用：`krepo-ng build`（在构建目录内）；`krepo-ng sync --stash` 同步远端。

## 运行与重启

- `Start-Wps -BuildDir`：启动**构建产物**的 wps.exe（`<构建目录>\wps_build\WPSOffice\office6\wps.exe`）；不带参数启动安装版
- `Stop-Wps`：按名单停进程（wps/wpp/et/wpspdf 不带确认，wpscloudsvr、transerr、promecefpluginhost、wpsoffice、wpsdoccenter 强杀）；`-Confirm` 则逐个询问
- `Restart-Wps [-BuildDir]`

## 日常构建（每日任务）

`Start-WpsDailyTask`：重置 VA 试用期 → `Enter-VsShell` → 进 `E:\branch\master_kso_v12\debug` → install --sdk → 上级目录 `sync --stash` → Stop-Wps → release 里 `krepo-ng build` + Switch-Auth → debug 里 `krepo-ng build` ×2 + Switch-Auth → 停在 `debug\wps_build`。
计划任务：`Register-WpsDailyTask`（每日 0 点，pwsh -NoExit 跑 `$PSScriptRoot\wpsdailytask.ps1`）/ `Get-ScheduledTask WpsDailyTask | Start-ScheduledTask` 手动触发。

## 授权与平台

- `Switch-Auth -ProductType Personal|Professional|xa`：在 `<分支根>\<构建目录>\wps_build\WPSOffice\auth_plugins` 下跑对应 version_*.bat
- `Open-DailyRelease` / `Open-WCI` / `Open-WOP`：按当前分支打开日构建（fs.dig.kso.net s3）、WCI 构建平台、二次包平台网页
