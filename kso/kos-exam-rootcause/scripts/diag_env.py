# -*- coding: utf-8 -*-
"""环境/工具故障诊断：扫机评报告，判断这一题是「模型没做」还是「环境坏了」。

用法：
    python scripts/diag_env.py <report.txt> [<report.txt> ...]
    python scripts/diag_env.py <目录>            # 目录下所有 *_Qxx.txt
    python scripts/diag_env.py - <report.txt>    # 附带 JSON 输出

输出四件事：会话状态 / 命令数 / 关键产物 / 工具报错，最后给一行结论：
    [环境可疑] / [提交失败] / [正常]

判定规则（命中任一即环境可疑）：
    1) 会话状态含「提前退出」「超时」「timeout」
    2) command_count 有值且 < 25，或 reply_ready_signal=false
    3) created_files 缺「题目 expected_files 里的产物」——脚本只报缺省提示，交给人工确认
    4) 会话内容出现工具自伤关键词：python_cell_exec 失败、Python execution failing、
       「1 个空段落」、CST_SCHEMA_CHILD_INVALID、Function excute faild、is not a function
"""
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import koslib as K  # noqa: E402


def read(p: Path) -> str:
    return p.read_text(encoding="utf-8", errors="replace")


def section(text: str, title: str) -> str:
    m = re.search(r"^=+ " + re.escape(title) + r" =+\s*$", text, re.M)
    if not m:
        return ""
    rest = text[m.end():]
    nxt = re.search(r"^=+ .+ =+\s*$", rest, re.M)
    return rest[:nxt.start()] if nxt else rest


def kv(block: str, key: str) -> str:
    m = re.search(rf"^\s*{re.escape(key)}:\s*(.+)$", block, re.M)
    return m.group(1).strip() if m else ""


TOOL_HURTS = [
    ("python_cell_exec 报错", r"python_cell_exec.*?(error|fail|失败)|Python execution failing"),
    ("wps_read 读空", r"1 个空段落|read.*?empty|overview.*?空"),
    ("schema 整笔回滚", r"CST_SCHEMA_CHILD_INVALID"),
    ("接口不存在/报错", r"Function excute faild|is not a function|Readonly"),
    ("回复截断/超时", r"reply_wait_timeout|timeout|超时"),
]

# 弱信号：只做提示，不改变结论（这些也可能只是模型自己的叙述）
WEAK_HINTS = [
    ("提到沙箱/Python 环境", r"沙箱|Python 环境|测试环境|环境不可用"),
    ("反复重试环境", r"重试环境|环境恢复|重新打开文档"),
]


def analyze(p: Path) -> dict:
    t = read(p)
    conv = section(t, "会话内容")
    diag = section(t, "完成度诊断")
    # 得分/满分/会话状态统一走 koslib.parse_report（报告头行解析单一来源，
    # 与 2_failures / metrics 完全同口径；旧的手写 kv 正则遇格式微调会静默读不到）
    rep = K.parse_report(p)
    score, full = rep["score"], rep["full"]
    session_state = rep["session_state"] or ""

    cmd = kv(diag, "command_count")
    created = kv(diag, "created_files")
    modified = kv(diag, "modified_files")
    ready = kv(diag, "reply_ready_signal")
    diag_code = kv(diag, "diagnostic_code")
    failed_submit = "评测提交失败" in t
    partial_submit = "部分答题文件提交失败" in t
    score_line = "?" if score is None else f"{score:g}"
    no_score = score is None
    full_score = False
    if score is not None and full:
        full_score = score >= full - 1e-6

    hurts = [label for label, pat in TOOL_HURTS if re.search(pat, conv, re.I)]
    hints = [label for label, pat in WEAK_HINTS if re.search(pat, conv, re.I) and label not in hurts]

    reasons = []
    if re.search(r"提前退出|超时|timeout", session_state, re.I):
        reasons.append(f"会话状态: {session_state}")
    try:
        low_cmd = cmd and int(cmd) < 25
    except ValueError:
        low_cmd = False
    if low_cmd and not full_score:
        hints.append(f"命令数偏少且未做满: {cmd}（{score_line or '无分'}）——小分值题正常，仅提示")
    if ready.lower() == "false":
        reasons.append("reply_ready_signal=false")
    if hurts:
        reasons.append("工具自伤: " + "、".join(hurts))

    # 环境证据优先：有工具自伤/提前退出时，即便同时存在提交失败，也先归环境
    if reasons:
        verdict = "环境可疑"
        if failed_submit:
            reasons.append("（同时存在提交失败，属环境后果，不单独计）")
    elif failed_submit and no_score:
        verdict = "提交失败"
        reasons.append("评分未成功：答卷未能被评分服务端下载" if partial_submit
                       else "评分请求失败，见报告「评测提交失败」段")
    elif partial_submit:
        verdict = "部分文件未提交"
        reasons.append("部分 expected_files 缺失，已用其余文件评分；缺的产物本身也是模型侧信号")
    else:
        verdict = "正常"

    return {
        "report": str(p),
        "question": p.stem.split("_")[-1],
        "verdict": verdict,
        "session_state": session_state,
        "command_count": cmd,
        "diagnostic_code": diag_code,
        "created_files": created,
        "modified_files": modified,
        "score": score_line,
        "failed_submit": failed_submit,
        "reasons": reasons,
        "hints": hints,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="+")
    ap.add_argument("-j", "--json", action="store_true", help="额外输出 JSON")
    a = ap.parse_args()

    files = []
    for raw in a.paths:
        p = Path(raw)
        if p.is_dir():
            files += sorted(p.glob("*_Q*.txt"))
        elif p.is_file():
            files.append(p)
    if not files:
        print("没有找到报告文件")
        return

    out = []
    for p in files:
        r = analyze(p)
        out.append(r)
        print(f"{r['question']:<5} {r['verdict']:<6} 得分={r['score'] or '?':<10} "
              f"命令数={r['command_count'] or '?':<5} 状态={r['session_state'] or '?'}")
        if r["created_files"]:
            print(f"        产物={r['created_files']}")
        for why in r["reasons"]:
            print(f"        ! {why}")
        for h in r.get("hints") or []:
            print(f"        ? {h}（弱信号，仅提示）")
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))

    bad = [r for r in out if r["verdict"] != "正常"]
    print(f"\n共 {len(out)} 题：正常 {len(out) - len(bad)}，环境可疑/提交失败 {len(bad)}")


if __name__ == "__main__":
    sys.exit(main())
