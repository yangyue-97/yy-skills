"""
按指定编码和换行符复原文件。
用法: python restore_encoding.py <file_path> --encoding <enc> --line-ending <CRLF|LF|CR> [--bom]
"""
from __future__ import annotations

import argparse
import json
import os
import sys

BOM_TABLE = (
    (b"\xef\xbb\xbf", "utf-8",    3),
    (b"\xff\xfe",      "utf-16-le", 2),
    (b"\xfe\xff",      "utf-16-be", 2),
)

LINE_ENDING_MAP = {"CRLF": "\r\n", "LF": "\n", "CR": "\r"}


def restore(file_path: str, encoding: str, line_ending: str, bom: bool) -> dict:
    text = _read_as_text(file_path)
    text = _normalize_eol(text, line_ending)
    _write_encoded(file_path, text, encoding, bom)
    return {
        "file": os.path.abspath(file_path),
        "encoding": encoding,
        "has_bom": bom,
        "line_ending": line_ending,
        "restored": True,
    }


def _read_as_text(path: str) -> str:
    with open(path, "rb") as f:
        raw = f.read()
    for sig, enc, length in BOM_TABLE:
        if raw.startswith(sig):
            return raw[length:].decode(enc, errors="replace")
    for enc in ("utf-8", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _normalize_eol(text: str, target: str) -> str:
    unified = text.replace("\r\n", "\n").replace("\r", "\n")
    return unified.replace("\n", LINE_ENDING_MAP[target])


def _write_encoded(path: str, text: str, encoding: str, bom: bool) -> None:
    enc = encoding.lower().replace("-", "").replace("_", "")
    if enc in ("utf8sig", "utf8bom") or (bom and enc == "utf8"):
        data = text.encode("utf-8-sig")
    elif bom and enc == "utf16le":
        data = b"\xff\xfe" + text.encode("utf-16-le")
    elif bom and enc == "utf16be":
        data = b"\xfe\xff" + text.encode("utf-16-be")
    else:
        data = text.encode(encoding)
    with open(path, "wb") as f:
        f.write(data)


def main():
    ap = argparse.ArgumentParser(description="Restore file encoding and line endings")
    ap.add_argument("file")
    ap.add_argument("--encoding", required=True)
    ap.add_argument("--line-ending", required=True, choices=["CRLF", "LF", "CR"])
    ap.add_argument("--bom", action="store_true")
    args = ap.parse_args()

    if not os.path.isfile(args.file):
        print(json.dumps({"error": f"File not found: {args.file}"}))
        sys.exit(1)

    result = restore(args.file, args.encoding, args.line_ending, args.bom)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
