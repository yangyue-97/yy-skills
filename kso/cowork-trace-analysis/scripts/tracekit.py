#!/usr/bin/env python3
"""Cowork (lingxiclaw) session-level trace analysis CLI."""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

TRACE_FILE_RE = re.compile(r"^[0-9a-f]{32}\.txt$")
USER_REQ_RE = re.compile(r"<user_request[^>]*>([\s\S]*?)</user_request>")
DOCCLI_CMDS = {
    "wps_read",
    "wps_text",
    "wps_format",
    "wps_object",
    "wps_typeset",
    "wps_ai_table_style",
    "et_read_range",
    "pdf_read",
}
JS_CMDS = {"jsrunner", "kwpsjsrunner", "jsapisearch"}
ERR_PAT = re.compile(r"(error|timeout|失败|异常|denied|invalid|not found|out of range|-3207[13])", re.I)
SECRET_PAT = re.compile(r"(eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{10,}|kso_jwt_token=[A-Za-z0-9._-]+)")


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def dump_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def tag_map(span: dict[str, Any]) -> dict[str, Any]:
    return {t["key"]: t.get("value") for t in span.get("tags", []) if isinstance(t, dict) and "key" in t}


def parent_ids(span: dict[str, Any]) -> list[str]:
    return [r["spanID"] for r in span.get("references", []) if isinstance(r, dict) and "spanID" in r]


def list_trace_files(trace_dir: Path) -> list[Path]:
    return sorted(p for p in trace_dir.iterdir() if p.is_file() and TRACE_FILE_RE.match(p.name))


def merge_intervals_ms(intervals: list[tuple[int, int]]) -> float:
    if not intervals:
        return 0.0
    pts = sorted(intervals)
    merged: list[list[int]] = [[pts[0][0], pts[0][1]]]
    for s, e in pts[1:]:
        if s <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    return sum(max(0, e - s) for s, e in merged) / 1000.0


def parse_tool_input(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str) or not raw.strip():
        return {}
    try:
        val = json.loads(raw)
        return val if isinstance(val, dict) else {}
    except Exception:
        return {}


def unpack_channel(tool_name: str, inp: dict[str, Any]) -> str:
    if tool_name != "client_run_command":
        return tool_name
    cmd = inp.get("command")
    if not isinstance(cmd, str) or not cmd.strip():
        return "client_run_command"
    args = inp.get("args") if isinstance(inp.get("args"), dict) else {}
    if cmd in DOCCLI_CMDS:
        if args.get("mode") == "help":
            return f"{cmd}(help)"
        act = args.get("action")
        return f"{cmd}.{act}" if act else f"{cmd}.<missing_action>"
    if cmd == "wps_doc_js":
        code = str(args.get("code", ""))
        if "export const manuals" in code and "export default" not in code:
            return "wps_doc_js(manuals)"
        return "wps_doc_js"
    if cmd in JS_CMDS:
        return cmd
    if re.match(r"^[A-Za-z0-9_.-]{1,40}$", cmd):
        return f"client:{cmd}"
    return "client:<invalid_command>"


def extract_user_requests(spans: list[dict[str, Any]]) -> list[str]:
    out: list[str] = []
    for s in sorted(spans, key=lambda x: x.get("startTime", 0)):
        td = tag_map(s)
        raw_msgs = td.get("gen_ai.input.messages")
        if not raw_msgs:
            continue
        msgs = raw_msgs if isinstance(raw_msgs, list) else []
        if isinstance(raw_msgs, str):
            try:
                msgs = json.loads(raw_msgs)
            except Exception:
                msgs = []
        for m in msgs:
            if not isinstance(m, dict):
                continue
            for p in m.get("parts", []) or []:
                if not isinstance(p, dict):
                    continue
                txt = p.get("content") or ""
                if not isinstance(txt, str):
                    continue
                for match in USER_REQ_RE.findall(txt):
                    cleaned = match.strip()
                    if cleaned and (not out or out[-1] != cleaned):
                        out.append(cleaned)
    return out


def is_empty_companion_trace(spans: list[dict[str, Any]]) -> bool:
    if len(spans) != 1:
        return False
    op = spans[0].get("operationName", "")
    return op.startswith("invoke_agent")


