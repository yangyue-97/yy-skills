---
name: skill-zip-publish
description: >-
  把本地 skills 目录一键打包成 skills.zip，自动修复文件名编码（GBK/CP936 → UTF-8）、
  用 skill-zip-check 做上传前规范预检查，再自动上传到 skill overlay 测试接口
  （/office/v5/ai/cowork/debug/skill-overlays）。
  当用户说「打包 skills」「发布/上传 skill」「更新 skill overlay」「skills.zip 检查/修复/上传」
  「改完 skill 后重新发到测试环境」，或提到 skill_zip_check_1.0.0 / skill-zip-check / skill-zip-fix 时触发。
  默认打包目录：`E:\repository\cowork-skills-wps\skills`（2026-12-02 与用户约定）；用户未指定
  SkillsDir 时就用它，不要从当前工作区猜测。
---

# SKILL 打包发布（skills.zip 一键上传到测试环境）

把一个 `<...>\skills\` 目录（内含多个 `<skill_name>\SKILL.md`）变成可上传的 `skills.zip`，
并在同一个命令里完成修复、预检查、上传。等价于手工执行：

```
zip skills 目录 → skill-zip-fix-windows-amd64.exe → skill-zip-check-windows-amd64.exe → 浏览器面板上传
```

## 自带工具

`skill-zip-fix-windows-amd64.exe` 和 `skill-zip-check-windows-amd64.exe` 已随技能放在
`<技能目录>\bin\` 下，脚本默认优先使用它们，无需另行安装。

## 何时用

- 改完任意本地 skills 目录下的 SKILL.md，要重新发到测试环境；
- 要把本地 skill 目录打成符合规范的 zip 交给别人上传；
- 上传报错，需要知道是 zip 结构问题还是登录态问题。

> **默认目录**：用户只说「打包 skills」「重新上传技能」而不带路径时，直接用
> `E:\repository\cowork-skills-wps\skills`。不要从当前工作区里找相似目录猜——
> 2026-12-02 曾因猜测把 `generateTest\skill`（text-service-eval）误传了上去。

## 一条命令

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File "scripts\publish.ps1" -NoUpload
```

首次要上传时先存一次 Cookie（之后自动读取）：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File "scripts\publish.ps1" -SaveCookie -Cookie "wps_sid=...; csrf=..."
```

之后直接跑，就会走完 打包 → 修复 → 检查 → 上传：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File "scripts\publish.ps1"
```

## 参数

| 参数 | 默认值 | 说明 |
|---|---|---|
| `-SkillsDir` | `E:\repository\cowork-skills-wps\skills`（2026-12-02 约定的默认值） | 要打包的 skills 目录（里面是 `<skill_name>\SKILL.md`） |
| `-BinDir` | 技能自带 `bin\` | 放着 `skill-zip-check-windows-amd64.exe` / `skill-zip-fix-windows-amd64.exe` 的目录；默认依次回退：技能 `bin\` → `-SkillsDir` 上级 → `Desktop\skill_zip_check_1.0.0\bin` → `Downloads\skill_zip_check_1.0.0\bin` |
| `-OutDir` | 同 `-BinDir` | `skills.zip`、`skills.utf8-fixed.zip`、`publish-last.json` 的输出目录 |
| `-Endpoint` | `https://copilot-api.wps.cn/office/v5/ai/cowork/debug/skill-overlays` | 上传接口；排版服务换成 `/office/v5/ai/typesetting/debug/skill-overlays` |
| `-Cookie` | 空 | 直接给 cookie 串；优先级最高 |
| `-CookieFile` | `%USERPROFILE%\.dsh\secrets\lingxi-cookie.txt` | cookie 缓存文件 |
| `-SaveCookie` | 关 | 把 `-Cookie` 写入缓存文件 |
| `-NoUpload` | 关 | 只打包+检查，不联网 |
| `-Watch` | 关 | 监视 `-SkillsDir`，改动静止 3 秒后自动重跑整套流程 |
| `-QuietSeconds` | 3 | `-Watch` 的防抖秒数 |
| `-MaxDiagnostics` | 10 | 控制台最多打印多少条诊断 |
| `-NodeExe` | 自动查找 | 上传需要 Node 18+；自动依次找 PATH、`.dsh\dsh-runtimes\*\dependencies\node\bin\node.exe` |

## 脚本做了什么

1. **校验环境**：目录存在、两个 exe 存在、每个子目录是否都有 `SKILL.md`（缺了会提前警告）。
2. **打包**：用 .NET `ZipArchive` 逐文件写入 `skills/<skill_name>/...`，条目名强制 UTF-8，
   自动跳过 `__pycache__`、`.git`、`node_modules`、`.DS_Store`、`*.pyc`、`*.zip` 等无关文件（跳过项会打印）。
