# 替换客户端插件 / 加载项

**通用前置**：替换任何被 WPS 占用的文件前必须先 `Stop-Wps`，替换完用 `Restart-Wps -BuildDir`（构建版）或 `Restart-Wps`（安装版）重启验证。

## 目标路径速查

| 用途 | 路径 |
|---|---|
| 构建版 office6（替换编译产物的主要落点） | `<分支根>\<构建目录>\wps_build\WPSOffice\office6`，例：`E:\branch\master_kso_v12\debug\wps_build\WPSOffice\office6` |
| 安装版 office6 | `InstallRoot\office6`；`InstallRoot` 读注册表 `HKLM:\SOFTWARE\kingsoft\Office\6.0\Common`（当前 `C:\Users\yangyue\AppData\Local\Kingsoft\WPS Office\12.1.0.29690`） |
| web 前端加载项（webaddons） | `%APPDATA%\kingsoft\wps\webaddons`（当前只有 devtools.html） |
| 源码里的前端插件 | `Coding\plugin_bundle\shell2\plugins\`（如 `kjsapidebugger\devtools.html`） |

定位函数：`cdw office6` 直接跳到构建版 office6；`Open-WpsOffice6 -BuildDir [-ChildPath xx]` 资源管理器打开。

## 典型流程：替换构建产物里的 DLL / 资源

1. `Stop-Wps`（文件被占用时复制会失败）
2. `make -Projs <目标>` 或直接把编译产物复制到 `<构建目录>\wps_build\WPSOffice\office6` 对应子目录
3. `Restart-Wps -BuildDir` 验证

## 典型流程：web 前端插件调试（WebDebugger）

```powershell
Enable-WebDebugger   # 一条龙：写注册表开关 + 拷 devtools.html 到 webaddons
```

行为：设 `HKCU:\SOFTWARE\Kingsoft\Office\6.0\plugins\officespace` 的 `WebDebugger=true`；把 `Coding\plugin_bundle\shell2\plugins\kjsapidebugger\devtools.html` 复制到 `%APPDATA%\kingsoft\wps\webaddons`。前端界面打开后 **Alt+F12** 调起控制台。

## JSAPI / 驱动通道

- 对已打开的 WPS 进程执行原生 JSAPI：用 `wps-jsapi-live` 技能（wps_driver 命名管道，无需调试端口）
- 查内部模块/类/API 归属：用 `wps-code-wiki` 技能

## 待补充（本节为占位，请人工核对后改写）

- 安装版 office6 下未发现 `jsplugins` / `jsaddons` 目录；若有其它加载项部署方式（如 wpscli 配置、插件商店目录、二次包 WOP 流程），请补充具体路径与步骤
- 常替换的具体插件清单（哪些 DLL / 哪个前端插件、各自落点）待补充