def analyze_trace_spans(tid: str, spans: list[dict[str, Any]]) -> dict[str, Any]:
    span_by_id = {s.get("spanID"): s for s in spans if s.get("spanID")}
    turn_ids = {sid for sid, sp in span_by_id.items() if str(sp.get("operationName", "")).startswith("agent_turn")}

    valid_chats: list[dict[str, Any]] = []
    valid_tools: list[dict[str, Any]] = []
    dropped_wrapper_chats = 0
    dropped_bridge_spans = 0
    models: set[str] = set()

    for s in sorted(spans, key=lambda x: x.get("startTime", 0)):
        op = str(s.get("operationName", ""))
        td = tag_map(s)
        pids = parent_ids(s)
        is_turn_child = any(pid in turn_ids for pid in pids)

        if op.startswith("chat"):
            has_usage = td.get("gen_ai.usage.input_tokens") is not None
            if op == "chat" and not has_usage and not is_turn_child:
                dropped_wrapper_chats += 1
                continue
            valid_chats.append(s)
            m = td.get("gen_ai.response.model") or td.get("gen_ai.request.model")
            if m:
                models.add(str(m))
        elif op.startswith("execute_tool"):
            tname = str(td.get("gen_ai.tool.name") or op.replace("execute_tool ", "", 1))
            inp = parse_tool_input(td.get("gen_ai.tool.input"))
            if tname == "client_run_command" and "command" not in inp and not is_turn_child:
                dropped_bridge_spans += 1
                continue
            valid_tools.append(s)

    root = next((s for s in spans if str(s.get("operationName", "")).startswith("invoke_agent")), None)
    if root:
        wall_start = root.get("startTime", 0)
        wall_end = wall_start + root.get("duration", 0)
    else:
        starts = [s.get("startTime", 0) for s in spans]
        ends = [s.get("startTime", 0) + s.get("duration", 0) for s in spans]
        wall_start, wall_end = (min(starts), max(ends)) if spans else (0, 0)

    return {
        "tid": tid,
        "wall_start": wall_start,
        "wall_end": wall_end,
        "wall_ms": max(0, wall_end - wall_start) / 1000.0,
        "valid_chats": valid_chats,
        "valid_tools": valid_tools,
        "dropped_wrapper_chats": dropped_wrapper_chats,
        "dropped_bridge_spans": dropped_bridge_spans,
        "models": sorted(models),
        "user_inputs": extract_user_requests(valid_chats),
    }


