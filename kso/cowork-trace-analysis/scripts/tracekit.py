#!/usr/bin/env python3
"""Cowork (lingxiclaw) session-level trace analysis CLI."""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import re
import sys
import zipfile
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

TRACE_FILE_RE = re.compile(r"^[0-9a-f]{32}\.txt$")
USER_REQ_RE = re.compile(r"<user_request[^>]*>([\s\S]*?)</user_request>")
INTERRUPT_PREFIX_RE = re.compile(r"^interrupted[\s:：-]*", re.I)
CASE_HEADING_RE = re.compile(r"^###\s+(\d+)(?:\s*[~～\-]\s*(\d+))?\s*[.、:：\s]", re.M)
FENCED_BLOCK_RE = re.compile(r"```[^\n]*\n([\s\S]*?)```")
INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")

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
VALID_EVIDENCE_LEVELS = {"L1", "L2", "L3", "L4"}
VALID_CLAIM_STATUSES = {"confirmed", "corrected", "supplemented", "no_claim"}
VALID_MISSING_CATEGORIES = {"pre_session", "not_in_env", "no_id_in_source"}
COLD_START_HINT_RE = re.compile(r"(冷启动|假\s*success|网络异常|未建立会话|pre[_-]?session)", re.I)
SECRET_PAT = re.compile(r"(eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{10,}|kso_jwt_token=[A-Za-z0-9._-]+)")

TABLE_HEADERS = [
    "idx",
    "cat",
    "sid",
    "label",
    "轮次",
    "有效耗时s",
    "尾部空转s",
    "峰值Token",
    "主因大类",
    "主因编号",
    "次因编号",
    "三态结果",
    "证据级别",
    "一句话根因",
    "可证伪条件",
    "源码与实验溯源",
]


class TracekitError(Exception):
    """User-facing deterministic CLI error (no raw traceback)."""


def load_json(path: Path) -> Any:
    if not path.is_file():
        raise TracekitError(f"JSON 文件不存在: {path}")
    try:
        with path.open("r", encoding="utf-8") as f:
            return json.load(f)
    except UnicodeDecodeError as exc:
        raise TracekitError(f"文件编码非 UTF-8（可能未解密或已损坏）: {path} ({exc})") from exc
    except json.JSONDecodeError as exc:
        raise TracekitError(f"JSON 解析失败（可能未解密或非 span list 文件）: {path} ({exc})") from exc
    except OSError as exc:
        raise TracekitError(f"读取文件失败: {path} ({exc})") from exc


def dump_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def unwrap_json(raw: Any, max_depth: int = 3) -> Any:
    """Unwrap nested JSON strings while tolerating ES asterisk PII masks."""
    val = raw
    for _ in range(max_depth):
        if not isinstance(val, str):
            break
        s = val.strip()
        if not s:
            break
        if (s[0] == "{" and s[-1] == "}") or (s[0] == "[" and s[-1] == "]") or (s[0] == '"' and s[-1] == '"'):
            try:
                val = json.loads(s)
                continue
            except Exception:
                s_fixed = re.sub(r"(?<=[:\[,])\s*\*+(?=\s*[,}\]])", "null", s)
                s_fixed = re.sub(r"(\d)\*+(\d?)", r"\1\2", s_fixed)
                try:
                    val = json.loads(s_fixed)
                    continue
                except Exception:
                    break
        break
    return val


def tag_map(span: dict[str, Any]) -> dict[str, Any]:
    return {t["key"]: t.get("value") for t in span.get("tags", []) if isinstance(t, dict) and "key" in t}


def parent_ids(span: dict[str, Any]) -> list[str]:
    return [r["spanID"] for r in span.get("references", []) if isinstance(r, dict) and "spanID" in r]


def list_trace_files(trace_dir: Path) -> list[Path]:
    if not trace_dir.is_dir():
        raise TracekitError(f"Trace 目录不存在: {trace_dir}")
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
    val = unwrap_json(raw, max_depth=2)
    return val if isinstance(val, dict) else {}


def unpack_channel(tool_name: str, inp: dict[str, Any]) -> str:
    if tool_name != "client_run_command":
        return tool_name
    cmd = inp.get("command")
    if not isinstance(cmd, str) or not cmd.strip():
        return "client:<missing_command>"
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


def clean_user_prompt(raw_prompt: str) -> tuple[str, bool]:
    txt = raw_prompt.strip()
    interrupted = False
    if INTERRUPT_PREFIX_RE.match(txt):
        interrupted = True
        txt = INTERRUPT_PREFIX_RE.sub("", txt, count=1).strip()
    return txt, interrupted


def extract_chat_requests(chat_span: dict[str, Any]) -> list[str]:
    """Return all <user_request> blocks inside a single chat span's input messages."""
    td = tag_map(chat_span)
    raw_msgs = td.get("gen_ai.input.messages")
    if not raw_msgs:
        return []
    msgs = unwrap_json(raw_msgs, max_depth=2)
    if not isinstance(msgs, list):
        return []
    reqs: list[str] = []
    for m in msgs:
        if not isinstance(m, dict):
            continue
        for p in m.get("parts", []) or []:
            if not isinstance(p, dict):
                continue
            txt = p.get("content")
            if not isinstance(txt, str) or not txt:
                continue
            for match in USER_REQ_RE.findall(txt):
                if match.strip():
                    reqs.append(match.strip())
    return reqs


