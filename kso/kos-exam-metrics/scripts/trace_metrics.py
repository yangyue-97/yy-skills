#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""trace_metrics — 从 Unified Tracing 导出的 span-list 计算行为指标。

输入：目录下的 *.txt（每个文件是一条 trace 的 span JSON 数组，fetch-trace-cli 导出格式）
输出：metrics.json（逐题 + 汇总）+ 可选 markdown 摘要

四类口径：
  1. 调用量   工具调用次数（按 gen_ai.tool.call.id 去重，同时给出去重前）
  2. 循环/重复 相同 (工具名, 入参) 出现 >=2 次的签名
  3. 模型分布  gen_ai.request.model
  4. token    输入/输出/缓存 token，可选按单价折算成本

用法：
  python trace_metrics.py --dir traces_L2L1 --out out/metrics.json --md out/metrics.md
  python trace_metrics.py --dir "1013=traces_L2L1" --dir "1016=traces_L2L1_1016" --md out/cmp.md
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import statistics as st
import sys
from pathlib import Path
from typing import Any

ERR_HINTS = ('"error"', "isSuccess\":false", "isSuccess: false", "失败", "Error", "error:")


def tag_map(span: dict) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for t in span.get("tags") or []:
        if isinstance(t, dict) and isinstance(t.get("key"), str):
            out[t["key"]] = t.get("value")
    return out


def as_num(v: Any) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def sig_of(name: str, raw_input: Any) -> str:
    """入参归一化成短签名：只保留前 2KB + sha1 前 8 位，避免长脚本撑爆内存。"""
    text = str(raw_input or "").strip()
    digest = hashlib.sha1(text[:2048].encode("utf-8", "replace")).hexdigest()[:8]
    return f"{name}#{digest}"


def analyze(spans: list[dict], price_in: float | None = None,
            price_out: float | None = None) -> dict[str, Any]:
    tools = collections.Counter()
    tool_err = collections.Counter()
    sigs = collections.Counter()
    models = collections.Counter()
    finish = collections.Counter()
    statuses = collections.Counter()
    ops = collections.Counter()

    seq: list[str] = []
    tool_spans = 0
    dedup_skipped = 0
    seen_ids: set[str] = set()
    chat = {"calls": 0, "in": 0, "out": 0, "cache": 0, "ttft": [], "dur": 0.0}
    turns = 0
    start = end = None
    err_descrs: list[str] = []

    for s in spans:
        op = str(s.get("operationName") or "")
        ops[op] += 1
        tg = tag_map(s)
        dur = (as_num(s.get("duration")) or 0.0) / 1e6

        stt = as_num(s.get("startTime"))
        if stt is not None:
            start = stt if start is None else min(start, stt)
            if s.get("duration"):
                en = stt + (as_num(s.get("duration")) or 0)
                end = en if end is None else max(end, en)

        code = str(tg.get("otel.status_code") or "")
        if code:
            statuses[code] += 1
            if code.upper() not in ("OK", "UNSET"):
                err_descrs.append(f"{op}: {str(tg.get('otel.status_description') or '')[:160]}")

        if op.startswith("execute_tool"):
            tool_spans += 1
            cid = str(tg.get("gen_ai.tool.call.id") or "")
            if cid:
                if cid in seen_ids:      # 同一调用在多个 span 重复出现
                    dedup_skipped += 1
                    continue
                seen_ids.add(cid)
            name = str(tg.get("gen_ai.tool.name") or op[len("execute_tool"):].strip() or "?")
            tools[name] += 1
            seq.append(name)
            out_txt = str(tg.get("gen_ai.tool.output") or "")
            if any(k in out_txt for k in ERR_HINTS):
                tool_err[name] += 1
            raw_in = str(tg.get("gen_ai.tool.input") or "").strip()
            # 入参为空时无法判断「同一调用」，不计入循环签名（如 web_search 不带 query）
            if raw_in:
                sigs[sig_of(name, raw_in)] += 1

        elif op.startswith("chat") or op == "chat":
            if tg.get("gen_ai.operation.name") == "chat" and "gen_ai.usage.input_tokens" in tg:
                chat["calls"] += 1
                chat["in"] += int(tg.get("gen_ai.usage.input_tokens") or 0)
                chat["out"] += int(tg.get("gen_ai.usage.output_tokens") or 0)
                chat["cache"] += int(tg.get("gen_ai.usage.cache_read.input_tokens") or 0)
                tt = as_num(tg.get("gen_ai.client.time_to_first_token"))
                if tt is not None:
                    chat["ttft"].append(tt)
                chat["dur"] += dur
                models[str(tg.get("gen_ai.request.model") or "?")] += 1
                finish[str(tg.get("gen_ai.response.finish_reasons") or "")] += 1

        elif op.startswith("agent_turn"):
            turns += 1

    loops = {k: v for k, v in sigs.items() if v >= 2}
    cost = None
    if price_in is not None and price_out is not None:
        cost = round((chat["in"] - chat["cache"]) / 1e6 * price_in
                     + chat["cache"] / 1e6 * (price_in * 0.1)
                     + chat["out"] / 1e6 * price_out, 4)

    return {
        "spans": len(spans),
        "turns": turns,
        "llm_calls": chat["calls"],
        "in_tokens": chat["in"],
        "out_tokens": chat["out"],
        "cache_tokens": chat["cache"],
        "total_tokens": chat["in"] + chat["out"],
        "ttft_mean": round(st.mean(chat["ttft"]), 2) if chat["ttft"] else None,
        "llm_dur_s": round(chat["dur"], 1),
        "total_s": round((end - start) / 1e6, 1) if start and end else None,
        "tool_spans": tool_spans,
        "dedup_skipped": dedup_skipped,
        "tool_calls": sum(tools.values()),
        "tool_errors": sum(tool_err.values()),
        "loop_signatures": len(loops),
        "loop_calls": sum(v for v in loops.values()),
        "tools": dict(tools.most_common()),
        "tool_errors_by_name": dict(tool_err.most_common()),
        "models": dict(models.most_common()),
        "finish": dict(finish.most_common()),
        "status_codes": dict(statuses.most_common()),
        "tool_seq": ">".join(seq),
        "loops": dict(sorted(loops.items(), key=lambda kv: -kv[1])[:20]),
        "err_descr": err_descrs[:6],
        "cost": cost,
    }