def analyze_session(trace_dir: Path, tids: list[str], reported_duration_s: float | None = None) -> dict[str, Any]:
    business: list[dict[str, Any]] = []
    dropped_empty: list[str] = []
    for tid in tids:
        p = trace_dir / f"{tid}.txt"
        if not p.is_file():
            continue
        spans = load_json(p)
        if not isinstance(spans, list) or not spans:
            continue
        if is_empty_companion_trace(spans):
            dropped_empty.append(tid)
            continue
        business.append(analyze_trace_spans(tid, spans))

    business.sort(key=lambda x: x["wall_start"])
    if not business:
        return {"business_traces": [], "dropped_empty_traces": dropped_empty}

    active_wall_ms = sum(b["wall_ms"] for b in business)
    total_span_ms = max(0, business[-1]["wall_end"] - business[0]["wall_start"]) / 1000.0
    user_gap_ms = 0.0
    for i in range(1, len(business)):
        gap = business[i]["wall_start"] - business[i - 1]["wall_end"]
        if gap > 0:
            user_gap_ms += gap / 1000.0
    tail_hang_ms = 0.0
    if reported_duration_s is not None:
        tail_hang_ms = max(0.0, reported_duration_s * 1000.0 - total_span_ms)

    buckets_iv: dict[str, list[tuple[int, int]]] = {
        "doccmd": [],
        "shell": [],
        "python": [],
        "other_tool": [],
        "llm_chat": [],
    }
    all_work_iv: list[tuple[int, int]] = []
    channel_counts: dict[str, int] = {}
    error_spans: list[dict[str, Any]] = []
    timeline: list[str] = []
    signals: set[str] = set()

    input_total = 0
    cache_total = 0
    output_total = 0
    peak_turn_input = 0
    chat_turns = 0
    tool_calls = 0
    models: set[str] = set()
    user_inputs: list[str] = []

    for b in business:
        models.update(b["models"])
        for u in b["user_inputs"]:
            if not user_inputs or user_inputs[-1] != u:
                user_inputs.append(u)
        for c in b["valid_chats"]:
            chat_turns += 1
            td = tag_map(c)
            in_tok = int(td.get("gen_ai.usage.input_tokens") or 0)
            ca_tok = int(td.get("gen_ai.usage.cache_read.input_tokens") or 0)
            out_tok = int(td.get("gen_ai.usage.output_tokens") or 0)
            input_total += in_tok
            cache_total += ca_tok
            output_total += out_tok
            peak_turn_input = max(peak_turn_input, in_tok)
            iv = (c.get("startTime", 0), c.get("startTime", 0) + c.get("duration", 0))
            buckets_iv["llm_chat"].append(iv)
            all_work_iv.append(iv)

        for idx_t, t in enumerate(b["valid_tools"], 1):
            tool_calls += 1
            td = tag_map(t)
            tname = str(td.get("gen_ai.tool.name") or str(t.get("operationName", "")).replace("execute_tool ", "", 1))
            inp = parse_tool_input(td.get("gen_ai.tool.input"))
            ch = unpack_channel(tname, inp)
            channel_counts[ch] = channel_counts.get(ch, 0) + 1
            if "<missing_action>" in ch:
                signals.add("MISSING_ACTION")

            iv = (t.get("startTime", 0), t.get("startTime", 0) + t.get("duration", 0))
            all_work_iv.append(iv)
            if tname == "client_run_command":
                buckets_iv["doccmd"].append(iv)
            elif tname in {"bash", "await"}:
                buckets_iv["shell"].append(iv)
            elif tname == "python_cell_exec":
                buckets_iv["python"].append(iv)
            else:
                buckets_iv["other_tool"].append(iv)

            out_raw = str(td.get("gen_ai.tool.output") or "")
            dur_ms = round(t.get("duration", 0) / 1000.0, 1)
            is_err = bool(ERR_PAT.search(out_raw))
            if "-32071" in out_raw:
                signals.add("HAS_RPC_32071_DEADLOCK")
            if "-32073" in out_raw:
                signals.add("HAS_RPC_32073_TIMEOUT")
            if is_err:
                excerpt = re.sub(r"\s+", " ", out_raw).strip()[:200]
                error_spans.append({
                    "tid": b["tid"],
                    "span_id": t.get("spanID"),
                    "channel": ch,
                    "dur_ms": dur_ms,
                    "error_excerpt": excerpt,
                })
                timeline.append(f"{ch} ({dur_ms}ms) -> ERR: {excerpt[:90]}")
            else:
                timeline.append(f"{ch} ({dur_ms}ms) -> OK")

    if peak_turn_input >= 150000:
        signals.add("HIGH_PEAK_TOKENS>=150K")
    if tail_hang_ms >= 120000:
        signals.add("TAIL_HANG>=120S")

    buckets_ms = {k: round(merge_intervals_ms(v), 1) for k, v in buckets_iv.items()}
    work_union_ms = merge_intervals_ms(all_work_iv)
    buckets_ms["framework_idle"] = round(max(0.0, active_wall_ms - work_union_ms), 1)

    return {
        "business_traces": [b["tid"] for b in business],
        "dropped_empty_traces": dropped_empty,
        "dropped_bridge_spans": sum(b["dropped_bridge_spans"] for b in business),
        "dropped_wrapper_chats": sum(b["dropped_wrapper_chats"] for b in business),
        "models": sorted(models),
        "chat_turns": chat_turns,
        "tool_calls": tool_calls,
        "user_inputs": user_inputs,
        "timing": {
            "reported_duration_s": reported_duration_s,
            "active_turn_wall_ms": round(active_wall_ms, 1),
            "user_gap_ms": round(user_gap_ms, 1),
            "tail_hang_ms": round(tail_hang_ms, 1),
            "buckets_ms": buckets_ms,
        },
        "tokens": {
            "input_total": input_total,
            "cache_read_total": cache_total,
            "output_total": output_total,
            "peak_turn_input": peak_turn_input,
        },
        "channel_counts": channel_counts,
        "signals": sorted(signals),
        "error_spans": error_spans,
        "timeline_compact": timeline,
    }


def resolve_sids_map(trace_dir: Path) -> dict[str, list[str]]:
    for fname in ("_sessions.json", "_trace_ids.json"):
        p = trace_dir / fname
        if p.is_file():
            data = load_json(p)
            if isinstance(data, dict) and isinstance(data.get("map"), dict):
                return data["map"]
    return {}