def extract_session_user_inputs(ordered_chats: list[dict[str, Any]]) -> tuple[list[str], bool]:
    """Extract deduplicated chronological user turns without history-replay explosion.

    Each chat span carries full conversation history [u1, ..., uk]; only the last
    <user_request> of each chat is that turn's active prompt. On the very first
    observed chat we also recover prior history if earlier traces were omitted.
    """
    out: list[str] = []
    had_interrupt = False
    initialized = False

    for c in ordered_chats:
        reqs = extract_chat_requests(c)
        if not reqs:
            continue
        candidates = reqs if not initialized else [reqs[-1]]
        initialized = True
        for raw_u in candidates:
            cleaned, intr = clean_user_prompt(raw_u)
            if intr:
                had_interrupt = True
            if cleaned and (not out or out[-1] != cleaned):
                out.append(cleaned)
    return out, had_interrupt


def classify_tool_output(tool_name: str, raw_output: Any) -> tuple[bool, str, bool]:
    """Structured tool error detection returning (is_error, concise_excerpt, committed_ok).

    Avoids false positives from `"error": null`, `"isError": false`, or keywords
    inside read-only skill manuals and document text.
    """
    if raw_output is None:
        return False, "", False

    unwrapped = unwrap_json(raw_output, max_depth=3)

    if isinstance(unwrapped, dict):
        ok = unwrapped.get("ok")
        top_err = unwrapped.get("error") if unwrapped.get("error") not in (None, False, "") else unwrapped.get("err")
        data = unwrapped.get("data") if isinstance(unwrapped.get("data"), dict) else {}
        data_ok = data.get("ok")
        data_err = data.get("error") if data.get("error") not in (None, False, "") else data.get("err")
        dcode = data.get("code")
        exit_code = data.get("exit_code")
        obs = data.get("observation") if isinstance(data.get("observation"), dict) else {}
        obs_is_err = obs.get("isError")
        obs_text = str(obs.get("text") or "")
        committed = ("outcome committed" in obs_text) or (ok is True and bool(data.get("updated")))

        stderr_obj = unwrap_json(data.get("stderr_output"), max_depth=2) if data.get("stderr_output") else None
        inner_err = ""
        if isinstance(stderr_obj, dict):
            ec = stderr_obj.get("error_code") or stderr_obj.get("code")
            em = stderr_obj.get("error_message") or stderr_obj.get("message") or stderr_obj.get("error")
            if ec or em:
                inner_err = f"{ec}: {em}" if (ec and em) else str(ec or em)
        elif isinstance(stderr_obj, str) and stderr_obj.strip():
            inner_err = stderr_obj.strip()

        is_err = bool(
            ok is False
            or data_ok is False
            or top_err
            or data_err
            or dcode == "forward-exec-failed"
            or (isinstance(exit_code, int) and exit_code != 0)
            or obs_is_err is True
            or inner_err
        )
        if not is_err:
            return False, "", committed

        detail = inner_err or (obs_text if obs_is_err is True else "") or str(top_err or data_err or dcode or "")
        if not detail:
            detail = json.dumps(unwrapped, ensure_ascii=False)
        excerpt = re.sub(r"\s+", " ", str(detail)).strip()[:200]
        return True, excerpt, False

    if isinstance(unwrapped, list):
        return False, "", False

    s = str(unwrapped).strip()
    if not s:
        return False, "", False

    is_err = False
    if tool_name == "load_skill":
        is_err = bool(re.match(r"^(加载技能.*失败|Error:|ERROR:)", s))
    elif tool_name == "bash":
        m = re.match(r"^退出码:\s*(-?\d+)", s)
        if m:
            is_err = int(m.group(1)) != 0
        else:
            is_err = s.startswith(("命令被安全策略拒绝", "执行失败", "命令超时", "Error:", "ERROR:"))
    elif tool_name == "await":
        is_err = s.startswith(("等待超时", "参数无效", "后台任务异常", "Error:", "ERROR:"))
    elif tool_name == "python_cell_exec":
        is_err = s.startswith(("Python 执行异常", "执行超时", "Error:", "ERROR:")) or (
            "Traceback (most recent call last):" in s[:400]
        )
    elif tool_name == "web":
        is_err = ("\nStatus: Failed\n" in s) or s.startswith(("Error:", "ERROR:"))
    elif tool_name == "client_run_command":
        is_err = bool(
            re.search(
                r'("ok"\s*:\s*false|"isError"\s*:\s*true|"forward-exec-failed"|-3207[13]|"err"\s*:\s*"[^"]+"|"error"\s*:\s*"[^"]+")',
                s,
            )
            or s.startswith(("rpc error", "Error:", "ERROR:"))
        )
    else:
        is_err = s.startswith(
            ("Error:", "ERROR:", "读取失败", "写入失败", "文件不存在", "权限不足", "参数无效", "操作失败", "图片生成失败")
        )

    if not is_err:
        return False, "", False
    return True, re.sub(r"\s+", " ", s).strip()[:200], False


def is_empty_companion_trace(spans: list[dict[str, Any]]) -> bool:
    return len(spans) == 1 and str(spans[0].get("operationName", "")).startswith("invoke_agent")