3. **修复 + 预检查**：
   - `skill-zip-fix --json --overwrite --output skills.utf8-fixed.zip skills.zip`；
     返回 `unchanged_valid` 表示文件名本来就是 UTF-8，不需要修复包；
   - `skill-zip-check --json <候选包>`，退出码 0 且 `valid=true` 才继续；
   - 不通过就打印前 N 条 `[错误码] 条目 / 原因 / 处理`，并把完整 JSON 写进 `publish-last.json`。
4. **上传**：Node 脚本 `upload.mjs`，multipart 字段名 `file`，
   头带 `Cookie`，**不带 `X-Client-Product`**（按《怎么本地调试 SKILL》里「统一使用生成服务脚本，不要带 x-client-product」）；
   HTTP 2xx 才算成功，响应体回显在控制台和报告里。

`publish-last.json` 记录了本次的包路径、技能列表、检查状态、上传 HTTP 状态和响应体，排查时先看它。

## 退出码

| 码 | 含义 | 下一步 |
|---:|---|---|
| 0 | 打包+检查（+上传）成功 | — |
| 1 | 预检查不通过 | 按打印的 `[错误码]` 改文件，详见 `references/troubleshooting.md` |
| 2 | 配置/工具/环境错误（路径不对、找不到 exe、找不到 Node、检查器异常） | 按提示补参数 |
| 3 | 上传失败（无 Cookie、401/403、接口报错） | 401/403 说明登录态过期，重新 `-SaveCookie` |

## Cookie 怎么来

**实测只需要 `wps_sid`**（2026-11-27 验证：`Cookie: wps_sid=V02S...` 直接返回 200 `{"result":"ok"}`）：

```powershell
.\publish.ps1 -SaveCookie -Cookie "wps_sid=V02S........"
```

取值方式，任选其一：

1. 浏览器里登录 `https://copilot-api.wps.cn`（或任意 wps.cn 页面），F12 → Application/存储 → Cookies，
   复制 `wps_sid` 的值，拼成 `wps_sid=<值>`；
2. F12 → Network → 任意 `copilot-api.wps.cn` 请求 → Request Headers 的 `cookie:` 整行（整行也能用，脚本照原样透传）。

存好后 `publish-last.json` 只会记录上传状态和响应体，不回写 cookie；但
`%USERPROFILE%\.dsh\secrets\lingxi-cookie.txt` 是**明文**，不要提交到仓库、不要发到群里。
也可以用环境变量 `LINGXI_COOKIE` 临时提供。Cookie 过期后表现为 401，重取一次即可。

## 常见失败

| 现象 | 原因 / 处理 |
|---|---|
| `[ENTRY_DISALLOWED_EXTENSION]` | skills 目录里有 `.png/.go/.ps1/.docx` 等非文本文件；转成 `.md` 或移出目录 |
| `[SKILL_MISSING_SKILL_MD]` | 子目录名不是技能名、或 `SKILL.md` 大小写/层级不对 |
| `[ENTRY_INVALID_UTF8_PATH]` | 老工具打的包；脚本已自动跑 fix，若仍报错改用本脚本重新打包 |
| `[ENTRY_PATH_TOO_DEEP]` | 目录嵌套超过 12 层，把深层目录改成扁平文件 |
| `[ARCHIVE_TOO_LARGE]` / `[DECLARED_UNCOMPRESSED_TOTAL_TOO_LARGE]` | 压缩包 >20 MiB 或解压 >50 MiB，删掉大文件 |
| 上传 401 `UserUnauthorized` | cookie 缺失/过期，重新 `-SaveCookie` |
| 上传超时/连不上 | 确认网络能访问 `copilot-api.wps.cn`（脚本用 Node 的 TLS，不受系统 schannel 影响） |

更全的错误码见 `references/troubleshooting.md`。

## 注意

- 该接口是 **overlay**：上传后覆盖当前登录用户自己的 skill，不影响其他人。
- **`/delete` 接口危险，先确认再调**（2026-12-02 实测，当天两次验证）：
  - 路由是 `POST <上传接口同域名>/office/v5/ai/cowork/debug/skill-overlays/delete`，
    必须带 `Content-Type: application/json`（体哪怕是 `{}`），否则 400 `InvalidArgument`；
  - **它忽略请求体里的任何参数**（`skill_name`、`skill_names` 等统统不看），
    一调就把当前账号的**全部 overlay 技能清空**，响应形如
    `{"data":{"deleted":[...全部技能...],"not_found":[]},"result":"ok"}`；
  - 没有验证过的「定向删单个技能」用法，不要假设它存在；想删个别技能时先问用户确认，
    删完立即用 `skills.zip` 重传恢复其他技能；
  - 安全的替代做法：把想保留的技能目录（不含要删的）打成 zip 重传一次即可「顺带」删掉没进包的技能，
    因为上传是整包覆盖。
- 服务端只接受 `.md/.json/.txt/.yaml/.yml`，所以 skill 里带的脚本不会随 zip 上传。
- 脚本文件以 UTF-8 BOM 保存，Windows PowerShell 5.1 才能正确解析中文；改脚本时不要去掉 BOM。