def cmd_index(args: argparse.Namespace) -> int:
    trace_dir = Path(args.trace_dir)
    cases_data = load_json(Path(args.cases))
    smap = resolve_sids_map(trace_dir)
    files = list_trace_files(trace_dir)
    file_tids = {p.stem for p in files}

    errors: list[str] = []
    warnings: list[str] = []

    if args.check:
        res_file = trace_dir / "_results.json"
        if res_file.is_file():
            res = load_json(res_file)
            for item in res.get("results", []):
                if not item.get("plaintext_ok") or item.get("residual", 0) != 0:
                    errors.append(f"results gate failed: {item.get('trace_id')}")
                if item.get("encrypted") and not item.get("decrypted"):
                    errors.append(f"encrypted but not decrypted: {item.get('trace_id')}")
        vlog = trace_dir / "_verify.log"
        if vlog.is_file():
            txt = vlog.read_text(encoding="utf-8", errors="replace")
            if "零残留，结构与原始完全一致" not in txt:
                errors.append("_verify.log missing zero-residual confirmation")
        elif res_file.is_file():
            warnings.append("_verify.log not found")

        unique_inputs: set[str] = set()
        now_us = dt.datetime.now().timestamp() * 1_000_000
        for p in files:
            spans = load_json(p)
            if not isinstance(spans, list):
                errors.append(f"{p.name} is not a span list")
                continue
            has_chat_model = False
            has_plain_msg = False
            for s in spans:
                if now_us - (s.get("startTime", 0) + s.get("duration", 0)) < 600_000_000:
                    warnings.append(f"{p.name} has spans <10min old (ES near-realtime index risk)")
                op = str(s.get("operationName", ""))
                td = tag_map(s)
                for k in td:
                    if k.endswith(".s") or k.endswith(".z.s"):
                        errors.append(f"{p.name} still has encrypted tag: {k}")
                if op.startswith("chat "):
                    has_chat_model = True
                    if td.get("gen_ai.input.messages") or td.get("gen_ai.output.messages"):
                        has_plain_msg = True
                if "gen_ai.tool.input" in td and td["gen_ai.tool.input"]:
                    unique_inputs.add(str(td["gen_ai.tool.input"])[:120])
            if has_chat_model and not has_plain_msg:
                errors.append(f"{p.name} has chat span but empty plaintext messages")
        if files and len(unique_inputs) <= 1:
            warnings.append("gen_ai.tool.input unique value count <= 1")

    trace_ids_out: dict[str, list[str]] = {}
    companion_empty: list[str] = []
    missing_out: list[dict[str, Any]] = []
    for c in cases_data.get("cases", []):
        sid = c.get("sid")
        tid = c.get("tid")
        tids = smap.get(sid, []) if sid else ([tid] if tid else [])
        present = [t for t in tids if t in file_tids]
        if sid:
            trace_ids_out[sid] = present
        if not present:
            missing_out.append({
                "idx": c.get("idx"),
                "sid": sid,
                "category": "no_id_in_source" if not (sid or tid) else "not_in_env_or_pre_session",
                "reason": "no trace file found in trace_dir",
            })
        else:
            for t in present:
                sp = load_json(trace_dir / f"{t}.txt")
                if isinstance(sp, list) and is_empty_companion_trace(sp) and t not in companion_empty:
                    companion_empty.append(t)

    index_obj = {
        "round": cases_data.get("round"),
        "paper": None,
        "env": cases_data.get("env", "prod"),
        "fetched_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "unique_trace_files": len(files),
        "companion_empty_traces": companion_empty,
        "shared_traces": [],
        "trace_ids": trace_ids_out,
        "missing": missing_out,
        "batches": [{"scope": "tracekit index", "count": len(files)}],
    }
    out_path = Path(args.out) if args.out else (trace_dir / "_index.json")
    dump_json(out_path, index_obj)
    print(f"Index written: {out_path} | files={len(files)} | missing={len(missing_out)} | warnings={len(warnings)} | errors={len(errors)}")
    for w in warnings[:5]:
        print(f"WARN: {w}")
    for e in errors[:10]:
        print(f"ERROR: {e}")
    return 1 if errors else 0