def analyze_trace_spans(tid: str, spans: list[dict[str, Any]]) -> dict[str, Any]:
    span_by_id = {s.get("spanID"): s for s in spans if isinstance(s, dict) and s.get("spanID")}
    turn_ids = {sid for sid, sp in span_by_id.items() if str(sp.get("operationName", "")).startswith("agent_turn")}

    valid_chats: list[dict[str, Any]] = []
    valid_tools: list[dict[str, Any]] = []
    dropped_wrapper_chats = 0
    dropped_bridge_spans = 0
    models: set[str] = set()

    for s in sorted((x for x in spans if isinstance(x, dict)), key=lambda x: x.get("startTime", 0)):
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

    root = next((s for s in spans if isinstance(s, dict) and str(s.get("operationName", "")).startswith("invoke_agent")), None)
    if root:
        wall_start = int(root.get("startTime") or 0)
        wall_end = wall_start + int(root.get("duration") or 0)
    else:
        starts = [int(s.get("startTime") or 0) for s in spans if isinstance(s, dict)]
        ends = [int(s.get("startTime") or 0) + int(s.get("duration") or 0) for s in spans if isinstance(s, dict)]
        wall_start, wall_end = (min(starts), max(ends)) if starts else (0, 0)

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

    ordered_chats: list[dict[str, Any]] = []
    for b in business:
        ordered_chats.extend(b["valid_chats"])
    user_inputs, had_interrupt = extract_session_user_inputs(ordered_chats)
    if had_interrupt:
        signals.add("USER_INTERRUPTED")

    input_total = 0
    cache_total = 0
    output_total = 0
    peak_turn_input = 0
    chat_turns = 0
    tool_calls = 0
    models: set[str] = set()

    has_committed = False
    prev_err_key: tuple[str, str] | None = None
    cur_err_streak = 0
    max_err_streak = 0

    for b in business:
        models.update(b["models"])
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
            st = int(c.get("startTime") or 0)
            iv = (st, st + int(c.get("duration") or 0))
            buckets_iv["llm_chat"].append(iv)
            all_work_iv.append(iv)

        for t in b["valid_tools"]:
            tool_calls += 1
            td = tag_map(t)
            tname = str(td.get("gen_ai.tool.name") or str(t.get("operationName", "")).replace("execute_tool ", "", 1))
            inp = parse_tool_input(td.get("gen_ai.tool.input"))
            ch = unpack_channel(tname, inp)
            channel_counts[ch] = channel_counts.get(ch, 0) + 1

            if "<missing_action>" in ch:
                signals.add("MISSING_ACTION")
            elif ch == "client:<missing_command>":
                signals.add("MISSING_COMMAND")
            elif ch == "client:<invalid_command>":
                signals.add("INVALID_COMMAND")

            st = int(t.get("startTime") or 0)
            dur = int(t.get("duration") or 0)
            iv = (st, st + dur)
            all_work_iv.append(iv)
            if tname == "client_run_command":
                buckets_iv["doccmd"].append(iv)
            elif tname in {"bash", "await"}:
                buckets_iv["shell"].append(iv)
            elif tname == "python_cell_exec":
                buckets_iv["python"].append(iv)
            else:
                buckets_iv["other_tool"].append(iv)

            raw_out = td.get("gen_ai.tool.output")
            raw_out_str = str(raw_out or "")
            dur_ms = round(dur / 1000.0, 1)
            is_err, excerpt, committed = classify_tool_output(tname, raw_out)
            if committed:
                has_committed = True
            if "-32071" in raw_out_str:
                signals.add("HAS_RPC_32071_DEADLOCK")
            if "-32073" in raw_out_str:
                signals.add("HAS_RPC_32073_TIMEOUT")

            if is_err:
                if has_committed and "context canceled" in excerpt.lower():
                    signals.add("CANCELED_AFTER_COMMIT")
                err_key = (ch, excerpt[:48])
                if err_key == prev_err_key:
                    cur_err_streak += 1
                else:
                    prev_err_key = err_key
                    cur_err_streak = 1
                max_err_streak = max(max_err_streak, cur_err_streak)

                error_spans.append(
                    {
                        "tid": b["tid"],
                        "span_id": t.get("spanID"),
                        "channel": ch,
                        "dur_ms": dur_ms,
                        "error_excerpt": excerpt,
                    }
                )
                timeline.append(f"{ch} ({dur_ms}ms) -> ERR: {excerpt[:90]}")
            else:
                prev_err_key = None
                cur_err_streak = 0
                timeline.append(f"{ch} ({dur_ms}ms) -> OK")

    if max_err_streak >= 3:
        signals.add("SAME_ERROR_STREAK>=3")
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


def resolve_alt_env_maps(trace_dir: Path) -> dict[str, dict[str, list[str]]]:
    """Load optional probe session maps like _sessions_gray.json / _sessions_test.json."""
    out: dict[str, dict[str, list[str]]] = {}
    for p in sorted(trace_dir.glob("_sessions_*.json")):
        env_name = p.stem.replace("_sessions_", "", 1)
        data = load_json(p)
        if isinstance(data, dict) and isinstance(data.get("map"), dict):
            out[env_name] = data["map"]
    return out


def classify_missing_case(
    case: dict[str, Any],
    primary_env: str,
    probed_envs: list[str],
    alt_maps: dict[str, dict[str, list[str]]],
) -> dict[str, Any]:
    idx = case.get("idx")
    sid = case.get("sid")
    tid = case.get("tid")
    explicit_cat = case.get("missing_category")

    if not (sid or tid):
        return {
            "idx": idx,
            "sid": sid,
            "category": "no_id_in_source",
            "probed_envs": [],
            "reason": "原清单未提供有效 session_id 或 trace_id",
        }

    for alt_env, amap in alt_maps.items():
        if sid and amap.get(sid):
            envs = sorted(set([primary_env, *probed_envs, alt_env]))
            return {
                "idx": idx,
                "sid": sid,
                "category": "not_in_env",
                "probed_envs": envs,
                "reason": f"主环境 {primary_env} 无记录，但在 {alt_env} 反查命中 {len(amap[sid])} 条 trace",
            }

    envs_checked = list(dict.fromkeys([primary_env, *probed_envs, *alt_maps.keys()]))
    if explicit_cat in VALID_MISSING_CATEGORIES:
        cat = explicit_cat
    else:
        blob = " ".join(str(case.get(k) or "") for k in ("cat", "label", "claim"))
        dur = case.get("reported_duration_s")
        is_cold = bool(COLD_START_HINT_RE.search(blob)) or (isinstance(dur, (int, float)) and 0 < dur <= 45 and "冷" in blob)
        cat = "pre_session" if is_cold else "not_in_env"

    if cat == "pre_session":
        reason = f"会话建立前即失败（冷启动/客户端网络异常，已查 {','.join(envs_checked)} 均无 span）"
    else:
        reason = f"环境未命中 (checked: {','.join(envs_checked)})"

    return {
        "idx": idx,
        "sid": sid,
        "category": cat,
        "probed_envs": envs_checked,
        "reason": reason,
    }


