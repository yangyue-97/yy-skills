# 本机杂项操作

## 清理 WPS 缓存

```powershell
Clear-WPSCache   # 先 Stop-Wps，再删以下目录 + kaccountsdk 注册表项（权益缓存）
```

删除目标：`%LOCALAPPDATA%\Kingsoft\WPS Cloud Files\userdata\qing\filecache`、`%APPDATA%\kingsoft\office6\{cache,configs,customui,kfpccomb}`、`%APPDATA%\kingsoft\wps\addons`、注册表 `HKCU:\Software\kingsoft\Office\6.0\plugins\kaccountsdk`。

## 断言弹窗

`Enable-Assert` / `Disable-Assert`：写 `HKCU:\SOFTWARE\SuppressWPSAssertDlg`（no / yes）。调试崩溃时开启断言弹窗，跑自动化前关掉。

## krepo 代理

`Enable-KrepoProxy` / `Disable-KrepoProxy`：设置/清除 `HTTP(S)_PROXY=http://54.222.136.100:37070`，`NO_PROXY` 已含 `*.dig.kso.net` 及 localhost。krepo 拉不下东西时先开代理。

## Git 图形界面（TortoiseGit）

`Invoke-TortoiseGitLog [-TargetDir Coding|debug|...]`、`Invoke-TortoiseGitCommit [...]`：调 TortoiseGitProc 打开日志/提交窗口，路径经 `Get-WpsPath` 解析。

## 机器人通知

`CallRobot` / `Test-Robot`（robot.ps1）：发机器人消息，具体参数见函数体。

## 其它小工具（utils.ps1 / prompt.ps1）

- `Enter-VsShell`：进入 VS 编译环境（编译前必需，daily task 也在用）
- `Reset-VATrial`：重置 VA 试用期
- `Restart-Explorer`、`Enable/Disable-CapsMapping`、`Enable-Snipaste`、`Restore-WinContextMenu`
- `Get-FileBase64 <file>`：文件转 base64
- `..` / `...` / `....` / `.....`…：多级上级目录
- prompt 自带时间显示（Write-Time）