def cmd_digest(args: argparse.Namespace) -> int:
    trace_dir = Path(args.trace_dir)
    cases_data = load_json(Path(args.cases))
    smap = resolve_sids_map(trace_dir)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    count = 0
    for c in cases_data.get("cases", []):
        idx = c["idx"]
        sid = c.get("sid")
        tid = c.get("tid")
        tids = smap.get(sid, []) if sid else ([tid] if tid else [])
        res = analyze_session(trace_dir, tids, c.get("reported_duration_s"))
        res["idx"] = idx
        res["sid"] = sid
        res["label"] = c.get("label")
        dump_json(out_dir / f"case_{idx}.json", res)

        md_lines = [
            f"# Case {idx}: {c.get('label', '')} (`{sid}`)",
            f"- 业务 trace: {len(res.get('business_traces', []))} 条 | 剔除空 trace: {len(res.get('dropped_empty_traces', []))} | 剔除桥接 span: {res.get('dropped_bridge_spans', 0)} | 剔除外层 chat: {res.get('dropped_wrapper_chats', 0)}",
            f"- 轮次: {res.get('chat_turns', 0)} chat / {res.get('tool_calls', 0)} tool | 模型: {','.join(res.get('models', [])) or 'N/A'} | 信号: {','.join(res.get('signals', [])) or '无'}",
        ]
        if res.get("timing"):
            tm = res["timing"]
            bk = tm["buckets_ms"]
            md_lines.append(
                f"- 耗时(ms): active={tm['active_turn_wall_ms']} gap={tm['user_gap_ms']} tail_hang={tm['tail_hang_ms']} | "
                f"doccmd={bk['doccmd']} shell={bk['shell']} py={bk['python']} other={bk['other_tool']} llm={bk['llm_chat']} idle={bk['framework_idle']}"
            )
        if res.get("tokens"):
            tk = res["tokens"]
            md_lines.append(f"- Token: in={tk['input_total']} cache={tk['cache_read_total']} out={tk['output_total']} peak_turn={tk['peak_turn_input']}")
        for i, u in enumerate(res.get("user_inputs", []), 1):
            md_lines.append(f"- 用户输入{i}: {u[:180]}")
        for err in res.get("error_spans", [])[:8]:
            md_lines.append(f"- ERR [{err['channel']}] ({err['dur_ms']}ms, `{err['tid']}`:{err['span_id']}): {err['error_excerpt']}")
        (out_dir / f"case_{idx}.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")
        count += 1

    print(f"Digested {count} cases -> {out_dir}")
    return 0


def cmd_overview(args: argparse.Namespace) -> int:
    trace_dir = Path(args.trace_dir)
    if args.sid:
        tids = resolve_sids_map(trace_dir).get(args.sid, [])
    elif args.tid:
        tids = [args.tid]
    else:
        print("ERROR: specify --sid or --tid")
        return 2
    res = analyze_session(trace_dir, tids)
    print(f"Traces={len(res.get('business_traces', []))} | Chats={res.get('chat_turns', 0)} | Tools={res.get('tool_calls', 0)}")
    for line in res.get("timeline_compact", [])[:35]:
        print(line[: args.max_chars])
    return 0


def cmd_stats(args: argparse.Namespace) -> int:
    trace_dir = Path(args.trace_dir)
    tids = resolve_sids_map(trace_dir).get(args.sid, []) if args.sid else ([args.tid] if args.tid else [])
    if not tids:
        print("ERROR: no traces resolved")
        return 2
    res = analyze_session(trace_dir, tids)
    if args.json:
        dump_json(Path(args.json), res)
    print(json.dumps({"timing": res.get("timing"), "tokens": res.get("tokens"), "channels": res.get("channel_counts"), "signals": res.get("signals")}, ensure_ascii=False, indent=2))
    return 0


def cmd_inspect(args: argparse.Namespace) -> int:
    p = Path(args.trace_dir) / f"{args.tid}.txt"
    spans = load_json(p)
    for s in spans:
        if s.get("spanID") == args.span:
            print(json.dumps(s, ensure_ascii=False, indent=2)[:4000])
            return 0
    print(f"Span {args.span} not found in {args.tid}")
    return 1