def check_trace_dir_gates(
    trace_dir: Path,
    env: str,
    allow_missing_artifacts: bool = False,
) -> tuple[list[str], list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    exempted: list[str] = []

    files = list_trace_files(trace_dir)
    res_file = trace_dir / "_results.json"
    vlog = trace_dir / "_verify.log"

    if res_file.is_file():
        res = load_json(res_file)
        items = res.get("results", []) if isinstance(res, dict) else []
        if not items and files:
            errors.append("_results.json contains 0 result entries")
        for item in items:
            if not item.get("plaintext_ok") or item.get("residual", 0) != 0:
                errors.append(f"results gate failed: {item.get('trace_id')} (residual={item.get('residual')})")
            if item.get("encrypted") and not item.get("decrypted"):
                errors.append(f"encrypted but not decrypted: {item.get('trace_id')}")
    elif files:
        msg = "_results.json missing (required by fetch-trace-cli gate)"
        if allow_missing_artifacts:
            warnings.append(f"{msg} [exempted]")
            exempted.append("missing_results_json")
        elif len(files) > 50 or not vlog.is_file():
            errors.append(f"{msg}; pass --allow-missing-artifacts to exempt")
        else:
            warnings.append(f"{msg} (<=50 batch stdout mode; _verify.log present)")

    if vlog.is_file():
        txt = vlog.read_text(encoding="utf-8", errors="replace")
        if "零残留，结构与原始完全一致" not in txt:
            errors.append("_verify.log missing '零残留，结构与原始完全一致' confirmation")
    elif files and env in {"prod", "gray"}:
        msg = f"_verify.log missing for {env} environment"
        if allow_missing_artifacts:
            warnings.append(f"{msg} [exempted]")
            exempted.append("missing_verify_log")
        else:
            errors.append(f"{msg}; pass --allow-missing-artifacts to exempt")

    unique_inputs: set[str] = set()
    now_us = dt.datetime.now().timestamp() * 1_000_000
    for p in files:
        spans = load_json(p)
        if not isinstance(spans, list):
            errors.append(f"{p.name} is not a JSON span list")
            continue
        has_chat_model = False
        has_plain_msg = False
        max_end_us = 0
        file_enc_keys: set[str] = set()

        for s in spans:
            if not isinstance(s, dict):
                continue
            end_us = int(s.get("startTime") or 0) + int(s.get("duration") or 0)
            if end_us > max_end_us:
                max_end_us = end_us
            op = str(s.get("operationName", ""))
            td = tag_map(s)
            for k in td:
                if k.endswith(".s") or k.endswith(".z.s"):
                    file_enc_keys.add(k)
            if op.startswith("chat "):
                has_chat_model = True
                if td.get("gen_ai.input.messages") or td.get("gen_ai.output.messages"):
                    has_plain_msg = True
            if td.get("gen_ai.tool.input"):
                unique_inputs.add(str(td["gen_ai.tool.input"])[:160])

        if file_enc_keys:
            errors.append(f"{p.name} still has encrypted tag(s): {','.join(sorted(file_enc_keys)[:3])}")
        if max_end_us > 0 and (now_us - max_end_us) < 600_000_000:
            warnings.append(f"{p.name} latest span <10min old (ES near-realtime index lag risk)")
        if has_chat_model and not has_plain_msg:
            errors.append(f"{p.name} has chat span but empty plaintext messages")

    if len(files) > 1 and len(unique_inputs) <= 1:
        warnings.append("gen_ai.tool.input unique value count <= 1 across multiple trace files")

    return errors, warnings, exempted


def cmd_index(args: argparse.Namespace) -> int:
    trace_dir = Path(args.trace_dir)
    cases_data = load_json(Path(args.cases))
    env = str(cases_data.get("env") or "prod")
    smap = resolve_sids_map(trace_dir)
    alt_maps = resolve_alt_env_maps(trace_dir)
    probed_envs = [x.strip() for x in (args.probed_envs or "").split(",") if x.strip()]
    files = list_trace_files(trace_dir)
    file_tids = {p.stem for p in files}

    errors: list[str] = []
    warnings: list[str] = []
    exempted: list[str] = []

    if args.check:
        g_err, g_warn, g_ex = check_trace_dir_gates(trace_dir, env, args.allow_missing_artifacts)
        errors.extend(g_err)
        warnings.extend(g_warn)
        exempted.extend(g_ex)

    trace_ids_out: dict[str, list[str]] = {}
    tid_owners: dict[str, list[str]] = {}
    companion_empty: list[str] = []
    missing_out: list[dict[str, Any]] = []

    for c in cases_data.get("cases", []):
        sid = c.get("sid")
        tid = c.get("tid")
        tids = smap.get(sid, []) if sid else ([tid] if tid else [])
        present = [t for t in tids if t in file_tids]
        owner_key = str(sid or tid or f"idx_{c.get('idx')}")
        if sid:
            trace_ids_out[sid] = present
        for t in present:
            if owner_key not in tid_owners.setdefault(t, []):
                tid_owners[t].append(owner_key)

        if not present:
            m_entry = classify_missing_case(c, env, probed_envs, alt_maps)
            missing_out.append(m_entry)
            if args.check and m_entry["category"] == "not_in_env" and len(m_entry["probed_envs"]) < 2:
                warnings.append(
                    f"case idx={c.get('idx')} sid={sid} marked not_in_env with only {m_entry['probed_envs']} checked; probe --env gray to confirm"
                )
        else:
            for t in present:
                sp = load_json(trace_dir / f"{t}.txt")
                if isinstance(sp, list) and is_empty_companion_trace(sp) and t not in companion_empty:
                    companion_empty.append(t)

    shared_traces = sorted(t for t, owners in tid_owners.items() if len(owners) > 1)
    index_obj: dict[str, Any] = {
        "round": cases_data.get("round"),
        "paper": None,
        "env": env,
        "fetched_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "unique_trace_files": len(files),
        "companion_empty_traces": companion_empty,
        "shared_traces": shared_traces,
        "gates_exempted": exempted,
        "trace_ids": trace_ids_out,
        "missing": missing_out,
        "batches": [{"scope": "tracekit index", "count": len(files)}],
    }
    out_path = Path(args.out) if args.out else (trace_dir / "_index.json")
    dump_json(out_path, index_obj)
    print(
        f"Index written: {out_path} | files={len(files)} | missing={len(missing_out)} | "
        f"warnings={len(warnings)} | errors={len(errors)}"
    )
    for w in warnings[:8]:
        print(f"WARN: {w}")
    for e in errors[:12]:
        print(f"ERROR: {e}")
    return 1 if errors else 0


def fold_error_lines(error_spans: list[dict[str, Any]], limit: int = 10) -> list[str]:
    """Fold consecutive identical errors and cap output lines."""
    if not error_spans:
        return []
    folded: list[tuple[dict[str, Any], int]] = []
    for e in error_spans:
        key = (e["channel"], e["error_excerpt"][:60])
        if folded and (folded[-1][0]["channel"], folded[-1][0]["error_excerpt"][:60]) == key:
            folded[-1] = (folded[-1][0], folded[-1][1] + 1)
        else:
            folded.append((e, 1))

    lines: list[str] = []
    for e, cnt in folded[:limit]:
        streak = f" ×{cnt}连发" if cnt > 1 else ""
        ex = e["error_excerpt"][:130]
        lines.append(f"- ERR [{e['channel']}]{streak} ({e['dur_ms']}ms, `{e['tid']}`:{e['span_id']}): {ex}")
    if len(folded) > limit:
        rem = sum(c for _, c in folded[limit:])
        lines.append(f"- …（另有 {len(folded) - limit} 组 / {rem} 条错误，完整见 JSON）")
    return lines


def fold_timeline_lines(timeline: list[str], max_lines: int) -> list[str]:
    if not timeline or max_lines <= 0:
        return []
    folded: list[str] = []
    cur_sig = ""
    cur_first = ""
    cur_cnt = 0
    for item in timeline:
        ch, _, status = item.partition(" -> ")
        ch_name = ch.split(" (", 1)[0]
        sig = f"{ch_name} -> {'ERR' if status.startswith('ERR') else 'OK'}"
        if sig == cur_sig:
            cur_cnt += 1
        else:
            if cur_cnt:
                folded.append(f"  - {cur_first}" + (f" (×{cur_cnt})" if cur_cnt > 1 else ""))
            cur_sig = sig
            cur_first = item[:130]
            cur_cnt = 1
    if cur_cnt:
        folded.append(f"  - {cur_first}" + (f" (×{cur_cnt})" if cur_cnt > 1 else ""))

    if len(folded) <= max_lines:
        return folded
    if max_lines <= 3:
        return folded[:max_lines]
    head = (max_lines - 1) // 2
    tail = max_lines - 1 - head
    omitted = len(folded) - head - tail
    return [*folded[:head], f"  - …（中间折叠省略 {omitted} 步，完整见 JSON）", *folded[-tail:]]


def format_digest_markdown(idx: int, case: dict[str, Any], res: dict[str, Any]) -> str:
    """Build a deterministic digest card strictly <= 60 lines."""
    sid = case.get("sid")
    md: list[str] = [
        f"# Case {idx}: {case.get('label', '')} (`{sid}`)",
        (
            f"- 业务 trace: {len(res.get('business_traces', []))} 条 | "
            f"剔除空 trace: {len(res.get('dropped_empty_traces', []))} | "
            f"剔除桥接 span: {res.get('dropped_bridge_spans', 0)} | "
            f"剔除外层 chat: {res.get('dropped_wrapper_chats', 0)}"
        ),
        (
            f"- 轮次: {res.get('chat_turns', 0)} chat / {res.get('tool_calls', 0)} tool | "
            f"错误数: {len(res.get('error_spans', []))} | "
            f"模型: {','.join(res.get('models', [])) or 'N/A'} | "
            f"信号: {','.join(res.get('signals', [])) or '无'}"
        ),
    ]
    if res.get("timing"):
        tm = res["timing"]
        bk = tm["buckets_ms"]
        md.append(
            f"- 耗时(ms): active={tm['active_turn_wall_ms']} gap={tm['user_gap_ms']} tail_hang={tm['tail_hang_ms']} | "
            f"doccmd={bk['doccmd']} shell={bk['shell']} py={bk['python']} other={bk['other_tool']} llm={bk['llm_chat']} idle={bk['framework_idle']}"
        )
    if res.get("tokens"):
        tk = res["tokens"]
        md.append(
            f"- Token: in={tk['input_total']} cache={tk['cache_read_total']} out={tk['output_total']} peak_turn={tk['peak_turn_input']}"
        )
    if res.get("channel_counts"):
        top_ch = ", ".join(f"{k}:{v}" for k, v in sorted(res["channel_counts"].items(), key=lambda x: -x[1])[:8])
        md.append(f"- 通道分布: {top_ch}")

    u_list = [re.sub(r"\s+", " ", u).strip() for u in res.get("user_inputs", [])]
    if len(u_list) <= 4:
        for i, u in enumerate(u_list, 1):
            md.append(f"- 用户输入{i}: {u[:160]}")
    else:
        for i in range(1, 4):
            md.append(f"- 用户输入{i}: {u_list[i - 1][:160]}")
        md.append(f"- …（中间省略 {len(u_list) - 4} 轮用户输入，完整共 {len(u_list)} 轮见 JSON）")
        md.append(f"- 用户输入{len(u_list)}: {u_list[-1][:160]}")

    md.extend(fold_error_lines(res.get("error_spans", []), limit=10))

    budget = 59 - len(md)
    t_lines = fold_timeline_lines(res.get("timeline_compact", []), max(0, budget - 1))
    if t_lines:
        md.append("- 轨迹摘要:")
        md.extend(t_lines)

    md = md[:60]
    return "\n".join(md) + "\n"


def cmd_digest(args: argparse.Namespace) -> int:
    trace_dir = Path(args.trace_dir)
    cases_data = load_json(Path(args.cases))
    smap = resolve_sids_map(trace_dir)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    count = 0
    max_md_lines = 0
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

        md_text = format_digest_markdown(idx, c, res)
        line_cnt = len(md_text.splitlines())
        if line_cnt > 60:
            raise TracekitError(f"Internal error: case_{idx}.md exceeded 60 lines ({line_cnt})")
        max_md_lines = max(max_md_lines, line_cnt)
        (out_dir / f"case_{idx}.md").write_text(md_text, encoding="utf-8")
        count += 1

    print(f"Digested {count} cases -> {out_dir} (max_card_lines={max_md_lines} <= 60)")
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
    print(
        f"Traces={len(res.get('business_traces', []))} | Chats={res.get('chat_turns', 0)} | "
        f"Tools={res.get('tool_calls', 0)} | Errors={len(res.get('error_spans', []))}"
    )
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
    summary = {
        "chat_turns": res.get("chat_turns", 0),
        "tool_calls": res.get("tool_calls", 0),
        "error_count": len(res.get("error_spans", [])),
        "user_input_turns": len(res.get("user_inputs", [])),
        "timing": res.get("timing"),
        "tokens": res.get("tokens"),
        "channels": res.get("channel_counts"),
        "signals": res.get("signals"),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def cmd_inspect(args: argparse.Namespace) -> int:
    p = Path(args.trace_dir) / f"{args.tid}.txt"
    spans = load_json(p)
    if not isinstance(spans, list):
        raise TracekitError(f"{p} 不是合法的 span list")
    for s in spans:
        if isinstance(s, dict) and s.get("spanID") == args.span:
            print(json.dumps(s, ensure_ascii=False, indent=2)[:4000])
            return 0
    print(f"Span {args.span} not found in {args.tid}")
    return 1


def has_rc_token(text: str, rc_id: str) -> bool:
    return bool(re.search(rf"(?<![A-Za-z0-9]){re.escape(rc_id)}(?![0-9])", text))


def parse_cases_md_sections(cases_md: str) -> tuple[list[int], dict[int, str], list[str]]:
    """Parse `### <idx>.` or `### <start>~<end>.` headings and map idx -> section body."""
    errors: list[str] = []
    matches = list(CASE_HEADING_RE.finditer(cases_md))
    seen_order: list[int] = []
    sections: dict[int, str] = {}

    for i, m in enumerate(matches):
        start_idx = int(m.group(1))
        end_idx = int(m.group(2)) if m.group(2) else start_idx
        if end_idx < start_idx:
            errors.append(f"invalid descending case range heading: {m.group(0).strip()}")
            continue
        sec_start = m.start()
        sec_end = matches[i + 1].start() if i + 1 < len(matches) else len(cases_md)
        body = cases_md[sec_start:sec_end]
        for idx in range(start_idx, end_idx + 1):
            if idx in sections:
                errors.append(f"duplicate case idx {idx} in cases_md headings")
            seen_order.append(idx)
            sections[idx] = body

    if seen_order != sorted(seen_order):
        errors.append("cases_md headings are not in strictly ascending order")
    return seen_order, sections, errors


def write_xlsx_stdlib(xlsx_path: Path, headers: list[str], rows: list[list[Any]]) -> None:
    """Zero-dependency minimal OOXML .xlsx writer fallback."""
    def col_ref(col_idx: int, row_idx: int) -> str:
        letters = ""
        n = col_idx
        while n > 0:
            n, rem = divmod(n - 1, 26)
            letters = chr(65 + rem) + letters
        return f"{letters}{row_idx}"

    all_rows = [headers, *rows]
    row_xmls: list[str] = []
    for r_idx, r_vals in enumerate(all_rows, 1):
        cells: list[str] = []
        for c_idx, val in enumerate(r_vals, 1):
            ref = col_ref(c_idx, r_idx)
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                cells.append(f'<c r="{ref}"><v>{val}</v></c>')
            else:
                txt = xml_escape(str(val if val is not None else ""))
                cells.append(f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{txt}</t></is></c>')
        row_xmls.append(f'<row r="{r_idx}">{"".join(cells)}</row>')

    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(row_xmls)}</sheetData></worksheet>'
    )
    wb_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="逐案根因明细" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    wb_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        'Target="worksheets/sheet1.xml"/></Relationships>'
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/></Relationships>'
    )
    ctypes = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        "</Types>"
    )
    xlsx_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(xlsx_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", ctypes)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/workbook.xml", wb_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)


