---
name: fantasy-s3-download
description: >-
  从金山 Fantasy S3 平台下载文件或目录，使用 krepo_v2 的授权体系（fantasy-token + S3 AK/SK）。
  当用户提到下载 S3 文件、下载 DLL、下载 PDB、下载构建产物、Fantasy S3、
  wps_package bucket、fs.dig.kso.net 链接、或需要从内部存储下载文件时触发。
---

# Fantasy S3 下载器

## 概述

通过 krepo_v2 的授权体系从金山内部 S3 存储平台下载文件。

**前置条件**: 用户已执行过 `krepo-ng resetauth` 完成统一认证授权。

## 授权链路

```
~/.krepo/config2.cfg (fantasy-token, Base64 存储)
  → WGS API 获取 S3 AK/SK (双重 Base64 解码)
    → HMAC-SHA256 签名 S3 请求
      → 预签名 URL → HTTP 下载
```

## URL 格式

Fantasy S3 URL 格式:
```
https://fs.dig.kso.net/#/s3/bucket/{bucket_name}/{file_path}
```

解析方式: `re.match(r".*/bucket/([^/]+)/(.*?)/?$", url)` → (bucket, path)

## 已知 Bucket 权限

| Bucket | krepo AK/SK 权限 | 说明 |
|--------|-----------------|------|
| `wps_package` | 有 | 构建产物 (DLL 等) |
| SDK/3rd/Bundle buckets | 有 | krepo 标准下载 |
| `wps_symbol` | 无 | PDB 符号文件 (需浏览器下载) |

## 使用方式

### 方式一：调用独立脚本

脚本位置: `~/.cursor/skills/fantasy-s3-download/scripts/ks3dl.py`

```bash
# 下载单个文件
python ~/.cursor/skills/fantasy-s3-download/scripts/ks3dl.py "<S3_URL>"

# 下载到指定路径
python ~/.cursor/skills/fantasy-s3-download/scripts/ks3dl.py "<S3_URL>" -o <输出路径>

# 下载整个目录
python ~/.cursor/skills/fantasy-s3-download/scripts/ks3dl.py "<S3_URL>" --dir -o <输出目录>
```

### 方式二：在 Python 代码中直接调用

```python
import sys
sys.path.insert(0, os.path.expanduser("~/.cursor/skills/fantasy-s3-download/scripts"))
from ks3dl import S3Client, parse_s3_url

client = S3Client()
client.init_credentials()

bucket, path = parse_s3_url(url)
# 单文件
client.download_file(bucket, path, output_path)
# 目录
client.download_dir(bucket, dir_path, output_dir)
```

### 方式三：在 Agent 中内联执行

当其他 Skill 或 Agent 需要下载 S3 文件时，直接用 Shell 工具执行：

```bash
python "C:\Users\yangyue\.cursor\skills\fantasy-s3-download\scripts\ks3dl.py" "<URL>" -o "<输出路径>"
```

## 错误处理

| 错误信息 | 原因 | 解决方案 |
|---------|------|---------|
| `token 已失效` | 授权过期 | 执行 `krepo-ng resetauth` |
| `权限不足` | AK/SK 无该 bucket 权限 | 换浏览器手动下载或联系管理员 |
| `获取 S3 密钥失败` | 网络或配置问题 | 检查 `~/.krepo/config2.cfg` |
| `HTTP 404` | 文件不存在 | 确认 URL 路径正确 |

## 配置文件

路径: `~/.krepo/config2.cfg` (INI 格式)

关键字段:
- `[Auth] token` — Base64 编码的 fantasy-token
- `[Http] s3_host` — S3 网关 (默认 `s3.dig.kso.net`)
- `[Http] wgs_host` — WGS 平台 (默认 `gs.dig.kso.net`)
