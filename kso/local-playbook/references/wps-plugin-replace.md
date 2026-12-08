# 替换客户端插件 / 加载项

一句话：插件分「**跟包**」和「**下发**」两类，落点不同；同一插件常常两处都在，**替换默认两处一起换**，并且下发那份要在替换前先解锁 `__attr.plg`。

## 两类插件与落点

| 类别 | 是什么 | 构建版落点 | 安装版落点 | 有 `__attr.plg` |
|---|---|---|---|---|
| **跟包插件** | 随客户端包发布，安装/编译即存在的插件 | `<构建目录>\wps_build\WPSOffice\office6\addons\<插件名>` | `<InstallRoot>\office6\addons\<插件名>` | 否 |
| **下发插件** | WPS 运行期从服务端下载、解压到 pool 的插件 | 同一份 `%APPDATA%` pool（按用户存放，不区分构建/安装版） | `%APPDATA%\kingsoft\wps\addons\pool\win-i386\<插件名>_<版本>` | **是** |

其它加载项：

| 用途 | 路径 |
|---|---|
| 构建版 office6（替换编译产物的主要落点） | `<分支根>\<构建目录>\wps_build\WPSOffice\office6`，例：`E:\branch\master_kso_v12\debug\wps_build\WPSOffice\office6` |
| 安装版 office6 | `<InstallRoot>\office6`；`InstallRoot` 读注册表 `HKLM:\SOFTWARE\kingsoft\Office\6.0\Common`（用 `Get-WpsInstallRoot`；当前 `C:\Users\yangyue\AppData\Local\Kingsoft\WPS Office\12.1.0.29690`） |
| web 前端加载项（webaddons） | `%APPDATA%\kingsoft\wps\webaddons`（当前只有 devtools.html） |
| 源码里的前端插件 | `Coding\plugin_bundle\shell2\plugins\`（如 `kjsapidebugger\devtools.html`） |

定位函数：`cdw office6` 跳到构建版 office6；`Open-WpsOffice6 -BuildDir [-ChildPath xx]` 资源管理器打开。

**本机采样（2026-12）**：安装版跟包 275 个插件目录、构建版跟包 656 个、下发 139 个不同插件名（201 个版本目录），其中 **72 个插件两处同名**——只改一处是典型踩坑。

## 替换流程

**前置**：替换任何被 WPS 占用的文件前先 `Stop-Wps`；替换后用 `Restart-Wps -BuildDir`（构建版）或 `Restart-Wps`（安装版）验证。

### 1. 先确认插件存在于哪几处

```powershell
$n = '<插件名>'

# 下发：可能有多个版本目录，顺带看 time/version
Get-ChildItem "$env:APPDATA\kingsoft\wps\addons\pool\win-i386" -Directory |
    Where-Object Name -like "$n*" | Get-WpsAttrPlg |
    Format-Table Name, Version, Time, Path -AutoSize

# 跟包：安装版 / 构建版
Test-Path "$(Get-WpsInstallRoot)\office6\addons\$n"
Test-Path "<构建目录>\wps_build\WPSOffice\office6\addons\$n"
```

### 2. 按存在情况决定改哪里

| 存在情况 | 要改的 | 需要解锁 |
|---|---|---|
| 只有下发 | pool 里的版本目录 | **是**（替换前） |
| 只有跟包 | 构建版和/或安装版 `addons\<插件名>` | 否 |
| **两处都有**（最常见） | **两处都改** | 下发那份**是**（替换前） |

### 3. 执行

1. 下发插件先 `Unlock-WpsAttrPlg`（见下节，必须在替换之前）
2. `Stop-Wps`
3. 替换文件（跟包目录 + 下发目录都覆盖；DLL/资源/前端产物按原结构放）
4. `Restart-Wps` / `Restart-Wps -BuildDir` 验证

## 下发插件解锁 `__attr.plg`

下发目录里的 `__attr.plg` 是 **DES 加密的 XML**，记录 `time` / `version` / `url`。WPS 用它判断插件包是否需要重新解压覆盖：

- 未解锁 → 你替换的文件会被包内内容**覆盖回去**（表现为"改了没生效"）
- 所以**替换之前**先解锁

```powershell
cd "$env:APPDATA\kingsoft\wps\addons\pool\win-i386\<插件名>_<版本>"
Get-WpsAttrPlg      # 可选：确认当前 time / version
Unlock-WpsAttrPlg   # 等价于 WPSAttrPlgUnlocker.exe；默认生成 __attr.plg.bak，已存在则不覆盖
```

`Unlock-WpsAttrPlg` 支持 `-NoBackup`（不备份）、`-Time`（指定或还原时间）、`-WhatIf`（空跑）。

批量处理先空跑再执行：

```powershell
Get-ChildItem "$env:APPDATA\kingsoft\wps\addons\pool" -Recurse -Filter __attr.plg | Unlock-WpsAttrPlg -WhatIf
Get-ChildItem "$env:APPDATA\kingsoft\wps\addons\pool" -Recurse -Filter __attr.plg | Unlock-WpsAttrPlg
```

`Get-WpsAttrPlg` / `Unlock-WpsAttrPlg` 定义在 `utils.ps1`（提交 `ab30603`）。跟包目录**没有** `__attr.plg`，不需要这一步。

## 典型流程：替换构建产物里的 DLL / 资源

1. `Stop-Wps`（文件被占用时复制会失败）
2. `make -Projs <目标>`，或把编译产物复制到 `<构建目录>\wps_build\WPSOffice\office6\addons\<插件名>`（跟包落点）
3. 若该插件同时是下发插件，另按上节改 pool 那份
4. `Restart-Wps -BuildDir` 验证

## 典型流程：web 前端插件调试（WebDebugger）

```powershell
Enable-WebDebugger   # 一条龙：写注册表开关 + 拷 devtools.html 到 webaddons
```

行为：设 `HKCU:\SOFTWARE\Kingsoft\Office\6.0\plugins\officespace` 的 `WebDebugger=true`；把 `Coding\plugin_bundle\shell2\plugins\kjsapidebugger\devtools.html` 复制到 `%APPDATA%\kingsoft\wps\webaddons`。前端界面打开后 **Alt+F12** 调起控制台。

## JSAPI / 驱动通道

- 对已打开的 WPS 进程执行原生 JSAPI：用 `wps-jsapi-live` 技能（wps_driver 命名管道，无需调试端口）
- 查内部模块/类/API 归属：用 `wps-code-wiki` 技能

## 待补充（本节为占位，请人工核对后改写）

- 同名插件「跟包 + 下发」同时存在时，运行期以哪份为准（版本比较逻辑）尚无静态证据，实际以现象为准，建议两处都改
- 构建版运行时是否读同一份 `%APPDATA%` pool 未单独实测（按 AppData 按用户存放推断），首次遇到异常时优先核对这条
- 安装版 office6 下未发现 `jsplugins` / `jsaddons` 目录；若有其它加载项部署方式（如 wpscli 配置、插件商店目录、二次包 WOP 流程），请补充具体路径与步骤
- 常替换的具体插件清单（哪些 DLL / 哪个前端插件、各自落点）待补充
