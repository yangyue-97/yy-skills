# wps-linux-features Linux特性详细说明

本文件为 SKILL.md 中[平台特性]中[Linux特性]模块提供好/坏代码对比。
[详细规则]中所有子项皆标记为[CRITICAL]，如果子项自己标记为[WARNING]或[SUGGESTION]，则按照子项自己标记的严重程度输出。

# 详细规则

## R1 代码文件名必须全部为小写
Windows平台对文件名大小写不敏感，而Linux对文件名大小写敏感。否则会找不到文件

## R2 文件编码格式必须为UTF-8 BOM编码[SUGGESTION]
新增文件必须为UTF-8 BOM编码，如果修改文件，则需要将文件编码格式转换为UTF-8 BOM编码。

## R3 include头文件路径时要用"/"。不要用"\"，不要使用"//"
