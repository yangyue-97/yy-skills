"""
检测文件编码和换行符类型，输出 JSON 到 stdout。
用法: python detect_encoding.py <file_path>
"""
from __future__ import annotations

import json
import os
import sys

BOM_TABLE = (
    (b"\xef\xbb\xbf", "utf-8-sig", 3),
    (b"\xff\xfe",      "utf-16-le", 2),
    (b"\xfe\xff",      "utf-16-be", 2),
)


def detect(file_path: str) -> dict:
    raw = _read_raw(file_path)
    encoding, has_bom, bom_len = _detect_bom(raw)
    if not has_bom:
        encoding = "utf-8" if _is_valid_utf8(raw) else "gbk"
    line_ending = _detect_line_ending(raw[bom_len:])
    return {
        "file": os.path.abspath(file_path),
        "encoding": encoding,
        "has_bom": has_bom,
        "line_ending": line_ending,
    }


def _read_raw(path: str) -> bytes:
    if not os.path.isfile(path):
        print(json.dumps({"error": f"File not found: {path}"}))
        sys.exit(1)
    with open(path, "rb") as f:
        return f.read()


def _detect_bom(raw: bytes) -> tuple[str, bool, int]:
    for sig, enc, length in BOM_TABLE:
        if raw.startswith(sig):
            return enc, True, length
    return "utf-8", False, 0


def _is_valid_utf8(raw: bytes) -> bool:
    try:
        raw.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


def _detect_line_ending(data: bytes) -> str:
    crlf = data.count(b"\r\n")
    lf = data.count(b"\n") - crlf
    cr = data.count(b"\r") - crlf
    if crlf + lf + cr == 0:
        return "CRLF"
    return max(("CRLF", "LF", "CR"), key=lambda k: {"CRLF": crlf, "LF": lf, "CR": cr}[k])


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <file_path>", file=sys.stderr)
        sys.exit(1)
    print(json.dumps(detect(sys.argv[1]), ensure_ascii=False, indent=2))
