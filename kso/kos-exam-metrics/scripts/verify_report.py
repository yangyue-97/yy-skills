#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""verify_report — 校验入口：按报告形态挑校验器并转发，✗ 汇总成非零退出码。

默认（推荐）`verify_env_report.py`：通用校验器，环境数不限，报告每个数字回查
`kos_env_stats.py` 的 JSON。需要 `--stats`（生成报告用的同一份 json，可多个）。

`--checker 4env` 用旧的 `verify_report_table_4env.py`：只认识 2026-09 的标准四环境
报告（写死 4 bundle/100 题/Q08/Q40 口径），仅作历史回归样例保留。

用法：
    python verify_report.py <报告.md> --stats env_stats.json [--stats more.json] [--buckets ...]
    python verify_report.py <报告.md> --checker 4env          # legacy
退出码：0 全绿；1 有 ✗；2 用法错误。
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

DEFAULT_CHECKER = "verify_env_report.py"


def main() -> int:
    argv = sys.argv[1:]
    checker_name = DEFAULT_CHECKER
    if "--checker" in argv:
        i = argv.index("--checker")
        if i + 1 >= len(argv):
            print("用法: python verify_report.py <报告.md> --checker 4env")
            return 2
        val = argv[i + 1]
        checker_name = "verify_report_table_4env.py" if val == "4env" else val
        argv = argv[:i] + argv[i + 2:]
    if not argv:
        print("用法: python verify_report.py <报告.md> [--stats env_stats.json ...] [--checker 4env]")
        return 2

    here = Path(__file__).resolve().parent
    checker = here / checker_name
    if not checker.is_file():
        print(f"[verify] 找不到校验器：{checker}")
        return 2
    if checker_name == DEFAULT_CHECKER and "--stats" not in argv:
        print("[verify] 通用校验器需要 --stats <env_stats.json>（生成报告用的那份）")
        return 2

    r = subprocess.run(
        [sys.executable, "-X", "utf8", str(checker), *argv],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    out = (r.stdout or "") + (r.stderr or "")
    print(out.rstrip())

    # 判定以子进程退出码为准（两代校验器 rc 都可靠）；✗ 计数仅作显示。
    # 注意别把「✗ 0」这类总结行数进去——只数真正的失败行（行首两个空格 + ✗）。
    bad = sum(1 for ln in out.splitlines() if ln.strip().startswith("✗"))
    if r.returncode in (0, 1):
        failed = bool(r.returncode) or bad > 0
    else:
        failed = True
    print(f"\n[verify] {'FAIL' if failed else 'PASS'}（子进程 rc={r.returncode}，失败行 {bad}）")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