def export_detail_tables(prefix: Path, headers: list[str], rows: list[list[Any]]) -> tuple[Path, Path]:
    csv_path = Path(f"{prefix}.csv")
    xlsx_path = Path(f"{prefix}.xlsx")
    csv_path.parent.mkdir(parents=True, exist_ok=True)

    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        writer.writerows(rows)

    try:
        import openpyxl  # type: ignore
        from openpyxl.styles import Font  # type: ignore

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "逐案根因明细"
        ws.append(headers)
        for cell in ws[1]:
            cell.font = Font(bold=True)
        for r in rows:
            ws.append(r)
        ws.freeze_panes = "A2"
        wb.save(xlsx_path)
    except Exception:
        write_xlsx_stdlib(xlsx_path, headers, rows)

    return csv_path, xlsx_path


def load_digest_metrics(digests_dir: Path | None, trace_dir: Path, smap: dict[str, list[str]], case: dict[str, Any]) -> dict[str, Any]:
    idx = case["idx"]
    if digests_dir and (digests_dir / f"case_{idx}.json").is_file():
        return load_json(digests_dir / f"case_{idx}.json")
    sid = case.get("sid")
    tid = case.get("tid")
    tids = smap.get(sid, []) if sid else ([tid] if tid else [])
    return analyze_session(trace_dir, tids, case.get("reported_duration_s"))