def cmd_verify(args: argparse.Namespace) -> int:
    cases_data = load_json(Path(args.cases))
    verdicts = load_json(Path(args.verdicts))
    trace_dir = Path(args.traces)
    idx_data = load_json(trace_dir / "_index.json")
    main_md = Path(args.main_md).read_text(encoding="utf-8")
    cases_md = Path(args.cases_md).read_text(encoding="utf-8")

    errors: list[str] = []
    expected_idxs = {c["idx"] for c in cases_data.get("cases", [])}
    v_cases = {c["idx"]: c for c in verdicts.get("cases", [])}

    if expected_idxs != set(v_cases.keys()):
        errors.append(f"idx mismatch: cases={len(expected_idxs)} vs verdicts={len(v_cases)}")

    files = list_trace_files(trace_dir)
    if len(files) != idx_data.get("unique_trace_files"):
        errors.append(f"disk trace files ({len(files)}) != _index.unique_trace_files ({idx_data.get('unique_trace_files')})")

    for idx, vc in v_cases.items():
        if len(str(vc.get("falsifier", "")).strip()) < 10:
            errors.append(f"case {idx} missing valid falsifier")
        st = vc.get("claim_status")
        if st == "confirmed" and not str(vc.get("claim_anchor", "")).strip():
            errors.append(f"case {idx} confirmed without claim_anchor")
        if st == "corrected" and not str(vc.get("claim_diff", "")).strip():
            errors.append(f"case {idx} corrected without claim_diff")
        pid = vc.get("primary_id")
        if pid and pid not in verdicts.get("root_causes", {}):
            errors.append(f"case {idx} primary_id {pid} not in root_causes")

    for rc_id, rc in verdicts.get("root_causes", {}).items():
        if rc_id not in main_md:
            errors.append(f"root_cause {rc_id} missing from main_md")
        for idx in rc.get("cases", []):
            if idx not in v_cases:
                errors.append(f"root_cause {rc_id} references unknown case {idx}")

    if SECRET_PAT.search(main_md) or SECRET_PAT.search(cases_md):
        errors.append("possible unredacted JWT/secret detected in markdown output")

    if args.export_table:
        csv_path = Path(f"{args.export_table}.csv")
        headers = ["idx", "cat", "sid", "label", "主因编号", "次因编号", "三态结果", "证据级别", "一句话根因", "可证伪条件", "源码与实验溯源"]
        rows = []
        case_meta = {c["idx"]: c for c in cases_data.get("cases", [])}
        for idx in sorted(v_cases):
            vc = v_cases[idx]
            cm = case_meta.get(idx, {})
            rows.append([
                idx, cm.get("cat", ""), vc.get("sid", ""), cm.get("label", ""),
                vc.get("primary_id", ""), ",".join(vc.get("secondary_ids", [])),
                vc.get("claim_status", ""), vc.get("evidence_level", ""),
                vc.get("plain_cause", ""), vc.get("falsifier", ""), vc.get("code_or_repro", ""),
            ])
        csv_path.parent.mkdir(parents=True, exist_ok=True)
        with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(headers)
            w.writerows(rows)

    print(f"Verify finished: cases={len(v_cases)} | errors={len(errors)}")
    for e in errors[:15]:
        print(f"ERROR: {e}")
    return 1 if errors else 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="tracekit.py")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_idx = sub.add_parser("index")
    p_idx.add_argument("trace_dir")
    p_idx.add_argument("--cases", required=True)
    p_idx.add_argument("--out")
    p_idx.add_argument("--check", action="store_true")

    p_dig = sub.add_parser("digest")
    p_dig.add_argument("trace_dir")
    p_dig.add_argument("--cases", required=True)
    p_dig.add_argument("--out", required=True)

    p_ov = sub.add_parser("overview")
    p_ov.add_argument("trace_dir")
    p_ov.add_argument("--sid")
    p_ov.add_argument("--tid")
    p_ov.add_argument("--max-chars", type=int, default=200)

    p_st = sub.add_parser("stats")
    p_st.add_argument("trace_dir")
    p_st.add_argument("--sid")
    p_st.add_argument("--tid")
    p_st.add_argument("--json")

    p_in = sub.add_parser("inspect")
    p_in.add_argument("trace_dir")
    p_in.add_argument("--tid", required=True)
    p_in.add_argument("--span", required=True)

    p_vf = sub.add_parser("verify")
    p_vf.add_argument("--cases", required=True)
    p_vf.add_argument("--traces", required=True)
    p_vf.add_argument("--verdicts", required=True)
    p_vf.add_argument("--main-md", required=True)
    p_vf.add_argument("--cases-md", required=True)
    p_vf.add_argument("--export-table")
    return p


def main() -> int:
    args = build_parser().parse_args()
    dispatch = {
        "index": cmd_index,
        "digest": cmd_digest,
        "overview": cmd_overview,
        "stats": cmd_stats,
        "inspect": cmd_inspect,
        "verify": cmd_verify,
    }
    return dispatch[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
