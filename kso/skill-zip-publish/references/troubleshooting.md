# 诊断码与处理

来源：`skill_zip_check_1.0.0` 的 `DIAGNOSTICS.md`（规则集 `skill-overlay-zip-v1`）。
脚本只打印前 N 条，完整内容在 `publish-last.json` 的 `check.diagnostics` 里。

## 输入 / 压缩包

| 错误码 | 含义 | 处理 |
|---|---|---|
| `INPUT_NOT_ACCESSIBLE` | 本地包不存在或不可读 | 检查 `-OutDir`、路径是否有空格/权限 |
| `INPUT_NOT_REGULAR_FILE` | 输入不是普通文件 | 传 `.zip` 文件本身 |
| `ARCHIVE_TOO_LARGE` | zip 超过 20 MiB | 删大文件；压缩包里别塞产物 |
| `ZIP_OPEN_FAILED` | 不是有效 zip / 中央目录损坏 | 重新打包（不要用断点续传/半成品） |
| `ZIP_EMPTY` | 一个条目都没有 | 检查 `-SkillsDir` 是否指到了空目录 |
| `ZIP_CONTAINS_NO_SKILLS` | 没有 `skills/<name>/` 结构 | 打包根目录必须是 `skills`，见 SKILL.md |
| `DECLARED_UNCOMPRESSED_TOTAL_TOO_LARGE` | zip 头声明解压总量超 50 MiB | 删大文件 |
| `ACTUAL_UNCOMPRESSED_TOTAL_TOO_LARGE` | 实际解压超 50 MiB | 同上 |

## 路径 / 结构

| 错误码 | 含义 | 处理 |
|---|---|---|
| `ENTRY_WRONG_ROOT` | 第一层不是精确的 `skills` | 打包时带上 `skills/` 前缀 |
| `ENTRY_FILE_OUTSIDE_SKILL_DIRECTORY` | 文件直接放在 `skills/` 下 | 挪进具体技能目录 |
| `ENTRY_BACKSLASH_PATH` | 条目用了 `\` | 用本脚本打包（强制 `/`） |
| `ENTRY_ABSOLUTE_PATH` | 以 `/` 开头 | 同上 |
| `ENTRY_WINDOWS_DRIVE_PATH` / `ENTRY_WINDOWS_DRIVE_RELATIVE_PATH` | 带盘符 | 同上 |
| `ENTRY_DOT_SEGMENT` / `ENTRY_PARENT_SEGMENT` | 有 `.` / `..` 段 | 同上 |
| `ENTRY_EMPTY_PATH_SEGMENT` | `//` 或多层尾斜杠 | 同上 |
| `ENTRY_NON_CANONICAL_PATH` | 路径未规范化 | 同上 |
| `ENTRY_PATH_TOO_DEEP` | 超过 12 层 | 摊平目录 |
| `ENTRY_INVALID_UTF8_PATH` | 文件名不是合法 UTF-8（GBK 打包的典型症状） | 脚本会自动跑 `skill-zip-fix`；仍失败就用本脚本重新打包 |
| `ENTRY_NUL_IN_PATH` / `ENTRY_EMPTY_PATH` | 路径含 NUL / 空 | 重新打包 |
| `DUPLICATE_ZIP_PATH` | 重复路径 | 清理重复文件（大小写不同的同名文件也算冲突源） |
| `PATH_NESTED_BELOW_FILE` | 某文件又被当成父目录 | 重命名冲突项 |
| `ENTRY_SKILLS_ROOT_NOT_DIRECTORY` | `skills` 是文件 | 删掉同名文件 |
| `ENTRY_UNSAFE_ROOT_PATH` | 根路径不安全 | 重新打包 |

## 技能名 / SKILL.md

| 错误码 | 含义 | 处理 |
|---|---|---|
| `SKILL_MISSING_SKILL_MD` | 技能目录没有精确的 `SKILL.md` | 注意大小写；别放成 `skill.md` / `SKILL.md/` |
| `SKILL_NAME_EMPTY` | 目录名为空/全空白 | 重命名 |
| `SKILL_NAME_NON_CANONICAL` | 名称首尾有空格 | 去掉空格 |
| `SKILL_NAME_UNSAFE` | 不是安全单层目录名 | 去掉 `/`、`\`、控制字符 |
| `SKILL_NAME_WINDOWS_DRIVE` | 名称像 `C:` | 重命名 |

## 文件类型 / 内容

| 错误码 | 含义 | 处理 |
|---|---|---|
| `ENTRY_DISALLOWED_EXTENSION` | 扩展名不在 `.md/.json/.txt/.yaml/.yml` | 转成允许的文本格式，或移出 skills 目录 |
| `ENTRY_SYMBOLIC_LINK` / `ENTRY_SPECIAL_FILE` | 符号链接/特殊文件 | 换成普通文件 |
| `ENTRY_CRC_MISMATCH` | CRC 校验失败 | 包损坏，重新打包 |
| `ENTRY_UNCOMPRESSED_SIZE_MISMATCH` | 头声明大小与实际不符 | 重新打包 |
| `ENTRY_CONTENT_OPEN_FAILED` / `ENTRY_CONTENT_READ_FAILED` | 压缩算法不支持/加密/读取失败 | 用标准 deflate 重新压缩，别加密 |
| `ENTRY_INVALID` | zip 库无法解析条目 | 重新打包 |

## 上传阶段

| 现象 | 处理 |
|---|---|
| HTTP 401 / `UserUnauthorized` / `v7code 401020001` | cookie 缺失或过期：重新复制 request header 的 cookie，`-SaveCookie` 保存 |
| HTTP 403 | 账号无该接口权限，确认是内测/白名单账号 |
| HTTP 413 | 包太大，服务端先于预检查拒绝 |
| 网关 502/504 | 重试；仍失败则确认网络与 `copilot-api.wps.cn` 是否可达 |
| 上传成功但行为没变 | overlay 按用户生效；重开一次会话/刷新页面再验证 |

## `/delete` 接口（2026-12-02 实测）

| 现象 | 原因 / 处理 |
|---|---|
| 不带 `Content-Type: application/json` 或不带合法 JSON 体时返回 400 `InvalidArgument`（v7code 400000007） | 接口要求 JSON 请求头/体，哪怕是 `{}` 也行（2026-12-02 18:20 实测：`{}` + application/json → 200 全清；无 CT → 400） |
| `POST .../skill-overlays/delete` 返回 200，但 `deleted` 里是**全部**技能而不是指定的那一个 | 接口**忽略请求体参数**（`skill_name` / `skill_names` 都不看），无条件清空当前账号的全部 overlay。立即用 `skills.zip` 重传想保留的技能即可恢复；没有参数化定向删除的用法 |
| `GET .../skill-overlays` 或 `GET .../delete?skill_name=...` 返回 404 `v7code 404000001` | 这两个路由不存在，属于探测时的正常现象；delete 只有 POST 这一种 |
| 想删掉某一个技能 | 不要调 `/delete`（会全清）。把**不包含**该技能的 skills.zip 重传一次，整包覆盖即等效删除 |