def cmd_verify(args: argparse.Namespace) -> int:
    cases_path = Path(args.cases)
    verdicts_path = Path(args.verdicts)
    trace_dir = Path(args.traces)
    cases_data = load_json(cases_path)
    verdicts = load_json(verdicts_path)
    idx_data = load_json(trace_dir / "_index.json")
    main_md = Path(args.main_md).read_text(encoding="utf-8")
    cases_md = Path(args.cases_md).read_text(encoding="utf-8")

    errors: list[str] = []
    env = str(cases_data.get("env") or idx_data.get("env") or "prod")

    # 1. Trace directory gates & accounting identity
    g_err, _, _ = check_trace_dir_gates(trace_dir, env, args.allow_missing_artifacts)
    errors.extend(g_err)

    files = list_trace_files(trace_dir)
    if len(files) != idx_data.get("unique_trace_files"):
        errors.append(
            f"disk trace files ({len(files)}) != _index.unique_trace_files ({idx_data.get('unique_trace_files')})"
        )
    missing_idxs = {m.get("idx") for m in idx_data.get("missing", []) if isinstance(m, dict)}
    for m in idx_data.get("missing", []):
        if isinstance(m, dict) and m.get("category") not in VALID_MISSING_CATEGORIES:
            errors.append(f"_index.json missing entry idx={m.get('idx')} has invalid category: {m.get('category')}")

    # 2. Contiguous 1..N case coverage across _cases.json, _verdicts.json, and cases_md
    case_list = cases_data.get("cases", [])
    expected_idxs = [c["idx"] for c in case_list]
    n_cases = len(expected_idxs)
    if sorted(expected_idxs) != list(range(1, n_cases + 1)):
        errors.append(f"_cases.json idx must be contiguous 1..{n_cases}")

    v_list = verdicts.get("cases", [])
    v_cases: dict[int, dict[str, Any]] = {}
    for vc in v_list:
        i = vc.get("idx")
        if i in v_cases:
            errors.append(f"duplicate case idx {i} in _verdicts.json")
        v_cases[i] = vc

    if set(expected_idxs) != set(v_cases.keys()):
        missing_v = sorted(set(expected_idxs) - set(v_cases.keys()))
        extra_v = sorted(set(v_cases.keys()) - set(expected_idxs))
        errors.append(f"idx mismatch between _cases and _verdicts: missing={missing_v} extra={extra_v}")

    _, md_sections, md_sec_errs = parse_cases_md_sections(cases_md)
    errors.extend(md_sec_errs)
    if set(expected_idxs) != set(md_sections.keys()):
        missing_md = sorted(set(expected_idxs) - set(md_sections.keys()))
        extra_md = sorted(set(md_sections.keys()) - set(expected_idxs))
        errors.append(f"cases_md heading coverage mismatch: missing={missing_md} extra={extra_md}")

    # 3. Per-case evidence, three-state anchor/diff, falsifier, and cases_md closure
    root_causes: dict[str, dict[str, Any]] = verdicts.get("root_causes", {})
    assigned_by_rc: dict[str, set[int]] = {rc_id: set() for rc_id in root_causes}

    for idx, vc in sorted(v_cases.items()):
        ev = vc.get("evidence_level")
        if ev not in VALID_EVIDENCE_LEVELS:
            errors.append(f"case {idx} invalid evidence_level: {ev}")
        if idx in missing_idxs and ev != "L4":
            errors.append(f"case {idx} has no trace in _index.missing but evidence_level={ev} (must be L4)")

        falsifier = str(vc.get("falsifier") or "").strip()
        if len(falsifier) < 6:
            errors.append(f"case {idx} falsifier too short (<6 chars)")

        st = vc.get("claim_status")
        if st not in VALID_CLAIM_STATUSES:
            errors.append(f"case {idx} invalid claim_status: {st}")
        elif st == "confirmed" and not str(vc.get("claim_anchor") or "").strip():
            errors.append(f"case {idx} confirmed without claim_anchor")
        elif st in {"corrected", "supplemented"} and not str(vc.get("claim_diff") or "").strip():
            errors.append(f"case {idx} {st} without claim_diff")

        pid = vc.get("primary_id")
        sids_rc = vc.get("secondary_ids") or []
        if not pid or pid not in root_causes:
            errors.append(f"case {idx} primary_id '{pid}' not found in root_causes")
        else:
            assigned_by_rc[pid].add(idx)
        for sec_id in sids_rc:
            if sec_id not in root_causes:
                errors.append(f"case {idx} secondary_id '{sec_id}' not found in root_causes")
            else:
                assigned_by_rc[sec_id].add(idx)

        sec_body = md_sections.get(idx, "")
        if sec_body:
            if pid and not has_rc_token(sec_body, pid):
                errors.append(f"case {idx} section in cases_md missing primary_id token '{pid}'")
            if st == "corrected" and ("修正" not in sec_body):
                errors.append(f"case {idx} marked corrected but cases_md section lacks '修正' highlight")

    # 4. Root-cause bidirectional closure with main_md and case assignments
    for rc_id, rc in sorted(root_causes.items()):
        if not re.match(r"^[ABCD][1-9]\d*$", rc_id):
            errors.append(f"invalid root_cause id format: {rc_id}")
        if rc.get("cat") != rc_id[:1]:
            errors.append(f"root_cause {rc_id} cat '{rc.get('cat')}' does not match prefix")
        rc_ev = rc.get("evidence_level")
        if rc_ev not in VALID_EVIDENCE_LEVELS:
            errors.append(f"root_cause {rc_id} invalid evidence_level: {rc_ev}")
        if not has_rc_token(main_md, rc_id):
            errors.append(f"root_cause {rc_id} missing from main_md (token boundary match)")

        rc_cases = set(rc.get("cases") or [])
        if rc_cases != assigned_by_rc.get(rc_id, set()):
            errors.append(
                f"root_cause {rc_id} bidirectional mismatch: root_causes.cases={sorted(rc_cases)} "
                f"vs cases assigned={sorted(assigned_by_rc.get(rc_id, set()))}"
            )
        if rc_cases and all(v_cases.get(i, {}).get("evidence_level") == "L4" for i in rc_cases) and rc_ev in {"L1", "L2"}:
            errors.append(f"root_cause {rc_id} backed only by L4 cases cannot claim {rc_ev}")

    # 5. Quote length <= 200 chars and secret leak checks
    for blk in FENCED_BLOCK_RE.findall(cases_md):
        if len(blk.strip()) > 200:
            errors.append(f"cases_md contains fenced block >200 chars ({len(blk.strip())} chars)")
    for code_span in INLINE_CODE_RE.findall(cases_md):
        if len(code_span.strip()) > 200:
            errors.append(f"cases_md contains inline quote >200 chars ({len(code_span.strip())} chars)")
    if SECRET_PAT.search(main_md) or SECRET_PAT.search(cases_md):
        errors.append("possible unredacted JWT/secret detected in markdown output")

    # 6. Export 16-column .csv + .xlsx table (mandatory when >15 cases or --export-table given)
    export_prefix_str = args.export_table
    if not export_prefix_str and n_cases > 15:
        export_prefix_str = str(verdicts_path.parent / "逐案根因明细")

    exported_paths: tuple[Path, Path] | None = None
    if export_prefix_str:
        digests_dir = Path(args.digests) if args.digests else (verdicts_path.parent / "_digests")
        smap = resolve_sids_map(trace_dir)
        case_meta = {c["idx"]: c for c in case_list}
        rows: list[list[Any]] = []

        for idx in sorted(v_cases):
            vc = v_cases[idx]
            cm = case_meta.get(idx, {})
            dig = load_digest_metrics(digests_dir if digests_dir.is_dir() else None, trace_dir, smap, cm)
            tm = dig.get("timing") or {}
            tk = dig.get("tokens") or {}
            active_s = round(float(tm.get("active_turn_wall_ms") or 0.0) / 1000.0, 2)
            tail_s = round(float(tm.get("tail_hang_ms") or 0.0) / 1000.0, 2)
            pid = str(vc.get("primary_id") or "")
            rows.append(
                [
                    idx,
                    cm.get("cat", ""),
                    vc.get("sid") or cm.get("sid") or "",
                    cm.get("label", ""),
                    dig.get("chat_turns", 0),
                    active_s,
                    tail_s,
                    tk.get("peak_turn_input", 0),
                    pid[:1],
                    pid,
                    ",".join(vc.get("secondary_ids") or []),
                    vc.get("claim_status", ""),
                    vc.get("evidence_level", ""),
                    vc.get("plain_cause", ""),
                    vc.get("falsifier", ""),
                    vc.get("code_or_repro", ""),
                ]
            )
        exported_paths = export_detail_tables(Path(export_prefix_str), TABLE_HEADERS, rows)

    table_note = f" | exported={exported_paths[0].name},{exported_paths[1].name}" if exported_paths else ""
    print(f"Verify finished: cases={len(v_cases)} | errors={len(errors)}{table_note}")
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
    p_idx.add_argument("--allow-missing-artifacts", action="store_true")
    p_idx.add_argument("--probed-envs", default="", help="Comma-separated additional envs probed (e.g. gray,test)")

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
    p_vf.add_argument("--digests")
    p_vf.add_argument("--export-table")
    p_vf.add_argument("--allow-missing-artifacts", action="store_true")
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
    try:
        return dispatch[args.cmd](args)
    except TracekitError as exc:
        print(f"ERROR: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