def aggregate(rows: list[dict]) -> dict[str, Any]:
    def vals(key: str) -> list[float]:
        return [r[key] for r in rows if isinstance(r.get(key), (int, float))]

    tools: collections.Counter = collections.Counter()
    errs: collections.Counter = collections.Counter()
    models: collections.Counter = collections.Counter()
    for r in rows:
        tools.update(r.get("tools") or {})
        errs.update(r.get("tool_errors_by_name") or {})
        models.update(r.get("models") or {})

    total_calls = sum(r.get("tool_calls", 0) for r in rows)
    total_err = sum(r.get("tool_errors", 0) for r in rows)
    return {
        "traces": len(rows),
        "spans": sum(r.get("spans", 0) for r in rows),
        "tool_calls": total_calls,
        "tool_errors": total_err,
        "tool_error_rate": round(total_err / total_calls, 4) if total_calls else None,
        "llm_calls": sum(r.get("llm_calls", 0) for r in rows),
        "in_tokens": sum(r.get("in_tokens", 0) for r in rows),
        "out_tokens": sum(r.get("out_tokens", 0) for r in rows),
        "cache_tokens": sum(r.get("cache_tokens", 0) for r in rows),
        "cost": round(sum(r["cost"] for r in rows if r.get("cost") is not None), 4) or None,
        "turns_mean": round(st.mean(vals("turns")), 1) if vals("turns") else None,
        "tool_calls_mean": round(st.mean(vals("tool_calls")), 1) if vals("tool_calls") else None,
        "total_s_mean": round(st.mean(vals("total_s")), 1) if vals("total_s") else None,
        "traces_with_loops": sum(1 for r in rows if r.get("loop_signatures")),
        "loop_signatures": sum(r.get("loop_signatures", 0) for r in rows),
        "tools": dict(tools.most_common(20)),
        "tool_errors_by_name": dict(errs.most_common(10)),
        "models": dict(models.most_common()),
    }


def load_dir(path: Path) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for f in sorted(path.glob("*.txt")):
        try:
            data = json.loads(f.read_text(encoding="utf-8", errors="replace"))
        except json.JSONDecodeError:
            print(f"[跳过] {f.name}: 不是 span JSON", file=sys.stderr)
            continue
        if isinstance(data, dict) and isinstance(data.get("spans"), list):
            data = data["spans"]
        if not isinstance(data, list):
            print(f"[跳过] {f.name}: 顶层不是数组", file=sys.stderr)
            continue
        out[f.stem] = data
    return out


