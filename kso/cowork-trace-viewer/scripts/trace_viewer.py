#!/usr/bin/env python3
"""Cowork Trace Viewer — Local HTTP server & parser for test/prod lingxiclaw traces.

Zero external dependencies (Python 3.10+ stdlib only).
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import http.server
import json
import math
import mimetypes
import re
import socketserver
import sys
import threading
import urllib.parse
import webbrowser
from pathlib import Path
from typing import Any

TRACE_FILE_RE = re.compile(r"^[0-9a-f]{32}\.txt$")
USER_REQ_RE = re.compile(r"<user_request[^>]*>([\s\S]*?)</user_request>")
INTERRUPT_PREFIX_RE = re.compile(r"^interrupted[\s:：-]*", re.I)
ILLEGAL_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
DOC_ERROR_MARKER_RE = re.compile(
    r"(!语法错误[^\"'\n\r\\<>]{0,12}|错误[！!]\s*(?:未定义书签|未找到目录项|引用源未找到|未指定书签|未[^\"'\n\r\\<>。]{1,14})[。.]?)"
)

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
MANUAL_TOOLS = {"load_skill", "jsapi_wiki"}
LIFECYCLE_PSEUDO_TOOLS = {"run_end", "sync_snapshot", "source_resolve"}
GATEWAY_SERVICES = {
    "cowork-copilot-api-public-prod",
    "cowork-copilot-api-public-gray",
    "cowork-copilot-api-public-test",
}

RATE_IN = 1.0
RATE_CACHE = 0.02
RATE_OUT = 4.0

STATIC_DIR = Path(__file__).resolve().parent / "static"


def clean_text(val: Any) -> str:
    if val is None:
        return ""
    s = str(val).replace("\r\n", "\n").replace("\r", "\n")
    return ILLEGAL_CTRL_RE.sub("", s)


def one_line(val: Any, limit: int = 120) -> str:
    s = re.sub(r"\s+", " ", clean_text(val)).strip()
    return (s[:limit] + "…") if len(s) > limit else s


def safe_int(val: Any, default: int = 0) -> int:
    if isinstance(val, bool) or val is None:
        return default
    if isinstance(val, int):
        return val
    if isinstance(val, float):
        return default if (math.isnan(val) or math.isinf(val)) else int(val)
    try:
        return int(float(str(val).strip()))
    except Exception:
        return default


def safe_float(val: Any, default: float | None = None) -> float | None:
    if isinstance(val, bool) or val is None:
        return default
    try:
        f = float(str(val).strip())
        return default if (math.isnan(f) or math.isinf(f)) else f
    except Exception:
        return default


def parse_exit_code(val: Any) -> int | None:
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, int):
        return val
    s = str(val).strip()
    if re.match(r"^-?\d+$", s):
        return int(s)
    return None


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


def coalesce_parts(parts: list[Any]) -> list[dict[str, Any]]:
    """Merge streaming delta chunks (especially streamed tool_call / reasoning / text deltas)."""
    merged: list[dict[str, Any]] = []
    for p in parts:
        if not isinstance(p, dict):
            continue
        ptype = str(p.get("type") or "text")
        if ptype == "tool_call":
            tc_id = str(p.get("id") or "")
            tc_name = str(p.get("name") or "")
            raw_args = p.get("arguments")
            # Streaming continuation chunk: empty name and empty id, append to previous tool_call
            if not tc_name and not tc_id and merged and merged[-1].get("type") == "tool_call":
                prev_args = merged[-1].get("arguments")
                if isinstance(prev_args, str) and isinstance(raw_args, str):
                    merged[-1]["arguments"] = prev_args + raw_args
                continue
            merged.append(
                {
                    "type": "tool_call",
                    "id": tc_id,
                    "name": tc_name,
                    "arguments": raw_args,
                }
            )
        elif ptype in ("reasoning", "text"):
            content = clean_text(p.get("content") or "")
            if merged and merged[-1].get("type") == ptype:
                merged[-1]["content"] = merged[-1].get("content", "") + content
            else:
                merged.append({"type": ptype, "content": content})
        else:
            merged.append(dict(p))
    return merged


def tag_map(span: dict[str, Any]) -> dict[str, Any]:
    return {t["key"]: t.get("value") for t in span.get("tags", []) if isinstance(t, dict) and "key" in t}


def process_tag_map(span: dict[str, Any]) -> dict[str, Any]:
    proc = span.get("process") or {}
    return {t["key"]: t.get("value") for t in proc.get("tags", []) if isinstance(t, dict) and "key" in t}


def parent_span_id(span: dict[str, Any]) -> str | None:
    for r in span.get("references", []) or []:
        if isinstance(r, dict) and r.get("spanID"):
            return str(r["spanID"])
    return None


def merge_intervals_ms(intervals: list[tuple[int, int]]) -> float:
    valid = [(s, e) for s, e in intervals if e >= s]
    if not valid:
        return 0.0
    pts = sorted(valid)
    merged: list[list[int]] = [[pts[0][0], pts[0][1]]]
    for s, e in pts[1:]:
        if s <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    return sum(max(0, e - s) for s, e in merged) / 1000.0


def fmt_ts_ms(us: int) -> str:
    if not us:
        return ""
    try:
        sec = us / 1_000_000.0
        t = dt.datetime.fromtimestamp(sec)
        return t.strftime("%Y-%m-%d %H:%M:%S.") + f"{int((us % 1_000_000) / 1000):03d}"
    except Exception:
        return str(us)


def unpack_channel(tool_name: str, inp: dict[str, Any]) -> tuple[str, str]:
    """Return (channel_name, badge_short)."""
    if tool_name in ("load_skill", "skill"):
        sk = inp.get("skill_name") or inp.get("name") or inp.get("skill") or ""
        return ("load_skill", str(sk)[:28] if sk else "")
    if tool_name != "client_run_command":
        return (tool_name, "")
    cmd = inp.get("command")
    if not isinstance(cmd, str) or not cmd.strip():
        return ("client:<missing_command>", "missing_cmd")
    args = inp.get("args") if isinstance(inp.get("args"), dict) else {}
    if cmd in DOCCLI_CMDS:
        if args.get("mode") == "help":
            ch = f"{cmd}(help)"
            return (ch, ch)
        act = args.get("action")
        ch = f"{cmd}.{act}" if act else f"{cmd}.<missing_action>"
        return (ch, ch)
    if cmd == "wps_doc_js":
        code = str(args.get("code", ""))
        if "export const manuals" in code and "export default" not in code:
            return ("wps_doc_js(manuals)", "wps_doc_js(manuals)")
        return ("wps_doc_js", "wps_doc_js")
    if cmd in JS_CMDS:
        return (cmd, cmd)
    if re.match(r"^[A-Za-z0-9_.-]{1,40}$", cmd):
        return (f"client:{cmd}", cmd)
    return ("client:<invalid_command>", "invalid_cmd")


def describe_tool_intent(tool_name: str, channel: str, inp: dict[str, Any]) -> str:
    """Human-readable one-line summary of what a tool call is doing."""
    if tool_name in ("load_skill", "skill"):
        sk = inp.get("skill_name") or inp.get("name") or inp.get("skill") or ""
        return f"加载技能 {sk}".strip()
    if tool_name == "jsapi_wiki":
        q = inp.get("query") or inp.get("keyword") or inp.get("api") or ""
        return f"查阅 JSAPI 文档: {one_line(q, 60)}" if q else "查阅 JSAPI 文档"
    if tool_name == "ask_user_question":
        qs = inp.get("questions")
        if isinstance(qs, list) and qs and isinstance(qs[0], dict) and qs[0].get("question"):
            return f"向用户提问: {one_line(qs[0]['question'], 70)}"
        hdr = inp.get("header") or inp.get("question") or ""
        return f"向用户提问: {one_line(hdr, 70)}" if hdr else "向用户确认问题"
    if tool_name == "client_run_command":
        reason = inp.get("reason") or inp.get("brief") or ""
        if reason:
            return one_line(reason, 80)
        args = inp.get("args") if isinstance(inp.get("args"), dict) else {}
        if args.get("mode") == "help":
            return f"查询 {inp.get('command', '')} 用法手册"
        if args.get("code"):
            first_comment = next(
                (ln.strip(" /#*") for ln in str(args["code"]).splitlines() if ln.strip().startswith(("//", "/*"))),
                "",
            )
            if first_comment:
                return one_line(first_comment, 75)
        return f"调用 {channel}"
    if tool_name == "bash":
        cmd = inp.get("command") or ""
        return one_line(cmd, 80) if cmd else "执行 Shell 命令"
    if tool_name == "python_cell_exec":
        desc = inp.get("description") or inp.get("reason") or ""
        if desc:
            return one_line(desc, 75)
        code = str(inp.get("code") or "")
        first_ln = next((ln.strip() for ln in code.splitlines() if ln.strip()), "")
        return one_line(first_ln, 75) if first_ln else "执行 Python 脚本"
    if tool_name == "file":
        act = inp.get("action") or inp.get("operation") or ""
        fp = inp.get("path") or inp.get("file_path") or inp.get("filePath") or ""
        name = Path(str(fp)).name if fp else ""
        return f"文件操作 {act} {name}".strip()
    # Generic fallback
    for k in ("reason", "brief", "query", "path", "action"):
        if inp.get(k):
            return one_line(inp[k], 75)
    return channel or tool_name


def format_readable_payload(obj: Any, limit: int = 50000) -> tuple[str, str, int]:
    """Format payload into readable text or JSON, returning (formatted_str, kind, full_char_len).

    If obj is a plain multi-line text (like a Markdown skill doc) or wraps observation text,
    keep real newlines instead of escaping everything into a single-line JSON string.
    """
    if obj is None or obj == "":
        return ("", "text", 0)
    if isinstance(obj, str):
        cleaned = clean_text(obj)
        full_len = len(cleaned)
        if len(cleaned) > limit:
            cleaned = cleaned[:limit] + f"\n\n... [已截断，总长 {full_len} 字]"
        return (cleaned, "text", full_len)
    if isinstance(obj, (dict, list)):
        s = clean_text(json.dumps(obj, ensure_ascii=False, indent=2))
        full_len = len(s)
        if len(s) > limit:
            s = s[:limit] + f"\n... [已截断，总长 {full_len} 字]"
        return (s, "json", full_len)
    s = clean_text(obj)
    return (s[:limit], "text", len(s))


def summarize_output_one_line(tool_name: str, parsed_out: Any, is_err: bool, err_excerpt: str) -> str:
    if is_err and err_excerpt:
        return err_excerpt[:100]
    if parsed_out is None or parsed_out == "":
        return "(无输出)"
    if tool_name in ("load_skill", "skill") and isinstance(parsed_out, str):
        first = next((ln.strip("# ") for ln in parsed_out.splitlines() if ln.strip() and not ln.strip().startswith("---")), "")
        return f"技能文档 ({len(parsed_out)} 字) · {one_line(first, 60)}"
    if isinstance(parsed_out, dict):
        data = parsed_out.get("data") if isinstance(parsed_out.get("data"), dict) else {}
        obs = data.get("observation") if isinstance(data.get("observation"), dict) else {}
        if obs.get("text"):
            return one_line(obs["text"], 95)
        for k in ("message", "result", "text", "stdout", "head"):
            v = data.get(k) if k in data else parsed_out.get(k)
            if isinstance(v, str) and v.strip():
                return one_line(v, 95)
        return one_line(json.dumps(parsed_out, ensure_ascii=False), 95)
    return one_line(parsed_out if isinstance(parsed_out, str) else json.dumps(parsed_out, ensure_ascii=False), 95)


def classify_tool_output(tool_name: str, raw_output: Any) -> tuple[bool, str]:
    if raw_output is None:
        return False, ""
    unwrapped = unwrap_json(raw_output, max_depth=3)

    if isinstance(unwrapped, dict):
        ok = unwrapped.get("ok")
        top_err = unwrapped.get("error") if unwrapped.get("error") not in (None, False, "") else unwrapped.get("err")
        data = unwrapped.get("data") if isinstance(unwrapped.get("data"), dict) else {}
        data_ok = data.get("ok")
        data_err = data.get("error") if data.get("error") not in (None, False, "") else data.get("err")
        dcode = data.get("code")
        raw_ec = data.get("exit_code") if "exit_code" in data else unwrapped.get("exit_code")
        exit_code = parse_exit_code(raw_ec)
        obs = data.get("observation") if isinstance(data.get("observation"), dict) else {}
        obs_is_err = obs.get("isError")
        obs_text = str(obs.get("text") or "")

        raw_stderr = data.get("stderr_output") or unwrapped.get("stderr_output")
        stderr_obj = unwrap_json(raw_stderr, max_depth=2) if raw_stderr else None
        inner_structured_err = ""
        inner_plain_stderr = ""
        if isinstance(stderr_obj, dict):
            ec = stderr_obj.get("error_code") or stderr_obj.get("code")
            em = stderr_obj.get("error_message") or stderr_obj.get("message") or stderr_obj.get("error")
            if ec or em:
                inner_structured_err = f"{ec}: {em}" if (ec and em) else str(ec or em)
        elif isinstance(stderr_obj, str) and stderr_obj.strip():
            inner_plain_stderr = stderr_obj.strip()

        is_err = bool(
            ok is False
            or data_ok is False
            or top_err
            or data_err
            or dcode == "forward-exec-failed"
            or (exit_code is not None and exit_code != 0)
            or obs_is_err is True
            or inner_structured_err
            or (inner_plain_stderr and ok is not True and exit_code != 0)
        )
        if not is_err:
            return False, ""
        detail = (
            inner_structured_err
            or (obs_text if obs_is_err is True else "")
            or str(top_err or data_err or inner_plain_stderr or dcode or "")
        )
        if not detail:
            detail = json.dumps(unwrapped, ensure_ascii=False)
        return True, one_line(detail, 220)

    if isinstance(unwrapped, list):
        return False, ""

    s = clean_text(unwrapped).strip()
    if not s:
        return False, ""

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
        return False, ""
    return True, one_line(s, 220)


def detect_doc_error_text(tool_name: str, raw_output: Any) -> str | None:
    if raw_output is None or tool_name in MANUAL_TOOLS:
        return None
    unwrapped = unwrap_json(raw_output, max_depth=3)
    surfaces: list[str] = []
    if isinstance(unwrapped, dict):
        data = unwrapped.get("data") if isinstance(unwrapped.get("data"), dict) else {}
        obs = data.get("observation") if isinstance(data.get("observation"), dict) else {}
        for candidate in (obs.get("text"), data.get("text"), data.get("result")):
            if candidate not in (None, ""):
                surfaces.append(
                    candidate if isinstance(candidate, str) else json.dumps(candidate, ensure_ascii=False)
                )
        if not surfaces:
            surfaces.append(json.dumps(unwrapped, ensure_ascii=False))
    else:
        surfaces.append(str(unwrapped))
    for surf in surfaces:
        m = DOC_ERROR_MARKER_RE.search(surf)
        if m:
            return m.group(1)
    return None


def extract_user_prompts_from_input(raw_msgs: Any) -> list[tuple[str, bool]]:
    msgs = unwrap_json(raw_msgs, max_depth=2)
    if not isinstance(msgs, list):
        return []
    reqs: list[tuple[str, bool]] = []
    for m in msgs:
        if not isinstance(m, dict):
            continue
        role = m.get("role")
        if role is not None and role != "user":
            continue
        parts = m.get("parts")
        texts: list[str] = []
        if isinstance(parts, list):
            for p in parts:
                if isinstance(p, dict) and isinstance(p.get("content"), str) and p["content"]:
                    texts.append(p["content"])
        elif isinstance(m.get("content"), str) and m["content"]:
            texts.append(m["content"])
        for txt in texts:
            matches = USER_REQ_RE.findall(txt)
            if matches:
                for match in matches:
                    cleaned = clean_text(match).strip()
                    intr = False
                    if INTERRUPT_PREFIX_RE.match(cleaned):
                        intr = True
                        cleaned = INTERRUPT_PREFIX_RE.sub("", cleaned, count=1).strip()
                    if cleaned:
                        reqs.append((cleaned, intr))
            else:
                cleaned = clean_text(txt).strip()
                if cleaned and len(cleaned) <= 2000 and not cleaned.startswith("<"):
                    reqs.append((cleaned, False))
    return reqs


def get_cache_tokens(td: dict[str, Any]) -> int:
    for k in ("gen_ai.usage.cache_read.input_tokens", "gen_ai.usage.cache_read_input_tokens"):
        if k in td and td[k] is not None:
            return safe_int(td[k], 0)
    return 0


def estimate_cost(in_tok: int, cache_tok: int, out_tok: int) -> float:
    non_cache = max(0, in_tok - cache_tok)
    return round((non_cache / 1e6) * RATE_IN + (cache_tok / 1e6) * RATE_CACHE + (out_tok / 1e6) * RATE_OUT, 4)


def detect_env(spans: list[dict[str, Any]], index_env: str | None = None) -> str:
    if index_env:
        return index_env
    for s in spans:
        svc = str((s.get("process") or {}).get("serviceName") or "")
        pt = process_tag_map(s)
        dc = str(pt.get("kae.datacenter") or "")
        combined = (svc + " " + dc).lower()
        if "prod" in combined:
            return "prod"
        if "gray" in combined:
            return "gray"
        if "test" in combined:
            return "test"
    return "unknown"


def is_noise_span(span: dict[str, Any], parent_op: str | None, td: dict[str, Any]) -> bool:
    op = str(span.get("operationName") or "")
    svc = str((span.get("process") or {}).get("serviceName") or "")
    if op == "chat" and "gen_ai.usage.input_tokens" not in td and not (parent_op or "").startswith("agent_turn"):
        return True
    if op.startswith("execute_tool "):
        tname = td.get("gen_ai.tool.name") or op[len("execute_tool ") :].strip()
        if tname in LIFECYCLE_PSEUDO_TOOLS:
            return True
        if svc in GATEWAY_SERVICES and not (parent_op or "").startswith("agent_turn"):
            return True
        if tname == "client_run_command" and not (parent_op or "").startswith("agent_turn"):
            inp = unwrap_json(td.get("gen_ai.tool.input"), max_depth=2)
            if not isinstance(inp, dict) or "command" not in inp:
                return True
    return False


def parse_trace_file(path: Path, index_env: str | None = None) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        raw_spans = json.load(f)
    if not isinstance(raw_spans, list):
        raise ValueError(f"Expected JSON list of spans in {path}")

    trace_id = path.stem
    spans_by_id: dict[str, dict[str, Any]] = {}
    td_by_id: dict[str, dict[str, Any]] = {}
    children_map: dict[str, list[str]] = {}
    roots: list[str] = []

    for s in raw_spans:
        if not isinstance(s, dict):
            continue
        sid = str(s.get("spanID") or "")
        if not sid:
            continue
        spans_by_id[sid] = s
        td_by_id[sid] = tag_map(s)

    for sid, s in spans_by_id.items():
        pid = parent_span_id(s)
        if pid and pid in spans_by_id and pid != sid:
            children_map.setdefault(pid, []).append(sid)
        else:
            roots.append(sid)

    roots.sort(key=lambda x: safe_int(spans_by_id[x].get("startTime")))
    for pid in children_map:
        children_map[pid].sort(key=lambda x: safe_int(spans_by_id[x].get("startTime")))

    if not spans_by_id:
        return {
            "trace_id": trace_id,
            "file_path": str(path),
            "summary": {"trace_id": trace_id, "span_count": 0, "is_empty_companion": True},
            "waterfall": [],
            "replay": [],
            "metrics": {},
        }

    min_start = min(safe_int(s.get("startTime")) for s in spans_by_id.values())
    max_end = max(safe_int(s.get("startTime")) + safe_int(s.get("duration")) for s in spans_by_id.values())
    total_dur_ms = max(0.0, (max_end - min_start) / 1000.0)

    env = detect_env(list(spans_by_id.values()), index_env=index_env)
    services = sorted({str((s.get("process") or {}).get("serviceName") or "") for s in spans_by_id.values() if (s.get("process") or {}).get("serviceName")})

    session_id = ""
    user_id = ""
    namespace = ""
    pod = ""
    datacenter = ""
    root_op = ""
    root_svc = ""
    if roots:
        r0 = spans_by_id[roots[0]]
        root_op = str(r0.get("operationName") or "")
        root_svc = str((r0.get("process") or {}).get("serviceName") or "")
        for rsid in roots:
            r = spans_by_id[rsid]
            if str(r.get("operationName") or "").startswith("invoke_agent"):
                root_op = str(r.get("operationName") or "")
                root_svc = str((r.get("process") or {}).get("serviceName") or "")
                break

    for sid, td in td_by_id.items():
        if not session_id and td.get("gen_ai.conversation.id"):
            session_id = str(td["gen_ai.conversation.id"])
        if not user_id and td.get("metadata.user_id"):
            user_id = str(td["metadata.user_id"])
        pt = process_tag_map(spans_by_id[sid])
        if not namespace and pt.get("kae.namespace"):
            namespace = str(pt["kae.namespace"])
        if not pod and (pt.get("podName") or pt.get("hostname")):
            pod = str(pt.get("podName") or pt.get("hostname"))
        if not datacenter and pt.get("kae.datacenter"):
            datacenter = str(pt["kae.datacenter"])

    waterfall: list[dict[str, Any]] = []
    max_depth = 0
    total_in_tok = 0
    total_cache_tok = 0
    total_out_tok = 0
    peak_in_tok = 0
    llm_calls = 0
    tool_calls = 0
    error_count = 0
    doc_error_count = 0
    ttfts: list[float] = []
    models_seen: list[str] = []

    buckets: dict[str, list[tuple[int, int]]] = {
        "llm_chat": [],
        "doccmd": [],
        "shell": [],
        "python": [],
        "other_tool": [],
    }
    tool_channel_stats: dict[str, dict[str, Any]] = {}
    turn_token_series: list[dict[str, Any]] = []
    valid_chat_spans: list[dict[str, Any]] = []
    valid_tool_spans: list[dict[str, Any]] = []

    def walk(sid: str, depth: int, parent_op: str | None) -> None:
        nonlocal max_depth, total_in_tok, total_cache_tok, total_out_tok, peak_in_tok
        nonlocal llm_calls, tool_calls, error_count, doc_error_count
        if depth > max_depth:
            max_depth = depth

        s = spans_by_id[sid]
        td = td_by_id[sid]
        op = str(s.get("operationName") or "")
        svc = str((s.get("process") or {}).get("serviceName") or "")
        st = safe_int(s.get("startTime"))
        dur_us = safe_int(s.get("duration"))
        dur_ms = dur_us / 1000.0
        rel_start_ms = max(0.0, (st - min_start) / 1000.0)
        noise = is_noise_span(s, parent_op, td)
        is_genai = bool(td.get("gen_ai.operation.name") or op.startswith(("chat", "execute_tool", "invoke_agent", "agent_turn")))
        otel_status = str(td.get("otel.status_code") or "OK")

        badge = ""
        channel = ""
        intent = ""
        is_err = otel_status.upper() == "ERROR"
        err_excerpt = ""
        doc_err = None
        in_tok = 0
        cache_tok = 0
        out_tok = 0
        ttft = safe_float(td.get("gen_ai.client.time_to_first_token"))
        kind = "container"

        if op.startswith("chat ") or (op == "chat" and not noise):
            kind = "llm"
            if not noise:
                llm_calls += 1
                in_tok = safe_int(td.get("gen_ai.usage.input_tokens"))
                cache_tok = get_cache_tokens(td)
                out_tok = safe_int(td.get("gen_ai.usage.output_tokens"))
                total_in_tok += in_tok
                total_cache_tok += cache_tok
                total_out_tok += out_tok
                if in_tok > peak_in_tok:
                    peak_in_tok = in_tok
                if ttft is not None:
                    ttfts.append(ttft)
                mdl = str(td.get("gen_ai.response.model") or td.get("gen_ai.request.model") or op[5:].strip())
                if mdl and mdl not in models_seen:
                    models_seen.append(mdl)
                buckets["llm_chat"].append((st, st + dur_us))
                valid_chat_spans.append(s)
                turn_token_series.append(
                    {
                        "idx": llm_calls,
                        "span_id": sid,
                        "label": parent_op or f"Turn {llm_calls}",
                        "model": mdl,
                        "in_tokens": in_tok,
                        "cache_tokens": cache_tok,
                        "non_cache_tokens": max(0, in_tok - cache_tok),
                        "out_tokens": out_tok,
                        "duration_ms": round(dur_ms, 1),
                        "ttft_s": round(ttft, 3) if ttft is not None else None,
                    }
                )
        elif op.startswith("execute_tool "):
            kind = "tool"
            tname = str(td.get("gen_ai.tool.name") or op[len("execute_tool ") :].strip())
            inp = unwrap_json(td.get("gen_ai.tool.input"), max_depth=2)
            inp_dict = inp if isinstance(inp, dict) else {}
            channel, badge = unpack_channel(tname, inp_dict)
            intent = describe_tool_intent(tname, channel, inp_dict)
            if not noise:
                tool_calls += 1
                valid_tool_spans.append(s)
                t_err, t_exc = classify_tool_output(tname, td.get("gen_ai.tool.output"))
                if t_err:
                    is_err = True
                    err_excerpt = t_exc
                    error_count += 1
                else:
                    de = detect_doc_error_text(tname, td.get("gen_ai.tool.output"))
                    if de:
                        doc_err = de
                        doc_error_count += 1

                if tname == "client_run_command":
                    buckets["doccmd"].append((st, st + dur_us))
                elif tname in ("bash", "await"):
                    buckets["shell"].append((st, st + dur_us))
                elif tname == "python_cell_exec":
                    buckets["python"].append((st, st + dur_us))
                else:
                    buckets["other_tool"].append((st, st + dur_us))

                stat = tool_channel_stats.setdefault(
                    channel,
                    {"channel": channel, "tool": tname, "count": 0, "errors": 0, "doc_errors": 0, "total_ms": 0.0},
                )
                stat["count"] += 1
                stat["total_ms"] = round(stat["total_ms"] + dur_ms, 1)
                if is_err:
                    stat["errors"] += 1
                if doc_err:
                    stat["doc_errors"] += 1
        elif op.startswith("agent_turn"):
            kind = "turn"

        child_ids = children_map.get(sid, [])
        waterfall.append(
            {
                "span_id": sid,
                "parent_id": parent_span_id(s),
                "depth": depth,
                "has_children": len(child_ids) > 0,
                "service": svc,
                "operation": op,
                "kind": kind,
                "badge": badge,
                "channel": channel,
                "intent": intent,
                "rel_start_ms": round(rel_start_ms, 2),
                "duration_ms": round(dur_ms, 2),
                "is_noise": noise,
                "is_genai": is_genai,
                "status": "ERROR" if is_err else otel_status,
                "is_error": is_err,
                "error_excerpt": err_excerpt,
                "doc_error": doc_err,
                "in_tokens": in_tok,
                "cache_tokens": cache_tok,
                "out_tokens": out_tok,
                "ttft_s": round(ttft, 3) if ttft is not None else None,
            }
        )
        for cid in child_ids:
            walk(cid, depth + 1, op)

    for rsid in roots:
        walk(rsid, 0, None)

    ordered_chats = sorted(valid_chat_spans, key=lambda x: safe_int(x.get("startTime")))
    user_prompts: list[str] = []
    interrupted = False
    prev_reqs: list[str] = []
    for c in ordered_chats:
        pairs = extract_user_prompts_from_input(td_by_id[str(c["spanID"])].get("gen_ai.input.messages"))
        if not pairs:
            continue
        cur: list[str] = []
        for txt, intr in pairs:
            if intr:
                interrupted = True
            cur.append(txt)
        if not prev_reqs:
            user_prompts.extend(cur)
        elif len(cur) >= len(prev_reqs) and cur[: len(prev_reqs)] == prev_reqs:
            user_prompts.extend(cur[len(prev_reqs) :])
        else:
            overlap = 0
            for k in range(min(len(prev_reqs), len(cur)), 0, -1):
                if prev_reqs[-k:] == cur[:k]:
                    overlap = k
                    break
            user_prompts.extend(cur[overlap:])
        prev_reqs = cur

    if not user_prompts:
        for sid, td in td_by_id.items():
            pairs = extract_user_prompts_from_input(td.get("gen_ai.input.messages"))
            if pairs:
                user_prompts = [p[0] for p in pairs]
                break

    # Build Turn-by-turn Replay with human-readable headline & compact accordion metadata
    replay: list[dict[str, Any]] = []
    tools_by_call_id: dict[str, dict[str, Any]] = {}
    tools_by_parent: dict[str, list[dict[str, Any]]] = {}
    for ts in valid_tool_spans:
        tsid = str(ts["spanID"])
        ttd = td_by_id[tsid]
        cid = str(ttd.get("gen_ai.tool.call.id") or "")
        if cid:
            tools_by_call_id[cid] = ts
        pid = parent_span_id(ts) or ""
        tools_by_parent.setdefault(pid, []).append(ts)

    for idx, cs in enumerate(ordered_chats, 1):
        csid = str(cs["spanID"])
        ctd = td_by_id[csid]
        pid = parent_span_id(cs) or ""
        turn_span = spans_by_id.get(pid) if (pid and str(spans_by_id.get(pid, {}).get("operationName", "")).startswith("agent_turn")) else None
        turn_label = str(turn_span.get("operationName")) if turn_span else f"agent_turn {idx}"
        turn_dur_ms = round(safe_int((turn_span or cs).get("duration")) / 1000.0, 1)
        chat_dur_ms = round(safe_int(cs.get("duration")) / 1000.0, 1)
        rel_start_ms = round(max(0.0, (safe_int((turn_span or cs).get("startTime")) - min_start) / 1000.0), 1)

        out_msgs = unwrap_json(ctd.get("gen_ai.output.messages"), max_depth=2)
        reasoning_parts: list[str] = []
        text_parts: list[str] = []
        tool_call_cards: list[dict[str, Any]] = []
        matched_tool_sids: set[str] = set()

        if isinstance(out_msgs, list):
            for m in out_msgs:
                if not isinstance(m, dict):
                    continue
                raw_parts = m.get("parts")
                if isinstance(raw_parts, list):
                    for p in coalesce_parts(raw_parts):
                        ptype = p.get("type")
                        if ptype == "reasoning" and p.get("content"):
                            reasoning_parts.append(str(p["content"]))
                        elif ptype == "text" and p.get("content"):
                            text_parts.append(str(p["content"]))
                        elif ptype == "tool_call" and p.get("name"):
                            tc_id = str(p.get("id") or "")
                            tc_name = str(p.get("name") or "")
                            tc_args = unwrap_json(p.get("arguments"), max_depth=2)
                            t_span = tools_by_call_id.get(tc_id)
                            t_card = _build_tool_card(tc_id, tc_name, tc_args, t_span, td_by_id)
                            if t_span:
                                matched_tool_sids.add(str(t_span["spanID"]))
                            tool_call_cards.append(t_card)
                elif isinstance(m.get("content"), str) and m["content"]:
                    text_parts.append(clean_text(m["content"]))

        for ts in sorted(tools_by_parent.get(pid, []), key=lambda x: safe_int(x.get("startTime"))):
            tsid = str(ts["spanID"])
            if tsid not in matched_tool_sids:
                ttd = td_by_id[tsid]
                tc_name = str(ttd.get("gen_ai.tool.name") or str(ts.get("operationName") or "").replace("execute_tool ", ""))
                tc_args = unwrap_json(ttd.get("gen_ai.tool.input"), max_depth=2)
                tool_call_cards.append(_build_tool_card(str(ttd.get("gen_ai.tool.call.id") or ""), tc_name, tc_args, ts, td_by_id))

        reasoning_full = "\n\n".join(reasoning_parts).strip()
        assistant_full = "\n\n".join(text_parts).strip()

        # Build concise headline for "What is this turn doing?"
        if tool_call_cards:
            if len(tool_call_cards) == 1:
                tc0 = tool_call_cards[0]
                headline = tc0["intent"] or tc0["channel"]
            else:
                headline = " + ".join(tc["channel"] for tc in tool_call_cards[:3]) + (
                    f" 等 {len(tool_call_cards)} 个调用" if len(tool_call_cards) > 3 else ""
                )
        elif assistant_full:
            headline = f"回复用户：{one_line(assistant_full, 72)}"
        elif reasoning_full:
            headline = f"推理：{one_line(reasoning_full, 72)}"
        else:
            headline = "空轮次 / 流式中断"

        in_tok = safe_int(ctd.get("gen_ai.usage.input_tokens"))
        cache_tok = get_cache_tokens(ctd)
        out_tok = safe_int(ctd.get("gen_ai.usage.output_tokens"))
        ttft = safe_float(ctd.get("gen_ai.client.time_to_first_token"))
        turn_err_count = sum(1 for tc in tool_call_cards if tc["is_error"])
        turn_doc_err_count = sum(1 for tc in tool_call_cards if tc["doc_error"])

        replay.append(
            {
                "turn_index": idx,
                "turn_label": turn_label,
                "turn_span_id": pid if turn_span else csid,
                "chat_span_id": csid,
                "model": str(ctd.get("gen_ai.response.model") or ctd.get("gen_ai.request.model") or ""),
                "start_time": fmt_ts_ms(safe_int((turn_span or cs).get("startTime"))),
                "rel_start_ms": rel_start_ms,
                "duration_ms": turn_dur_ms,
                "chat_duration_ms": chat_dur_ms,
                "ttft_s": round(ttft, 3) if ttft is not None else None,
                "in_tokens": in_tok,
                "cache_tokens": cache_tok,
                "out_tokens": out_tok,
                "finish_reason": str(ctd.get("gen_ai.response.finish_reasons") or ""),
                "headline": headline,
                "reasoning_brief": one_line(reasoning_full, 110),
                "reasoning": reasoning_full,
                "assistant_brief": one_line(assistant_full, 110),
                "assistant_text": assistant_full,
                "error_count": turn_err_count,
                "doc_error_count": turn_doc_err_count,
                "tool_calls": tool_call_cards,
            }
        )

    bucket_ms = {k: round(merge_intervals_ms(v), 1) for k, v in buckets.items()}
    all_work = [iv for ivs in buckets.values() for iv in ivs]
    active_work_ms = merge_intervals_ms(all_work)
    bucket_ms["framework_idle"] = round(max(0.0, total_dur_ms - active_work_ms), 1)

    cache_hit_pct = round((total_cache_tok / total_in_tok) * 100.0, 1) if total_in_tok > 0 else 0.0
    cost = estimate_cost(total_in_tok, total_cache_tok, total_out_tok)
    is_empty_companion = len(spans_by_id) <= 1 and llm_calls == 0 and tool_calls == 0

    summary = {
        "trace_id": trace_id,
        "session_id": session_id,
        "user_id": user_id,
        "env": env,
        "root_service": root_svc,
        "root_operation": root_op,
        "start_time": fmt_ts_ms(min_start),
        "start_time_us": min_start,
        "duration_ms": round(total_dur_ms, 1),
        "services": services,
        "service_count": len(services),
        "max_depth": max_depth + 1,
        "span_count": len(spans_by_id),
        "clean_span_count": sum(1 for w in waterfall if not w["is_noise"]),
        "namespace": namespace,
        "pod": pod,
        "datacenter": datacenter,
        "models": models_seen,
        "llm_calls": llm_calls,
        "tool_calls": tool_calls,
        "in_tokens": total_in_tok,
        "cache_tokens": total_cache_tok,
        "out_tokens": total_out_tok,
        "peak_in_tokens": peak_in_tok,
        "cache_hit_pct": cache_hit_pct,
        "ttft_min": round(min(ttfts), 3) if ttfts else None,
        "ttft_max": round(max(ttfts), 3) if ttfts else None,
        "cost": cost,
        "error_count": error_count,
        "doc_error_count": doc_error_count,
        "interrupted": interrupted,
        "is_empty_companion": is_empty_companion,
        "user_prompts": user_prompts,
        "first_user_prompt": user_prompts[0] if user_prompts else "",
        "buckets_ms": bucket_ms,
        "file_size": path.stat().st_size,
    }

    metrics = {
        "buckets_ms": bucket_ms,
        "total_duration_ms": round(total_dur_ms, 1),
        "turn_tokens": turn_token_series,
        "tool_channels": sorted(tool_channel_stats.values(), key=lambda x: (-x["count"], -x["total_ms"])),
        "slowest_spans": sorted(
            [w for w in waterfall if not w["is_noise"] and w["kind"] in ("llm", "tool")],
            key=lambda x: -x["duration_ms"],
        )[:12],
    }

    return {
        "trace_id": trace_id,
        "file_path": str(path),
        "summary": summary,
        "waterfall": waterfall,
        "replay": replay,
        "metrics": metrics,
        "_spans_by_id": spans_by_id,
        "_td_by_id": td_by_id,
    }


def _build_tool_card(
    call_id: str,
    tool_name: str,
    tc_args: Any,
    t_span: dict[str, Any] | None,
    td_by_id: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    inp_dict = tc_args if isinstance(tc_args, dict) else {}
    channel, badge = unpack_channel(tool_name, inp_dict)
    intent = describe_tool_intent(tool_name, channel, inp_dict)
    dur_ms = 0.0
    is_err = False
    err_excerpt = ""
    doc_err = None
    output_text = ""
    output_kind = "text"
    output_len = 0
    output_brief = "(无返回)"
    span_id = ""
    est_tokens = 0

    if t_span:
        span_id = str(t_span["spanID"])
        ttd = td_by_id[span_id]
        dur_ms = round(safe_int(t_span.get("duration")) / 1000.0, 1)
        est_tokens = safe_int(ttd.get("gen_ai.tool.output_estimate_tokens"))
        raw_out = ttd.get("gen_ai.tool.output")
        is_err, err_excerpt = classify_tool_output(tool_name, raw_out)
        if not is_err:
            doc_err = detect_doc_error_text(tool_name, raw_out)
        parsed = unwrap_json(raw_out, max_depth=3)
        output_brief = summarize_output_one_line(tool_name, parsed, is_err, err_excerpt)
        output_text, output_kind, output_len = format_readable_payload(parsed, limit=25000)

    code_snippet = ""
    code_lang = ""
    if tool_name == "client_run_command" and isinstance(inp_dict.get("args"), dict):
        if inp_dict.get("command") == "wps_doc_js" and inp_dict["args"].get("code"):
            code_snippet = clean_text(inp_dict["args"]["code"])
            code_lang = "javascript"
        elif inp_dict.get("command") in JS_CMDS and (inp_dict["args"].get("code") or inp_dict["args"].get("script")):
            code_snippet = clean_text(inp_dict["args"].get("code") or inp_dict["args"].get("script"))
            code_lang = "javascript"
    elif tool_name == "python_cell_exec" and inp_dict.get("code"):
        code_snippet = clean_text(inp_dict["code"])
        code_lang = "python"
    elif tool_name == "bash" and inp_dict.get("command"):
        code_snippet = clean_text(inp_dict["command"])
        code_lang = "bash"

    inp_text, inp_kind, inp_len = format_readable_payload(tc_args, limit=15000)

    return {
        "call_id": call_id,
        "span_id": span_id,
        "tool_name": tool_name,
        "channel": channel,
        "badge": badge,
        "intent": intent,
        "duration_ms": dur_ms,
        "est_tokens": est_tokens,
        "is_error": is_err,
        "error_excerpt": err_excerpt,
        "doc_error": doc_err,
        "input_text": inp_text,
        "input_kind": inp_kind,
        "input_len": inp_len,
        "code_snippet": code_snippet[:20000] if code_snippet else "",
        "code_lang": code_lang,
        "output_brief": output_brief,
        "output_text": output_text,
        "output_kind": output_kind,
        "output_len": output_len,
    }


def build_span_detail(parsed_trace: dict[str, Any], span_id: str) -> dict[str, Any] | None:
    spans_by_id = parsed_trace.get("_spans_by_id") or {}
    td_by_id = parsed_trace.get("_td_by_id") or {}
    s = spans_by_id.get(span_id)
    if not s:
        return None
    td = td_by_id.get(span_id) or {}
    op = str(s.get("operationName") or "")
    svc = str((s.get("process") or {}).get("serviceName") or "")
    dur_ms = round(safe_int(s.get("duration")) / 1000.0, 2)
    ttft = safe_float(td.get("gen_ai.client.time_to_first_token"))

    header = {
        "operation": op,
        "service": svc,
        "duration_ms": dur_ms,
        "status": str(td.get("otel.status_code") or "OK"),
        "span_kind": str(td.get("span.kind") or "UNSET"),
        "ttft_s": round(ttft, 3) if ttft is not None else None,
        "start_time": fmt_ts_ms(safe_int(s.get("startTime"))),
        "conv_id": str(td.get("gen_ai.conversation.id") or ""),
        "user_id": str(td.get("metadata.user_id") or ""),
        "response_id": str(td.get("gen_ai.response.id") or ""),
        "model": str(td.get("gen_ai.response.model") or td.get("gen_ai.request.model") or ""),
        "finish_reason": str(td.get("gen_ai.response.finish_reasons") or ""),
        "trace_id": str(s.get("traceID") or parsed_trace["trace_id"]),
        "span_id": span_id,
        "parent_span_id": parent_span_id(s) or "",
        "in_tokens": safe_int(td.get("gen_ai.usage.input_tokens")),
        "cache_tokens": get_cache_tokens(td),
        "out_tokens": safe_int(td.get("gen_ai.usage.output_tokens")),
    }

    genai: dict[str, Any] = {"type": "other"}
    if "gen_ai.input.messages" in td or "gen_ai.output.messages" in td:
        in_msgs = unwrap_json(td.get("gen_ai.input.messages"), max_depth=2)
        out_msgs = unwrap_json(td.get("gen_ai.output.messages"), max_depth=2)
        genai = {
            "type": "chat",
            "input_messages": _normalize_messages(in_msgs),
            "output_messages": _normalize_messages(out_msgs),
        }
    elif op.startswith("execute_tool ") or "gen_ai.tool.name" in td:
        tname = str(td.get("gen_ai.tool.name") or op.replace("execute_tool ", ""))
        inp = unwrap_json(td.get("gen_ai.tool.input"), max_depth=3)
        out = unwrap_json(td.get("gen_ai.tool.output"), max_depth=3)
        is_err, err_excerpt = classify_tool_output(tname, td.get("gen_ai.tool.output"))
        doc_err = None if is_err else detect_doc_error_text(tname, td.get("gen_ai.tool.output"))
        inp_dict = inp if isinstance(inp, dict) else {}
        ch, _ = unpack_channel(tname, inp_dict)
        inp_str, inp_kind, inp_len = format_readable_payload(inp, limit=60000)
        out_str, out_kind, out_len = format_readable_payload(out, limit=80000)
        genai = {
            "type": "tool",
            "tool_name": tname,
            "channel": ch,
            "intent": describe_tool_intent(tname, ch, inp_dict),
            "call_id": str(td.get("gen_ai.tool.call.id") or ""),
            "is_error": is_err,
            "error_excerpt": err_excerpt,
            "doc_error": doc_err,
            "input": inp_str,
            "input_kind": inp_kind,
            "input_len": inp_len,
            "output_brief": summarize_output_one_line(tname, out, is_err, err_excerpt),
            "output": out_str,
            "output_kind": out_kind,
            "output_len": out_len,
        }

    attributes: list[dict[str, Any]] = []
    for t in s.get("tags", []) or []:
        if not isinstance(t, dict) or "key" not in t:
            continue
        k = str(t["key"])
        v = t.get("value")
        v_str = clean_text(v) if v is not None else ""
        full_len = len(v_str)
        truncated = False
        if full_len > 4000:
            v_str = v_str[:4000]
            truncated = True
        attributes.append({"key": k, "type": str(t.get("type") or ""), "value": v_str, "truncated": truncated, "full_len": full_len})
    attributes.sort(key=lambda x: x["key"])

    proc = s.get("process") or {}
    proc_tags = [
        {"key": str(t["key"]), "value": clean_text(t.get("value") or "")}
        for t in (proc.get("tags") or [])
        if isinstance(t, dict) and "key" in t
    ]

    raw_compact = {
        "traceID": s.get("traceID"),
        "spanID": s.get("spanID"),
        "operationName": s.get("operationName"),
        "references": s.get("references"),
        "startTime": s.get("startTime"),
        "duration": s.get("duration"),
        "process": proc,
        "logs": s.get("logs") or [],
        "tags": [
            {
                "key": t["key"],
                "type": t.get("type"),
                "value": (clean_text(t.get("value"))[:2000] + f"... [truncated {len(str(t.get('value')))} chars]")
                if len(str(t.get("value") or "")) > 2000
                else clean_text(t.get("value")) if isinstance(t.get("value"), str) else t.get("value"),
            }
            for t in (s.get("tags") or [])
            if isinstance(t, dict) and "key" in t
        ],
    }

    return {
        "header": header,
        "genai": genai,
        "attributes": attributes,
        "process": {"serviceName": svc, "tags": proc_tags},
        "raw": raw_compact,
    }


def _normalize_messages(msgs: Any) -> list[dict[str, Any]]:
    """Normalize conversation messages into compact summary-bearing items for accordion UI."""
    if not isinstance(msgs, list):
        return []
    out: list[dict[str, Any]] = []
    for m in msgs:
        if not isinstance(m, dict):
            continue
        role = str(m.get("role") or "unknown")
        norm_parts: list[dict[str, Any]] = []
        raw_parts = m.get("parts")
        if isinstance(raw_parts, list):
            for p in coalesce_parts(raw_parts):
                ptype = str(p.get("type") or "text")
                if ptype == "tool_call":
                    if not p.get("name"):
                        continue
                    unwrapped_args = unwrap_json(p.get("arguments"), max_depth=2)
                    args_str, args_kind, args_len = format_readable_payload(unwrapped_args, limit=30000)
                    inp_d = unwrapped_args if isinstance(unwrapped_args, dict) else {}
                    tname = str(p.get("name") or "")
                    ch, _ = unpack_channel(tname, inp_d)
                    norm_parts.append(
                        {
                            "type": "tool_call",
                            "id": str(p.get("id") or ""),
                            "name": tname,
                            "channel": ch,
                            "brief": describe_tool_intent(tname, ch, inp_d),
                            "arguments": args_str,
                            "kind": args_kind,
                            "char_len": args_len,
                        }
                    )
                elif ptype in ("tool_call_response", "tool_result"):
                    resp_val = p.get("response") if "response" in p else p.get("content")
                    unwrapped_resp = unwrap_json(resp_val, max_depth=3)
                    resp_str, resp_kind, resp_len = format_readable_payload(unwrapped_resp, limit=40000)
                    tname = str(p.get("name") or "")
                    norm_parts.append(
                        {
                            "type": "tool_response",
                            "id": str(p.get("id") or ""),
                            "name": tname,
                            "brief": summarize_output_one_line(tname, unwrapped_resp, False, ""),
                            "content": resp_str,
                            "kind": resp_kind,
                            "char_len": resp_len,
                        }
                    )
                else:
                    txt, kind, clen = format_readable_payload(p.get("content") or "", limit=40000)
                    norm_parts.append(
                        {
                            "type": ptype,
                            "brief": one_line(txt, 95),
                            "content": txt,
                            "kind": kind,
                            "char_len": clen,
                        }
                    )
        elif m.get("content") is not None:
            txt, kind, clen = format_readable_payload(m.get("content"), limit=40000)
            norm_parts.append({"type": "text", "brief": one_line(txt, 95), "content": txt, "kind": kind, "char_len": clen})

        # Compute a single-line summary & total char count for the whole message row
        total_chars = sum(p.get("char_len", 0) for p in norm_parts)
        briefs = [p.get("brief") or p.get("channel") or p.get("name") or "" for p in norm_parts if p]
        msg_brief = one_line(" | ".join(b for b in briefs if b), 100) or f"({role})"
        out.append({"role": role, "brief": msg_brief, "char_len": total_chars, "parts": norm_parts})
    return out


class TraceStore:
    """Thread-safe trace directory / single-file manager with mtime caching."""

    def __init__(
        self,
        target_path: Path | None = None,
        cases_path: Path | None = None,
        verdicts_path: Path | None = None,
        scores_path: Path | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self.target_path: Path | None = None
        self.cases_path: Path | None = cases_path
        self.verdicts_path: Path | None = verdicts_path
        self.scores_path: Path | None = scores_path
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._index_meta: dict[str, Any] = {}
        self._cases_by_sid: dict[str, dict[str, Any]] = {}
        self._verdicts_by_sid: dict[str, dict[str, Any]] = {}
        self._scores_by_key: dict[str, dict[str, Any]] = {}
        if target_path:
            self.set_target(target_path, cases_path, verdicts_path, scores_path)

    def set_target(
        self,
        target_path: Path,
        cases_path: Path | None = None,
        verdicts_path: Path | None = None,
        scores_path: Path | None = None,
    ) -> None:
        p = target_path.expanduser().resolve()
        if not p.exists():
            raise FileNotFoundError(f"路径不存在: {p}")
        with self._lock:
            self.target_path = p
            self._cache.clear()
            self._index_meta = {}
            self._cases_by_sid = {}
            self._verdicts_by_sid = {}
            self._scores_by_key = {}
            self.cases_path = cases_path
            self.verdicts_path = verdicts_path
            self.scores_path = scores_path
            self._load_sidecars()

    def _base_dir(self) -> Path | None:
        if not self.target_path:
            return None
        return self.target_path if self.target_path.is_dir() else self.target_path.parent

    def _load_sidecars(self) -> None:
        bdir = self._base_dir()
        if not bdir:
            return
        idx_file = bdir / "_index.json"
        if idx_file.is_file():
            try:
                self._index_meta = json.loads(idx_file.read_text(encoding="utf-8"))
            except Exception:
                self._index_meta = {}

        round_name = bdir.name
        auto_out_dir = bdir.parent.parent / "out" / round_name
        c_path = self.cases_path or (bdir / "_cases.json" if (bdir / "_cases.json").is_file() else (auto_out_dir / "_cases.json" if (auto_out_dir / "_cases.json").is_file() else None))
        v_path = self.verdicts_path or (bdir / "_verdicts.json" if (bdir / "_verdicts.json").is_file() else (auto_out_dir / "_verdicts.json" if (auto_out_dir / "_verdicts.json").is_file() else None))

        if c_path and c_path.is_file():
            try:
                cdata = json.loads(c_path.read_text(encoding="utf-8"))
                for c in cdata.get("cases", []) if isinstance(cdata, dict) else []:
                    sid = str(c.get("sid") or c.get("session_id") or "")
                    if sid:
                        self._cases_by_sid[sid] = c
            except Exception:
                pass

        if v_path and v_path.is_file():
            try:
                vdata = json.loads(v_path.read_text(encoding="utf-8"))
                vlist = vdata.get("verdicts", vdata) if isinstance(vdata, dict) else vdata
                if isinstance(vlist, list):
                    for v in vlist:
                        if isinstance(v, dict):
                            sid = str(v.get("sid") or v.get("session_id") or "")
                            if sid:
                                self._verdicts_by_sid[sid] = v
            except Exception:
                pass

        if self.scores_path and self.scores_path.is_file():
            self._load_scores(self.scores_path)

    def _load_scores(self, spath: Path) -> None:
        try:
            if spath.suffix.lower() == ".json":
                data = json.loads(spath.read_text(encoding="utf-8"))
                items = data if isinstance(data, list) else (data.get("questions") or data.get("results") or [])
                if isinstance(items, list):
                    for it in items:
                        if not isinstance(it, dict):
                            continue
                        for k in (it.get("trace_id"), it.get("session_id"), it.get("question_id"), it.get("qid")):
                            if k:
                                self._scores_by_key[str(k)] = it
            elif spath.suffix.lower() == ".csv":
                with spath.open("r", encoding="utf-8-sig", newline="") as f:
                    for row in csv.DictReader(f):
                        for k in (row.get("trace_id"), row.get("session_id"), row.get("question_id"), row.get("qid")):
                            if k:
                                self._scores_by_key[str(k)] = dict(row)
        except Exception:
            pass

    def _iter_trace_files(self) -> list[Path]:
        if not self.target_path:
            return []
        if self.target_path.is_file():
            return [self.target_path]
        return sorted(p for p in self.target_path.iterdir() if p.is_file() and TRACE_FILE_RE.match(p.name))

    def get_parsed(self, trace_id: str) -> dict[str, Any] | None:
        with self._lock:
            files = self._iter_trace_files()
            target_file = next((f for f in files if f.stem == trace_id), None)
            if not target_file:
                return None
            mtime = target_file.stat().st_mtime
            cached = self._cache.get(trace_id)
            if cached and cached[0] == mtime:
                return cached[1]
            parsed = parse_trace_file(target_file, index_env=self._index_meta.get("env"))
            self._attach_sidecars(parsed["summary"])
            self._cache[trace_id] = (mtime, parsed)
            return parsed

    def _attach_sidecars(self, summary: dict[str, Any]) -> None:
        sid = summary.get("session_id") or ""
        tid = summary.get("trace_id") or ""
        if sid and sid in self._cases_by_sid:
            c = self._cases_by_sid[sid]
            summary["case_meta"] = {
                "idx": c.get("idx"),
                "cat": c.get("cat") or "",
                "label": c.get("label") or c.get("title") or "",
                "reported_duration_s": c.get("reported_duration_s"),
            }
        if sid and sid in self._verdicts_by_sid:
            v = self._verdicts_by_sid[sid]
            summary["verdict_meta"] = {
                "primary_category": v.get("primary_category") or "",
                "primary_code": v.get("primary_code") or "",
                "evidence_level": v.get("evidence_level") or "",
                "one_line_root_cause": v.get("one_line_root_cause") or "",
            }
        sc = self._scores_by_key.get(tid) or self._scores_by_key.get(sid)
        if sc:
            summary["score_meta"] = sc

    def list_all(self) -> dict[str, Any]:
        with self._lock:
            files = self._iter_trace_files()
            traces: list[dict[str, Any]] = []
            parse_errors: list[dict[str, str]] = []
            for f in files:
                try:
                    parsed = self.get_parsed(f.stem)
                    if parsed:
                        traces.append(parsed["summary"])
                except Exception as exc:
                    parse_errors.append({"file": f.name, "error": str(exc)})

            traces.sort(key=lambda x: x.get("start_time_us", 0))

            sess_map: dict[str, list[dict[str, Any]]] = {}
            for t in traces:
                key = t.get("session_id") or f"trace:{t['trace_id']}"
                sess_map.setdefault(key, []).append(t)

            sessions: list[dict[str, Any]] = []
            for sid, items in sess_map.items():
                items.sort(key=lambda x: x.get("start_time_us", 0))
                non_empty = [it for it in items if not it.get("is_empty_companion")] or items
                first = non_empty[0]
                sessions.append(
                    {
                        "session_id": sid,
                        "trace_ids": [it["trace_id"] for it in items],
                        "trace_count": len(items),
                        "env": first.get("env", "unknown"),
                        "start_time": first.get("start_time", ""),
                        "start_time_us": first.get("start_time_us", 0),
                        "total_duration_ms": round(sum(it.get("duration_ms", 0) for it in non_empty), 1),
                        "llm_calls": sum(it.get("llm_calls", 0) for it in non_empty),
                        "tool_calls": sum(it.get("tool_calls", 0) for it in non_empty),
                        "in_tokens": sum(it.get("in_tokens", 0) for it in non_empty),
                        "cache_tokens": sum(it.get("cache_tokens", 0) for it in non_empty),
                        "out_tokens": sum(it.get("out_tokens", 0) for it in non_empty),
                        "peak_in_tokens": max((it.get("peak_in_tokens", 0) for it in non_empty), default=0),
                        "cost": round(sum(it.get("cost", 0.0) for it in non_empty), 4),
                        "error_count": sum(it.get("error_count", 0) for it in non_empty),
                        "doc_error_count": sum(it.get("doc_error_count", 0) for it in non_empty),
                        "interrupted": any(it.get("interrupted") for it in non_empty),
                        "first_user_prompt": next((it.get("first_user_prompt") for it in non_empty if it.get("first_user_prompt")), ""),
                        "case_meta": first.get("case_meta"),
                        "verdict_meta": first.get("verdict_meta"),
                        "score_meta": first.get("score_meta"),
                    }
                )

            sessions.sort(key=lambda x: ((x.get("case_meta") or {}).get("idx") or 999999, x.get("start_time_us", 0)))

            return {
                "target_path": str(self.target_path) if self.target_path else "",
                "round": self._index_meta.get("round") or (self.target_path.name if self.target_path else ""),
                "env": self._index_meta.get("env") or (traces[0]["env"] if traces else ""),
                "trace_count": len(traces),
                "session_count": len(sessions),
                "traces": traces,
                "sessions": sessions,
                "parse_errors": parse_errors,
            }


STATIC_MIME_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml; charset=utf-8",
}


def make_handler(store: TraceStore) -> type[http.server.BaseHTTPRequestHandler]:
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            pass

        def _send_json(self, obj: Any, status: int = 200) -> None:
            raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _send_file(self, path: Path) -> None:
            if not path.is_file():
                self.send_error(404, "Not found")
                return
            data = path.read_bytes()
            content_type = STATIC_MIME_TYPES.get(path.suffix.lower())
            if not content_type:
                ctype, _ = mimetypes.guess_type(str(path))
                content_type = (ctype or "application/octet-stream") + (
                    "; charset=utf-8" if (ctype or "").startswith("text/") else ""
                )
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path

            if path == "/" or path == "/index.html":
                self._send_file(STATIC_DIR / "index.html")
                return
            if path == "/beautify-1.15.4.js":
                self._send_file(STATIC_DIR / "beautify-1.15.4.js")
                return
            if path == "/api/health":
                self._send_json({"ok": True, "target_path": str(store.target_path or "")})
                return
            if path == "/api/list":
                try:
                    self._send_json(store.list_all())
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=500)
                return
            if path.startswith("/api/trace/"):
                tid = urllib.parse.unquote(path[len("/api/trace/") :]).strip("/")
                data = store.get_parsed(tid)
                if not data:
                    self._send_json({"error": f"Trace not found: {tid}"}, status=404)
                    return
                self._send_json(
                    {
                        "trace_id": data["trace_id"],
                        "summary": data["summary"],
                        "waterfall": data["waterfall"],
                        "replay": data["replay"],
                        "metrics": data["metrics"],
                    }
                )
                return
            if path.startswith("/api/span/"):
                rest = path[len("/api/span/") :].strip("/").split("/", 1)
                if len(rest) != 2:
                    self._send_json({"error": "Invalid span path"}, status=400)
                    return
                tid = urllib.parse.unquote(rest[0])
                sid = urllib.parse.unquote(rest[1])
                data = store.get_parsed(tid)
                if not data:
                    self._send_json({"error": f"Trace not found: {tid}"}, status=404)
                    return
                detail = build_span_detail(data, sid)
                if not detail:
                    self._send_json({"error": f"Span not found: {sid}"}, status=404)
                    return
                self._send_json(detail)
                return

            self.send_error(404, "Not found")

        def do_POST(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path == "/api/load-path":
                length = safe_int(self.headers.get("Content-Length"), 0)
                body = self.rfile.read(length) if length > 0 else b"{}"
                try:
                    req = json.loads(body.decode("utf-8"))
                    new_path = Path(str(req.get("path") or "").strip())
                    c_path = Path(req["cases"]) if req.get("cases") else None
                    v_path = Path(req["verdicts"]) if req.get("verdicts") else None
                    s_path = Path(req["scores"]) if req.get("scores") else None
                    store.set_target(new_path, c_path, v_path, s_path)
                    self._send_json(store.list_all())
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=400)
                return
            self.send_error(404, "Not found")

    return Handler


class ThreadedHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main() -> int:
    parser = argparse.ArgumentParser(description="Cowork Trace Viewer — Local web UI for lingxiclaw traces.")
    parser.add_argument("path", nargs="?", default="", help="Trace directory or single .txt trace file")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="Bind port (default: 8765; 0 for random free port)")
    parser.add_argument("--cases", default="", help="Optional _cases.json path")
    parser.add_argument("--verdicts", default="", help="Optional _verdicts.json path")
    parser.add_argument("--scores", default="", help="Optional score results json/csv path")
    parser.add_argument("--no-open", action="store_true", help="Do not auto-open browser")
    args = parser.parse_args()

    target = Path(args.path) if args.path else None
    cases = Path(args.cases) if args.cases else None
    verdicts = Path(args.verdicts) if args.verdicts else None
    scores = Path(args.scores) if args.scores else None

    try:
        store = TraceStore(target, cases, verdicts, scores)
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1

    handler_cls = make_handler(store)
    server = None
    bind_port = args.port
    for _ in range(20):
        try:
            server = ThreadedHTTPServer((args.host, bind_port), handler_cls)
            break
        except OSError:
            if args.port == 0:
                raise
            bind_port += 1

    if server is None:
        print(f"[ERROR] 无法绑定端口 {args.port}~{bind_port}", file=sys.stderr)
        return 1

    actual_port = server.server_address[1]
    url = f"http://{args.host}:{actual_port}/"
    print(f"Cowork Trace Viewer running at {url}")
    if store.target_path:
        print(f"Loaded target: {store.target_path}")
    sys.stdout.flush()

    if not args.no_open:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
