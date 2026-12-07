---
name: preserve-file-encoding
description: >
  保护文件编码和换行符，确保修改文件时不改变原有编码和换行符类型。
  修改前自动检测并记录编码（UTF-8/GBK/UTF-16等）、BOM、换行符（CRLF/LF/CR），
  修改后自动复原。新文件默认 UTF-8-BOM + CRLF。
  当修改任何文本文件、编辑代码、批量替换内容时触发。
---

# 保护文件编码和换行符

## 核心规则

1. **修改文件前**：运行检测脚本，**记住**输出的编码信息
2. **修改文件后**：将记住的编码信息作为参数传给复原脚本
3. **新建文件**：创建后运行复原脚本，使用默认值 `--encoding utf-8-sig --line-ending CRLF --bom`

## 工作流程

### 修改已有文件

**Step 1 — 修改前检测**（对每个即将修改的文件执行）：

```bash
python ~/.cursor/skills/preserve-file-encoding/scripts/detect_encoding.py "<file_path>"
```

输出示例：
```json
{
  "file": "C:\\project\\src\\main.cpp",
  "encoding": "utf-8-sig",
  "has_bom": true,
  "line_ending": "CRLF"
}
```

**记住这些输出值**，不会生成任何本地文件。

**Step 2 — 正常修改文件**

使用 StrReplace / Write 等工具修改文件内容。

**Step 3 — 修改后复原**（用记住的值作为参数）：

```bash
python ~/.cursor/skills/preserve-file-encoding/scripts/restore_encoding.py "<file_path>" --encoding <encoding> --line-ending <line_ending> [--bom]
```

参数说明：
- `--encoding`：Step 1 输出的 `encoding` 值
- `--line-ending`：Step 1 输出的 `line_ending` 值（CRLF / LF / CR）
- `--bom`：仅当 Step 1 输出 `has_bom: true` 时添加此标志

示例（根据上面的检测结果）：
```bash
python ~/.cursor/skills/preserve-file-encoding/scripts/restore_encoding.py "C:\project\src\main.cpp" --encoding utf-8-sig --line-ending CRLF --bom
```

### 新建文件

创建文件后执行（默认 UTF-8-BOM + CRLF）：
```bash
python ~/.cursor/skills/preserve-file-encoding/scripts/restore_encoding.py "<file_path>" --encoding utf-8-sig --line-ending CRLF --bom
```

### 批量操作

修改多个文件时，先逐个检测并记住每个文件的信息，修改完成后逐个复原：

```bash
# 批量检测（记住每个文件的输出）
python ~/.cursor/skills/preserve-file-encoding/scripts/detect_encoding.py "file1.cpp"
python ~/.cursor/skills/preserve-file-encoding/scripts/detect_encoding.py "file2.h"

# ... 执行修改 ...

# 批量复原（用各自记住的参数）
python ~/.cursor/skills/preserve-file-encoding/scripts/restore_encoding.py "file1.cpp" --encoding utf-8-sig --line-ending CRLF --bom
python ~/.cursor/skills/preserve-file-encoding/scripts/restore_encoding.py "file2.h" --encoding utf-8 --line-ending LF
```

## 依赖

- Python 3.10+（无第三方依赖）

## 注意事项

- 仅对文本文件执行，不要对二进制文件运行
- Windows 路径需用引号包裹