def render_md(runs: dict[str, dict[str, Any]], label: str) -> str:
    lines = [f"# 行为指标：{label}", ""]
    lines.append("| 指标 | " + " | ".join(runs) + " |")
    lines.append("| --- | " + " | ".join("---" for _ in runs) + " |")
    fields = [
        ("trace 数", "traces"), ("span 数", "spans"), ("轮次均值", "turns_mean"),
        ("工具调用", "tool_calls"), ("调用均值", "tool_calls_mean"),
        ("工具错误", "tool_errors"), ("错误率", "tool_error_rate"),
        ("有循环的 trace", "traces_with_loops"), ("循环签名数", "loop_signatures"),
        ("输入 token", "in_tokens"), ("输出 token", "out_tokens"),
        ("缓存 token", "cache_tokens"), ("总耗时均值(s)", "total_s_mean"),
    ]
    for name, key in fields:
        cells = []
        for run in runs:
            v = runs[run].get(key)
            cells.append("—" if v is None else str(v))
        lines.append(f"| {name} | " + " | ".join(cells) + " |")

    lines += ["", "## 工具分布（top 10）", ""]
    for run, agg in runs.items():
        tops = list(agg["tools"].items())[:10]
        lines.append(f"- **{run}**：" + "；".join(f"{k} × {v}" for k, v in tops) if tops else f"- **{run}**：无")
    lines += ["", "## 模型分布", ""]
    for run, agg in runs.items():
        lines.append(f"- **{run}**：" + ("；".join(f"{k} × {v}" for k, v in agg["models"].items()) or "无"))
    return "\n".join(lines) + "\n"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="统计 trace 行为指标（调用量/循环/模型/token）")
    p.add_argument("--dir", action="append", default=[], metavar="[名称=]目录",
                   help="trace 目录，可重复；支持 名称=目录")
    p.add_argument("--file", action="append", default=[], help="单个 trace 文件，可重复")
    p.add_argument("--out", default=None, help="metrics.json 输出路径")
    p.add_argument("--md", default=None, help="markdown 摘要输出路径")
    p.add_argument("--price-in", type=float, default=None, help="输入 token 单价（元/百万）")
    p.add_argument("--price-out", type=float, default=None, help="输出 token 单价（元/百万）")
    p.add_argument("--top", type=int, default=10, help="摘要里展示的条目数")
    return p


def main() -> int:
    args = build_parser().parse_args()
    sources: list[tuple[str, dict[str, list[dict]]]] = []

    for spec in args.dir:
        name, _, path = spec.partition("=")
        if not path:
            name, path = Path(spec).name, spec
        d = Path(path)
        if not d.is_dir():
            print(f"[错误] 目录不存在：{d}", file=sys.stderr)
            return 2
        sources.append((name, load_dir(d)))

    if args.file:
        files = {}
        for f in args.file:
            p = Path(f)
            files[p.stem] = json.loads(p.read_text(encoding="utf-8", errors="replace"))
        sources.append(("files", files))

    if not sources:
        print("至少给一个 --dir 或 --file", file=sys.stderr)
        return 2

    report: dict[str, Any] = {}
    for name, traces in sources:
        rows = {}
        for tid, spans in traces.items():
            try:
                rows[tid] = analyze(spans, args.price_in, args.price_out)
            except Exception as exc:  # noqa: BLE001
                print(f"[失败] {name}/{tid}: {type(exc).__name__}: {exc}", file=sys.stderr)
        agg = aggregate(list(rows.values()))
        report[name] = {"summary": agg, "traces": rows}

    text = json.dumps(report, ensure_ascii=False, indent=1)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"已写出 {args.out}（{len(text)} 字节）")
    else:
        print(text)

    if args.md:
        md = render_md({k: v["summary"] for k, v in report.items()},
                       " vs ".join(report))
        Path(args.md).parent.mkdir(parents=True, exist_ok=True)
        Path(args.md).write_text(md, encoding="utf-8")
        print(f"已写出 {args.md}")

    for name, data in report.items():
        s = data["summary"]
        print(f"[{name}] traces={s['traces']} tools={s['tool_calls']} "
              f"err={s['tool_errors']} loops={s['loop_signatures']} "
              f"in={s['in_tokens']} out={s['out_tokens']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
