#!/usr/bin/env python3
"""Deterministic CLI for cowork-trace-to-eval:
extract, check-query, check-path, calibrate, and verify-bundle.
Never modifies any formal evaluation bank directory.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import os
import re
import shutil
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

DEFAULT_SHARED_CONFIG = Path.home() / ".config" / "cowork-skills" / "env.local.json"
SKILL_ROOT_CANDIDATES = (
    Path.home() / ".agents" / "skills",
    Path.home() / ".cursor" / "skills",
    Path.home() / ".codex" / "skills",
    Path.home() / ".claude" / "skills",
    Path.home() / ".dsh" / "skills",
)
VALID_APP_TYPES = {"WPS", "ET", "WPP", "PDF"}
VALID_SELECTION_KINDS = {"all", "paragraphs", "cell"}

VALID_OPERATORS = {
    "",
    "=",
    "==",
    "!=",
    "includes",
    "notIncludes",
    "in",
    "notIn",
    "match",
    "<",
    "<=",
    ">",
    ">=",
    "equals-0",
    "equals-1",
    "equals-2",
    "equals-3",
    "equals-4",
    "equals-5",
    "round-0",
    "round-1",
    "round-2",
    "round-3",
}

DOC_CHANNEL_PREFIXES = (
    "wps_doc_js",
    "jsrunner",
    "kwpsjsrunner",
    "wps_read",
    "wps_text",
    "wps_format",
    "wps_object",
    "wps_typeset",
    "wps_ai_table_style",
)
NON_DOC_CLUE_TOOLS = {"load_skill", "jsapi_wiki", "jsapisearch"}

SECRET_RE = re.compile(r"(eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{10,}|kso_jwt_token=[A-Za-z0-9._-]+)")
WIN_PATH_RE = re.compile(r"(?<![A-Za-z0-9_])[A-Za-z]:[\\/][^\s\"'<>|]+")
PHONE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")

_OP_MARKER = re.compile(r"（(\d+)）|\((\d+)\)")
_OP_QUOTED = re.compile(r'“[^”]*”|「[^」]*」|『[^』]*』|"[^"\n]*"')

STRUCT_CLUE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("多表格/表格操作", re.compile(r"(Tables\.Item\([2-9]\)|doc\.Tables\.Count|w:tbl|tbl\.Cell)", re.I)),
    ("合并单元格", re.compile(r"(gridSpan|vMerge|合并单元格|tbl\.Range\.Cells)", re.I)),
    ("Word复杂域/公式域", re.compile(r"(w:fldChar|w:instrText|wdField|Fields\.Add|qCustom\(['\"]field['\"]\)|SUM\()", re.I)),
    ("目录/书签/交叉引用", re.compile(r"(TOC|bookmark|未定义书签|未找到目录项|引用源未找到|insertToc)", re.I)),
    ("页眉页脚/分节", re.compile(r"(Footers|Headers|Sections|PAGE|NUMPAGES|w:sectPr)", re.I)),
    ("文档保护/批注/修订", re.compile(r"(documentProtection|Comments|Revisions|TrackRevisions)", re.I)),
    ("图片/文本框/艺术字", re.compile(r"(Drawings|InlineShapes|TextBox|WordArt|w:drawing)", re.I)),
]


class EvalkitError(RuntimeError):
    """Expected user/validation error without Python traceback."""


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_json(path: Path) -> Any:
    if not path.is_file():
        raise EvalkitError(f"JSON 文件不存在: {path}")
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise EvalkitError(f"JSON 解析失败 ({path}): {exc}") from exc


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def expand_path_str(raw: str | None) -> Path | None:
    if not raw or not str(raw).strip():
        return None
    s = os.path.expandvars(os.path.expanduser(str(raw).strip()))
    if "%" in s:
        return None
    return Path(s)


def _safe_is_file(path: Path | None) -> bool:
    if path is None:
        return False
    try:
        return path.is_file()
    except OSError:
        return False


def _safe_is_dir(path: Path | None) -> bool:
    if path is None:
        return False
    try:
        return path.is_dir()
    except OSError:
        return False


def _detect_cwd_kos_root() -> Path | None:
    """Fallback: detect wps_kos root from current working directory (sandbox-friendly)."""
    cwd = Path.cwd().resolve()
    for base in (cwd, *cwd.parents[:3]):
        for cand in (base, base / "wps_kos"):
            if _safe_is_file(cand / "exam_questions" / "data-json" / "roots.json"):
                return cand
    return None


def load_shared_env_config(cli_config: str | None = None) -> dict[str, Any]:
    cfg_path = (
        expand_path_str(cli_config)
        or expand_path_str(os.environ.get("COWORK_SKILLS_CONFIG"))
        or DEFAULT_SHARED_CONFIG
    )
    if _safe_is_file(cfg_path):
        return load_json(cfg_path)
    return {}


def resolve_sibling_script(skill_name: str, rel_script: str, explicit: str | None = None) -> Path | None:
    if explicit:
        p = expand_path_str(explicit)
        if _safe_is_file(p):
            return p.resolve()
    # 1. Sibling directory next to current skill (works across any AI client root)
    sibling = Path(__file__).resolve().parents[2] / skill_name / rel_script
    if _safe_is_file(sibling):
        return sibling.resolve()
    # 2. Well-known skill roots
    for root in SKILL_ROOT_CANDIDATES:
        cand = root / skill_name / rel_script
        if _safe_is_file(cand):
            return cand.resolve()
    return None


def resolve_tool_paths(cli_config: str | None = None) -> dict[str, Path | None]:
    explicit_cfg_given = bool(cli_config or os.environ.get("COWORK_SKILLS_CONFIG"))
    cfg = load_shared_env_config(cli_config)
    tools = cfg.get("tools") if isinstance(cfg.get("tools"), dict) else {}
    kos_root = expand_path_str(cfg.get("kos_repo_root"))
    if not kos_root and not explicit_cfg_given:
        kos_root = _detect_cwd_kos_root()

    data_json = expand_path_str(tools.get("data_json_dir"))
    if not data_json and kos_root:
        data_json = kos_root / "exam_questions" / "data-json"

    score_engine = expand_path_str(tools.get("score_engine_dir"))
    if not score_engine and kos_root:
        score_engine = kos_root / "cowork_tools_separation" / "cowork_scorer" / "score_engine"

    tracekit = resolve_sibling_script(
        "cowork-trace-analysis",
        "scripts/tracekit.py",
        explicit=tools.get("tracekit_path"),
    )
    return {
        "data_json": data_json,
        "score_engine": score_engine,
        "tracekit": tracekit,
    }


def validate_selections_schema(sel_obj: Any, expected_turns: int | None) -> list[str]:
    """Aligned with cowork_runner/runner/exam_cowork/document_selection.py."""
    errs: list[str] = []
    if not isinstance(sel_obj, list):
        return ["runner_files/Selections.json 必须是 JSON 数组（与每轮指令一一对应）"]
    if expected_turns is not None and len(sel_obj) != expected_turns:
        errs.append(f"runner_files/Selections.json 长度 ({len(sel_obj)}) 与指令轮数 ({expected_turns}) 不一致")
    for idx, item in enumerate(sel_obj, 1):
        if item is None:
            continue
        if not isinstance(item, dict):
            errs.append(f"Selections.json 第 {idx} 项必须为 null 或对象")
            continue
        kind = item.get("kind")
        if kind not in VALID_SELECTION_KINDS:
            errs.append(f"Selections.json 第 {idx} 项 kind 无效: {kind!r} (允许: all|paragraphs|cell)")
            continue
        if kind == "paragraphs":
            s, e = item.get("start"), item.get("end")
            if isinstance(s, bool) or isinstance(e, bool) or not isinstance(s, int) or not isinstance(e, int) or s < 1 or e < s:
                errs.append(f"Selections.json 第 {idx} 项 paragraphs 需要合法正整数 start <= end")
        elif kind == "cell":
            r, c, t = item.get("row"), item.get("column"), item.get("table")
            if any(isinstance(v, bool) or not isinstance(v, int) or v < 1 for v in (r, c, t)):
                errs.append(f"Selections.json 第 {idx} 项 cell 必须显式提供正整数 row/column/table")
    return errs


def load_tracekit_module(tracekit_path: Path | None):
    if tracekit_path is None or not tracekit_path.is_file():
        raise EvalkitError(
            "找不到上游 tracekit.py；请安装 cowork-trace-analysis，或在 "
            f"{DEFAULT_SHARED_CONFIG} 中配置 tools.tracekit_path，或传入 --tracekit"
        )
    spec = importlib.util.spec_from_file_location("cowork_tracekit", tracekit_path)
    if spec is None or spec.loader is None:
        raise EvalkitError(f"无法加载 tracekit.py: {tracekit_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def split_numbered_operations(text: str) -> list[str]:
    """Aligned 1:1 with cowork_runner/runner/exam_cowork/operation_prompts.py."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    quoted = [(m.start(), m.end()) for m in _OP_QUOTED.finditer(text)]
    starts: list[int] = []
    previous: int | None = None
    for marker in _OP_MARKER.finditer(text):
        if any(start <= marker.start() < end for start, end in quoted):
            continue
        number = int(marker.group(1) or marker.group(2))
        prefix = text[text.rfind("\n", 0, marker.start()) + 1 : marker.start()]
        line_start = not prefix.strip()
        before = text[: marker.start()].rstrip()
        sentence_boundary = bool(before) and before[-1] in "。；！？;!?"
        if not starts:
            if not line_start:
                continue
        elif number != (previous or 0) + 1 or not (line_start or sentence_boundary):
            continue
        starts.append(marker.start())
        previous = number
    return [
        re.sub(r"[ \t]*\n[ \t]*", " ", text[start:end]).strip()
        for start, end in zip(starts, starts[1:] + [len(text)])
    ]


def is_doc_channel_name(channel: str) -> bool:
    return any(
        channel == p or channel.startswith(p + ".") or channel.startswith(p + "(")
        for p in DOC_CHANNEL_PREFIXES
    )


# ---------------------------------------------------------------------------
# Subcommand 1: extract
# ---------------------------------------------------------------------------
def cmd_extract(args: argparse.Namespace) -> int:
    trace_dir = Path(args.trace_dir).resolve()
    if not trace_dir.is_dir():
        raise EvalkitError(f"trace 目录不存在: {trace_dir}")
    resolved = resolve_tool_paths(args.config)
    tk_path = expand_path_str(args.tracekit) if args.tracekit else resolved["tracekit"]
    tk = load_tracekit_module(tk_path)

    tids: list[str] = []
    if args.tid:
        tids = [args.tid.strip()]
    elif args.sid:
        smap = tk.resolve_sids_map(trace_dir)
        tids = smap.get(str(args.sid).strip(), [])
    else:
        raise EvalkitError("必须指定 --sid 或 --tid")

    if not tids:
        spec = {
            "session_id": args.sid,
            "business_traces": [],
            "dropped_empty_traces": [],
            "reproducibility_tier": "Tier C",
            "tier_reason": "未找到对应的 trace 文件，按 L4 不可离线复现拦截",
            "original_user_inputs": [],
            "signals": [],
            "structure_clues": [],
        }
        if args.out:
            write_json(Path(args.out), spec)
        print(json.dumps(spec, ensure_ascii=False, indent=2))
        return 1

    res = tk.analyze_session(trace_dir, tids)
    if res.get("no_trace"):
        spec = {
            "session_id": args.sid,
            "business_traces": [],
            "dropped_empty_traces": res.get("dropped_empty_traces", []),
            "reproducibility_tier": "Tier C",
            "tier_reason": "仅有无业务 chat/tool span 的伴生空 trace，按 L4 拦截",
            "original_user_inputs": [],
            "signals": res.get("signals", []),
            "structure_clues": [],
        }
        if args.out:
            write_json(Path(args.out), spec)
        print(json.dumps(spec, ensure_ascii=False, indent=2))
        return 1

    # Scan only actual document tool spans (skip load_skill / jsapi_wiki / jsapisearch / help)
    clue_hits: dict[str, int] = {}
    for tid in res.get("business_traces", []):
        p = trace_dir / f"{tid}.txt"
        if not p.is_file():
            continue
        spans = tk.load_json(p)
        info = tk.analyze_trace_spans(tid, spans)
        for sp in info["valid_tools"]:
            td = tk.tag_map(sp)
            tname = str(td.get("gen_ai.tool.name") or sp.get("operationName", "")).replace("execute_tool ", "", 1)
            if tname in NON_DOC_CLUE_TOOLS:
                continue
            inp_obj = tk.parse_tool_input(td.get("gen_ai.tool.input"))
            cmd_name = str(inp_obj.get("command") or "")
            if cmd_name in NON_DOC_CLUE_TOOLS:
                continue
            args_obj = inp_obj.get("args") if isinstance(inp_obj.get("args"), dict) else {}
            if args_obj.get("action") == "help" or args_obj.get("help") is True:
                continue
            blob = str(td.get("gen_ai.tool.input") or "") + "\n" + str(td.get("gen_ai.tool.output") or "")
            for label, pat in STRUCT_CLUE_PATTERNS:
                if pat.search(blob):
                    clue_hits[label] = clue_hits.get(label, 0) + 1

    channels = res.get("channel_counts", {})
    has_doc_channel = any(is_doc_channel_name(ch) for ch in channels)
    has_concrete_err = bool(res.get("error_spans") or res.get("doc_error_texts"))

    if has_doc_channel and (has_concrete_err or clue_hits):
        tier = "Tier A"
        tier_reason = "存在明确文档操作通道、报错/文档错误文本与结构线索，适合构造脱敏复现包（造样张前需坐实精确触发边界）"
    elif has_doc_channel:
        tier = "Tier B"
        tier_reason = "存在文档操作但报错与结构线索较弱，需人工补充最小骨架与核验边界"
    else:
        tier = "Tier C"
        tier_reason = "未命中文档操作通道（纯聊天/外部网络问题），不建议做文档离线复现题"

    spec = {
        "session_id": args.sid,
        "business_traces": res.get("business_traces", []),
        "dropped_empty_traces": res.get("dropped_empty_traces", []),
        "reproducibility_tier": tier,
        "tier_reason": tier_reason,
        "original_user_inputs": res.get("user_inputs", []),
        "metrics": {
            "chat_turns": res.get("chat_turns", 0),
            "tool_calls": res.get("tool_calls", 0),
            "error_count": len(res.get("error_spans", [])),
            "doc_error_text_count": len(res.get("doc_error_texts", [])),
            "active_turn_wall_ms": res.get("timing", {}).get("active_turn_wall_ms"),
        },
        "channel_counts": channels,
        "signals": res.get("signals", []),
        "structure_clues": [f"{k} (命中 {v} 个 span)" for k, v in sorted(clue_hits.items(), key=lambda x: -x[1])],
        "error_spans_sample": res.get("error_spans", [])[:12],
        "doc_error_texts": res.get("doc_error_texts", [])[:12],
    }

    if args.out:
        write_json(Path(args.out), spec)
        print(f"Extracted spec -> {args.out} | tier={tier} | turns={len(spec['original_user_inputs'])} | clues={len(clue_hits)}")
    else:
        print(json.dumps(spec, ensure_ascii=False, indent=2))
    return 1 if tier == "Tier C" else 0


# ---------------------------------------------------------------------------
# Subcommand 2: check-query
# ---------------------------------------------------------------------------
def evaluate_query_file(
    req_path: Path,
    expected_turns: int | None = None,
    forbid_terms: list[str] | None = None,
) -> tuple[list[str], list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    if not req_path.is_file():
        return [f"ExamRequirements.txt 不存在: {req_path}"], warnings, []

    raw_bytes = req_path.read_bytes()
    has_bom = raw_bytes.startswith(b"\xef\xbb\xbf")
    if has_bom:
        errors.append("ExamRequirements.txt 包含 UTF-8 BOM，必须为无 BOM 的 UTF-8")
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        return [f"ExamRequirements.txt 非合法 UTF-8: {exc}"], warnings, []

    clean_text = text.lstrip("\ufeff")
    if not clean_text.strip():
        return ["ExamRequirements.txt 为空"], warnings, []

    ops = split_numbered_operations(clean_text)
    if not ops:
        errors.append("未切分出任何顶层编号轮次（单轮/多轮均必须以行首 `（1）...` 开始编写指令）")
    else:
        m_first = _OP_MARKER.match(ops[0])
        if not m_first or int(m_first.group(1) or m_first.group(2)) != 1:
            errors.append(f"首轮编号必须为 1，实际开头为: {ops[0][:20]!r}")

    if expected_turns is not None and len(ops) != expected_turns:
        errors.append(f"切分轮数不符：期望 {expected_turns} 轮，实际 {len(ops)} 轮")

    if SECRET_RE.search(clean_text):
        errors.append("ExamRequirements.txt 疑似包含未脱敏 JWT/凭据")
    if WIN_PATH_RE.search(clean_text):
        errors.append("ExamRequirements.txt 包含本机绝对路径（可能泄漏真实用户信息）")
    if PHONE_RE.search(clean_text):
        warnings.append("ExamRequirements.txt 包含 11 位手机号形态数字，请确认已脱敏")

    for term in forbid_terms or []:
        t = term.strip()
        if t and t in clean_text:
            errors.append(f"ExamRequirements.txt 命中禁止保留的原始敏感词: {t!r}")

    return errors, warnings, ops


def cmd_check_query(args: argparse.Namespace) -> int:
    forbid = [x for x in (args.forbid_terms or "").split(",") if x.strip()]
    errors, warnings, ops = evaluate_query_file(Path(args.query_file), args.expected_turns, forbid)
    print(f"Query check: turns={len(ops)} | warnings={len(warnings)} | errors={len(errors)}")
    for idx, op in enumerate(ops, 1):
        print(f"  Turn {idx}: {op[:100]}{'...' if len(op) > 100 else ''}")
    for w in warnings:
        print(f"WARN: {w}")
    for e in errors:
        print(f"ERROR: {e}")
    return 1 if errors else 0


# ---------------------------------------------------------------------------
# Subcommand 3: check-path
# ---------------------------------------------------------------------------
class DataJsonGraph:
    """OpenXML class-property validator backed by data-json (wps/drawing/other + method-edges)."""

    LIST_SINGLE_METHODS = {"Item", "FirstWhere", "First", "Last", "Single"}
    LIST_PRESERVE_METHODS = {"Where", "Sort", "Range", "Skip", "Take", "Distinct", "OrderBy"}
    FIELD_SCALAR_PROPS = {"Code", "Text", "Result", "Type", "Format", "FieldCharsCount"}
    FIELD_SUB_COLLECTIONS = {
        "Equation",
        "MergeField",
        "Seq",
        "Ref",
        "Date",
        "Time",
        "Hyperlink",
        "StyleRef",
        "Children",
        "Page",
        "NumPages",
    }
    UNIT_TERMINAL_PROPS = {"Point", "Centimeter", "Millimeter", "Inch", "Val", "Value", "Twip"}
    UNIT_LEAF_NAMES = {
        "FontSize",
        "FontSizeComplexScript",
        "Width",
        "Height",
        "Left",
        "Right",
        "Top",
        "Bottom",
        "FirstLine",
        "Hanging",
        "Before",
        "After",
        "Line",
        "Space",
        "Size",
        "Position",
        "Header",
        "Footer",
        "Gutter",
        "Spacing",
        "DistanceFromTop",
        "DistanceFromBottom",
        "DistanceFromLeft",
        "DistanceFromRight",
    }
    STRING_METHODS = {"Trim", "TrimStart", "TrimEnd", "ToLower", "ToUpper", "Replace", "Length"}
    CLASS_EXTRA_PROPS: dict[str, dict[str, tuple[str | None, bool]]] = {
        "DocumentFormat.OpenXml.Wordprocessing.Document": {
            "Paragraphs": ("DocumentFormat.OpenXml.Wordprocessing.Paragraph", True),
            "Runs": ("DocumentFormat.OpenXml.Wordprocessing.Run", True),
            "Text": (None, False),
            "TextNoWhitespace": (None, False),
            "Charts": ("DocumentFormat.OpenXml.Drawing.Charts.Chart", True),
            "Shapes": ("DocumentFormat.OpenXml.Office2010.Word.DrawingShape.WordprocessingShape", True),
            "MathObjects": ("DocumentFormat.OpenXml.Math.OfficeMath", True),
            "Clauses": ("DocumentFormat.OpenXml.Wordprocessing.Paragraph", True),
            "Pictures": ("DocumentFormat.OpenXml.Wordprocessing.Picture", True),
            "Headers": ("DocumentFormat.OpenXml.Wordprocessing.Header", True),
            "Footers": ("DocumentFormat.OpenXml.Wordprocessing.Footer", True),
            "InlineShapes": ("DocumentFormat.OpenXml.Wordprocessing.Drawing", True),
        },
        "DocumentFormat.OpenXml.Wordprocessing.Table": {
            "Cells": ("DocumentFormat.OpenXml.Wordprocessing.TableCell", True),
        },
        "DocumentFormat.OpenXml.Wordprocessing.TableCell": {
            "TextNoWhitespace": (None, False),
            "Margins": ("DocumentFormat.OpenXml.Wordprocessing.TableCellMargin", False),
        },
        "DocumentFormat.OpenXml.Wordprocessing.SdtCell": {
            "TextNoWhitespace": (None, False),
        },
        "DocumentFormat.OpenXml.Wordprocessing.Paragraph": {
            "TextNoWhitespace": (None, False),
            "Runs": ("DocumentFormat.OpenXml.Wordprocessing.Run", True),
            "LineSpacing": (None, False),
            "LineRule": (None, False),
            "Nonempty": (None, False),
            "HangingChars": (None, False),
            "HangingTwips": (None, False),
            "KeepLines": (None, False),
            "Number": (None, False),
            "NumberingId": (None, False),
        },
        "DocumentFormat.OpenXml.Wordprocessing.Run": {
            "TextNoWhitespace": (None, False),
            "FormatSignature": (None, False),
        },
        "DocumentFormat.OpenXml.Vml.Shape": {
            "TextBox": ("DocumentFormat.OpenXml.Wordprocessing.TextBoxContent", False),
            "ShapeProperties": ("DocumentFormat.OpenXml.Office2010.Word.DrawingShape.ShapeProperties", False),
        },
    }
    DOC_EXTRA_ROOT_FUNCS = {
        "FindAllText": ("DocumentFormat.OpenXml.Wordprocessing.Run", True),
        "ExistFile": (None, False),
    }

    def __init__(self, data_json_root: Path):
        self.root = data_json_root
        self.classes: dict[str, dict[str, Any]] = {}
        self.method_edges: dict[str, dict[str, dict[str, Any]]] = {}

        for sub in ("wps", "drawing", "other"):
            subdir = data_json_root / sub
            if not subdir.is_dir():
                continue
            for fp in subdir.glob("*.json"):
                try:
                    obj = json.loads(fp.read_text(encoding="utf-8"))
                    cname = obj.get("className") or fp.stem
                    self.classes[cname] = obj
                except Exception:
                    continue

        me_path = data_json_root / "method-edges.json"
        if me_path.is_file():
            try:
                raw_me = json.loads(me_path.read_text(encoding="utf-8"))
                for cname, mlist in raw_me.items():
                    if isinstance(mlist, list):
                        self.method_edges[cname] = {m["name"]: m for m in mlist if isinstance(m, dict) and m.get("name")}
            except Exception:
                pass

    @property
    def loaded(self) -> bool:
        return "DocumentFormat.OpenXml.Wordprocessing.Document" in self.classes

    @staticmethod
    def _tokenize_path(para: str) -> list[str]:
        tokens: list[str] = []
        buf: list[str] = []
        depth = 0
        in_quote: str | None = None
        escape = False
        for ch in para.strip():
            if escape:
                buf.append(ch)
                escape = False
                continue
            if ch == "\\" and in_quote:
                buf.append(ch)
                escape = True
                continue
            if in_quote:
                buf.append(ch)
                if ch == in_quote:
                    in_quote = None
                continue
            if ch in ('"', "'"):
                in_quote = ch
                buf.append(ch)
                continue
            if ch == "(":
                depth += 1
                buf.append(ch)
                continue
            if ch == ")":
                depth = max(0, depth - 1)
                buf.append(ch)
                continue
            if ch == "." and depth == 0:
                if buf:
                    tokens.append("".join(buf).strip())
                    buf = []
                continue
            buf.append(ch)
        if buf:
            tokens.append("".join(buf).strip())
        return tokens

    @staticmethod
    def _expand_targets(cls_expr: str | None) -> tuple[list[str], bool]:
        if not cls_expr:
            return [], False
        is_list = cls_expr.startswith("[") and cls_expr.endswith("]")
        cleaned = cls_expr.strip("[]")
        targets = [part.strip().strip("[]") for part in cleaned.split("|") if part.strip()]
        return targets, is_list

    def _validate_field_tail(self, tokens: list[str], start_idx: int, is_list: bool, para: str) -> str | None:
        cur_list = is_list
        for idx in range(start_idx, len(tokens)):
            tok = tokens[idx]
            m_call = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\((.*)\)$", tok)
            name = m_call.group(1) if m_call else tok
            is_call = m_call is not None

            if cur_list:
                if name == "Count" and not is_call:
                    return None if idx == len(tokens) - 1 else f"Count 后不可继续导航: {para}"
                if name in self.LIST_SINGLE_METHODS and is_call:
                    cur_list = False
                    continue
                if name in self.LIST_PRESERVE_METHODS and is_call:
                    continue
                if name in self.FIELD_SUB_COLLECTIONS and not is_call:
                    # e.g. Fields.Equation.Item(1).Code
                    cur_list = True
                    continue
                if name == "FieldCharsCount" and not is_call:
                    return None if idx == len(tokens) - 1 else f"FieldCharsCount 后不可继续导航: {para}"
                return f"Fields 集合上不支持 '{tok}'（需先 Item/FirstWhere 或子域集合）(完整路径: {para})"

            # Single Field node
            if name in self.FIELD_SCALAR_PROPS and not is_call:
                if idx == len(tokens) - 1:
                    return None
                # Allow single string method (e.g., .Trim()) on Code/Text/Result
                nxt = tokens[idx + 1]
                m_nxt = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\(.*\)$", nxt)
                if m_nxt and m_nxt.group(1) in self.STRING_METHODS and idx + 1 == len(tokens) - 1:
                    return None
                return f"Field 标量属性 '{tok}' 后不可继续导航 '{nxt}' (完整路径: {para})"
            if name in self.FIELD_SUB_COLLECTIONS and not is_call:
                cur_list = True
                continue
            return f"Field 上不支持属性 '{tok}' (完整路径: {para})"
        return None

    def validate_para(self, para: str) -> str | None:
        if not para.strip():
            return "Para 路径为空"
        if not self.loaded:
            return None
        tokens = self._tokenize_path(para)
        if not tokens:
            return f"无法解析 Para 路径: {para}"

        # Strip optional OpenXml root prefix used in production scoring rules
        start_idx = 1 if tokens[0] == "OpenXml" and len(tokens) > 1 else 0
        cur_classes = ["DocumentFormat.OpenXml.Wordprocessing.Document"]
        cur_is_list = False

        idx = start_idx
        while idx < len(tokens):
            tok = tokens[idx]
            m_call = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\((.*)\)$", tok)
            name = m_call.group(1) if m_call else tok
            is_call = m_call is not None

            # 1. Strict list/collection gate (blocks both false positives & Tables.Rows.Count false negatives)
            if cur_is_list:
                if name == "Count" and not is_call:
                    return None if idx == len(tokens) - 1 else f"Count 后不可继续导航: {para}"
                if name in self.LIST_SINGLE_METHODS and is_call:
                    cur_is_list = False
                    idx += 1
                    continue
                if name in self.LIST_PRESERVE_METHODS and is_call:
                    idx += 1
                    continue
                if name == "Select" and is_call:
                    # Select("Prop") projects list of elements
                    idx += 1
                    continue
                short_cls = [c.split(".")[-1] for c in cur_classes]
                return f"集合 [{', '.join(short_cls)}] 不能直接访问 '{tok}'，需先用 Item()/FirstWhere()/Count (完整路径: {para})"

            # 2. UnitData terminal gate (blocks .Point.Centimeter chaining)
            if any(c.endswith("UnitData") for c in cur_classes):
                if name in self.UNIT_TERMINAL_PROPS and not is_call:
                    if idx == len(tokens) - 1:
                        return None
                    return f"单位属性 '{tok}' 为终点，后不可继续导航 '{tokens[idx + 1]}' (完整路径: {para})"
                return f"UnitData 上不支持 '{tok}' (完整路径: {para})"

            # 3. Root extra functions (FindAllText / ExistFile)
            if (
                is_call
                and cur_classes == ["DocumentFormat.OpenXml.Wordprocessing.Document"]
                and name in self.DOC_EXTRA_ROOT_FUNCS
            ):
                ret_cls, ret_list = self.DOC_EXTRA_ROOT_FUNCS[name]
                if ret_cls is None:
                    return None if idx == len(tokens) - 1 else f"'{tok}' 为布尔终点，不可继续导航: {para}"
                cur_classes = [ret_cls]
                cur_is_list = ret_list
                idx += 1
                continue

            next_classes: list[str] = []
            next_is_list = False
            matched = False
            leaf_hit = False
            field_hit = False
            content_nav_hit = False

            for cname in cur_classes:
                meta = self.classes.get(cname)
                if meta:
                    data_map = meta.get("data") or {}
                    func_map = meta.get("supportedFunction") or {}
                    if is_call and name in func_map:
                        matched = True
                        if name in ("PreContent", "NextContent"):
                            content_nav_hit = True
                        t_list, t_is_list = self._expand_targets(func_map[name].get("className"))
                        if t_list:
                            next_classes.extend(t_list)
                            next_is_list = next_is_list or t_is_list
                        else:
                            leaf_hit = True
                    elif not is_call and name in data_map:
                        matched = True
                        if name == "Fields":
                            field_hit = True
                        t_list, t_is_list = self._expand_targets(data_map[name].get("className"))
                        if t_list:
                            next_classes.extend(t_list)
                            next_is_list = next_is_list or t_is_list
                        else:
                            leaf_hit = True

                me_map = self.method_edges.get(cname) or {}
                if is_call and name in me_map:
                    matched = True
                    rc = me_map[name].get("returnClassName")
                    if rc:
                        next_classes.append(rc)
                        if me_map[name].get("isCollection"):
                            next_is_list = True
                    else:
                        leaf_hit = True

                extra_map = self.CLASS_EXTRA_PROPS.get(cname) or {}
                if not is_call and name in extra_map:
                    matched = True
                    rc, is_col = extra_map[name]
                    if rc:
                        next_classes.append(rc)
                        next_is_list = next_is_list or is_col
                    else:
                        leaf_hit = True

            if not matched:
                short_cls = [c.split(".")[-1] for c in cur_classes]
                return f"非法路径跳点 '{tok}'：类 {short_cls} 在 data-json 中无此成员 (完整路径: {para})"

            if field_hit:
                return self._validate_field_tail(tokens, idx + 1, is_list=True, para=para)

            if content_nav_hit:
                # PreContent() / NextContent() returns Paragraph | Table
                cur_classes = [
                    "DocumentFormat.OpenXml.Wordprocessing.Paragraph",
                    "DocumentFormat.OpenXml.Wordprocessing.Table",
                ]
                cur_is_list = False
                idx += 1
                continue

            if next_classes:
                cur_classes = list(dict.fromkeys(next_classes))
                cur_is_list = next_is_list
                idx += 1
                continue

            if leaf_hit:
                if idx == len(tokens) - 1:
                    return None
                nxt = tokens[idx + 1]
                # Only genuine dimension/spacing leaf properties may take a single terminal unit suffix
                if name in self.UNIT_LEAF_NAMES and nxt in self.UNIT_TERMINAL_PROPS:
                    if idx + 1 == len(tokens) - 1:
                        return None
                    return f"单位属性 '{nxt}' 为终点，后不可继续导航 '{tokens[idx + 2]}' (完整路径: {para})"
                # Allow string methods like .Trim() as final step
                m_nxt = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\(.*\)$", nxt)
                if m_nxt and m_nxt.group(1) in self.STRING_METHODS and idx + 1 == len(tokens) - 1:
                    return None
                return f"叶子属性 '{tok}' 后不可继续导航 '{nxt}' (完整路径: {para})"

            idx += 1

        return None


def evaluate_scoring_xml(
    xml_path: Path,
    expected_file: str | None = None,
    data_json_dir: Path | None = None,
    allow_missing_data_json: bool = False,
) -> tuple[list[str], list[str], dict[str, Any]]:
    errors: list[str] = []
    warnings: list[str] = []
    summary: dict[str, Any] = {"file_names": [], "point_count": 0, "full_score_sum": 0.0, "local_engine": None}

    if not xml_path.is_file():
        return [f"Scoring.xml 不存在: {xml_path}"], warnings, summary

    try:
        tree = ET.parse(xml_path)
        root = tree.getroot()
    except ET.ParseError as exc:
        return [f"Scoring.xml XML 语法错误: {exc}"], warnings, summary

    local_engine = root.get("LocalEngine")
    summary["local_engine"] = local_engine
    groups = root.findall(".//ScorePointGroup")
    if not groups:
        errors.append("Scoring.xml 缺少 <ScorePointGroup>")
        return errors, warnings, summary

    file_names = [g.get("FileName") or "" for g in groups]
    summary["file_names"] = file_names
    if any(not fn for fn in file_names):
        errors.append("存在空的 <ScorePointGroup FileName>")
    if expected_file and expected_file not in file_names:
        errors.append(f"<ScorePointGroup FileName>={file_names} 不包含期望样张 {expected_file!r}")

    graph = DataJsonGraph(data_json_dir) if data_json_dir else DataJsonGraph(Path("__missing_data_json__"))
    if not graph.loaded and not local_engine:
        msg = (
            f"未找到 data-json ({data_json_dir})，无法校验 OpenXML 路径合法性；"
            f"请在 {DEFAULT_SHARED_CONFIG} 配置 kos_repo_root / tools.data_json_dir，或传入 --data-json"
        )
        if allow_missing_data_json:
            warnings.append(msg + "（已显式 --allow-missing-data-json 跳过）")
        else:
            errors.append(msg)

    mrg_list = root.findall(".//MarkRuleGroup")
    summary["point_count"] = len(mrg_list)
    if not mrg_list and not local_engine:
        errors.append("Scoring.xml 不包含任何 <MarkRuleGroup>")

    total_score = 0.0
    seen_ids: set[str] = set()
    for idx, mrg in enumerate(mrg_list, 1):
        sid = (mrg.get("ScoreId") or "").strip()
        if sid:
            if sid in seen_ids:
                warnings.append(f"存在重复的 ScoreId: {sid}")
            seen_ids.add(sid)
        try:
            fs = float(mrg.get("FullScore") or "nan")
            if not math.isfinite(fs) or fs <= 0:
                raise ValueError()
            total_score += fs
        except ValueError:
            errors.append(f"第 {idx} 个 MarkRuleGroup 的 FullScore 无效: {mrg.get('FullScore')!r}")

        for fp in mrg.findall(".//FindParams"):
            op = (fp.get("Operator") or "").strip()
            if op not in VALID_OPERATORS:
                errors.append(f"不支持的 Operator={op!r} (ScoreId={sid or idx})")
            para = (fp.get("Para") or "").strip()
            if not local_engine and fp.get("PropKey") in (None, "", "CheckPathValue"):
                perr = graph.validate_para(para)
                if perr:
                    errors.append(f"[ScoreId={sid or idx}] {perr}")

    summary["full_score_sum"] = round(total_score, 6)
    summary["score_ids"] = sorted(seen_ids)
    if mrg_list and not math.isclose(total_score, 100.0, abs_tol=1e-4):
        errors.append(f"FullScore 总和必须为 100，当前为 {total_score:g}")

    return errors, warnings, summary


def cmd_check_path(args: argparse.Namespace) -> int:
    resolved = resolve_tool_paths(args.config)
    dj_dir = expand_path_str(args.data_json) if args.data_json else resolved["data_json"]
    errors, warnings, summary = evaluate_scoring_xml(
        Path(args.xml_file),
        expected_file=args.expected_file,
        data_json_dir=dj_dir,
        allow_missing_data_json=args.allow_missing_data_json,
    )
    print(
        f"Scoring.xml check: files={summary['file_names']} | points={summary['point_count']} | "
        f"full_score={summary['full_score_sum']} | warnings={len(warnings)} | errors={len(errors)}"
    )
    for w in warnings:
        print(f"WARN: {w}")
    for e in errors:
        print(f"ERROR: {e}")
    return 1 if errors else 0


# ---------------------------------------------------------------------------
# Subcommand 4: calibrate
# ---------------------------------------------------------------------------
def parse_extra_negative(item: str) -> tuple[str, Path]:
    if re.match(r"^[A-Za-z]:[\\/]", item):
        raise EvalkitError(
            f"--extra-negative 缺少标签前缀（不可直接传 Windows 路径），请按 name:path 传入，例如 static:{item}"
        )
    if ":" not in item:
        raise EvalkitError(f"--extra-negative 格式必须为 name:path，收到: {item}")
    k, v = item.split(":", 1)
    k = k.strip()
    v = v.strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", k):
        raise EvalkitError(f"--extra-negative 标签名非法（仅限字母/数字/_/-）: {k!r}")
    if not v:
        raise EvalkitError(f"--extra-negative 路径为空: {item}")
    return f"negative_{k}", Path(v).resolve()


def cmd_calibrate(args: argparse.Namespace) -> int:
    xml_path = Path(args.xml).resolve()
    resolved = resolve_tool_paths(args.config)
    se_path = expand_path_str(args.score_engine) if args.score_engine else resolved["score_engine"]
    dj_dir = expand_path_str(args.data_json) if args.data_json else resolved["data_json"]
    if not se_path or not se_path.is_dir():
        raise EvalkitError(
            f"找不到 word_score 引擎目录 ({se_path})；请在 {DEFAULT_SHARED_CONFIG} 配置 "
            "kos_repo_root / tools.score_engine_dir，或传入 --score-engine"
        )
    score_engine_root = se_path.resolve()

    path_errs, _, summary = evaluate_scoring_xml(
        xml_path,
        data_json_dir=dj_dir,
        allow_missing_data_json=args.allow_missing_data_json,
    )
    if path_errs:
        raise EvalkitError("Scoring.xml 未通过静态检查，终止校准:\n  - " + "\n  - ".join(path_errs))

    if summary["local_engine"]:
        raise EvalkitError(
            f"当前 Scoring.xml 使用 LocalEngine={summary['local_engine']!r}，不支持原生 word_score PathValue 校准"
        )
    if len(set(summary["file_names"])) > 1:
        raise EvalkitError(
            f"当前 calibrate 仅支持单文件 ScorePointGroup，检测到多个目标文件: {summary['file_names']}"
        )

    target_filename = summary["file_names"][0]
    if str(score_engine_root) not in sys.path:
        sys.path.insert(0, str(score_engine_root))
    from word_score.engine import score_docx

    states: list[tuple[str, Path]] = [
        ("baseline", Path(args.baseline).resolve()),
        ("negative", Path(args.negative).resolve()),
    ]
    seen_labels = {"baseline", "negative", "golden"}
    for item in args.extra_negative or []:
        label, path = parse_extra_negative(item)
        if label in seen_labels:
            raise EvalkitError(f"重复的 --extra-negative 标签: {label}")
        seen_labels.add(label)
        states.append((label, path))
    states.append(("golden", Path(args.golden).resolve()))

    for label, p in states:
        if not p.is_file():
            raise EvalkitError(f"{label} 文档不存在: {p}")

    report: dict[str, Any] = {
        "xml": str(xml_path),
        "xml_sha256": sha256_file(xml_path),
        "expected_file": target_filename,
        "max_baseline_score": args.max_baseline_score,
        "max_negative_score": args.max_negative_score,
        "states": {},
        "gate_errors": [],
        "passed": False,
    }

    with tempfile.TemporaryDirectory(prefix="evalkit_cal_") as td:
        for label, doc_path in states:
            stage_dir = Path(td) / label
            stage_dir.mkdir(parents=True, exist_ok=True)
            staged = stage_dir / target_filename
            shutil.copy2(doc_path, staged)
            try:
                res = score_docx(staged, xml_path, backend="python")
            except Exception as exc:
                raise EvalkitError(f"word_score 评分失败 ({label}): {type(exc).__name__}: {exc}") from exc
            entry = {
                "file": str(doc_path),
                "sha256": sha256_file(doc_path),
                "total_score": round(float(res.total_score), 6),
                "full_score": round(float(res.full_score), 6),
                "error_msg": res.error_msg,
                "points": [
                    {
                        "score_id": p.score_id,
                        "desc": p.desc,
                        "actual_score": round(float(p.actual_score), 6),
                        "full_score": round(float(p.full_score), 6),
                        "passed": bool(p.passed),
                        "rules": [
                            {"success": bool(r.success), "actual": str(r.actual), "error": r.error}
                            for r in p.rules
                        ],
                    }
                    for p in res.detail
                ],
            }
            report["states"][label] = entry
            print(f"[{label}] {entry['total_score']} / {entry['full_score']} (err={entry['error_msg']})")
            for pt in entry["points"]:
                print(f"  - {pt['score_id']}: {pt['actual_score']}/{pt['full_score']} passed={pt['passed']}")

    gate_errors: list[str] = []
    golden = report["states"]["golden"]
    baseline = report["states"]["baseline"]

    if golden["error_msg"]:
        gate_errors.append(f"golden 引擎报错: {golden['error_msg']}")
    if not math.isclose(golden["total_score"], 100.0, abs_tol=1e-4):
        gate_errors.append(f"golden 未拿满分: {golden['total_score']} / {golden['full_score']}")
    failed_golden_pts = [p["score_id"] for p in golden["points"] if not p["passed"]]
    if failed_golden_pts:
        gate_errors.append(f"golden 存在未通过评分点: {failed_golden_pts}")

    if baseline["total_score"] >= golden["total_score"] or baseline["total_score"] > args.max_baseline_score:
        gate_errors.append(
            f"baseline 得分过高 ({baseline['total_score']} > 上限 {args.max_baseline_score})，疑似放水/无效题"
        )

    for label, entry in report["states"].items():
        if label.startswith("negative"):
            if entry["total_score"] >= 100.0 or entry["total_score"] > args.max_negative_score:
                gate_errors.append(
                    f"{label} 未显著扣分 ({entry['total_score']} > 上限 {args.max_negative_score})，规则存在放水风险"
                )

    report["gate_errors"] = gate_errors
    report["passed"] = len(gate_errors) == 0

    if args.out:
        write_json(Path(args.out), report)
        print(f"Calibration report -> {args.out}")

    if gate_errors:
        for err in gate_errors:
            print(f"ERROR: {err}")
        return 1
    print("CALIBRATION PASSED: golden=100, baseline & negative(s) cleanly separated.")
    return 0


# ---------------------------------------------------------------------------
# Subcommand 5: verify-bundle
# ---------------------------------------------------------------------------
def cmd_verify_bundle(args: argparse.Namespace) -> int:
    bundle = Path(args.bundle_dir).resolve()
    if not bundle.is_dir():
        raise EvalkitError(f"复现包目录不存在: {bundle}")

    errors: list[str] = []
    warnings: list[str] = []

    runner_dir = bundle / "runner_files"
    scorer_dir = bundle / "scorer_files"
    cal_dir = bundle / "calibration"
    meta_path = bundle / "case_meta.json"
    readme_path = bundle / "README.md"

    for label, d in (("runner_files", runner_dir), ("scorer_files", scorer_dir), ("calibration", cal_dir)):
        if not d.is_dir():
            errors.append(f"缺少必要子目录: {label}/")

    meta: dict[str, Any] = {}
    if meta_path.is_file():
        meta = load_json(meta_path)
        for req_k in ("source_session_id", "kind", "app_type", "scenario", "file_to_open", "expected_files"):
            if not meta.get(req_k):
                errors.append(f"case_meta.json 缺少必填字段: {req_k}")
        if meta.get("app_type") and str(meta["app_type"]).upper() not in VALID_APP_TYPES:
            errors.append(f"case_meta.json app_type 无效: {meta['app_type']!r} (允许: WPS|ET|WPP|PDF)")
        if not isinstance(meta.get("expected_files"), list) or not all(
            isinstance(x, str) and x.strip() for x in meta.get("expected_files", [])
        ):
            errors.append("case_meta.json 的 expected_files 必须是非空字符串列表")
    else:
        errors.append("缺少 case_meta.json")

    file_to_open = str(meta.get("file_to_open") or "")
    expected_files = meta.get("expected_files") if isinstance(meta.get("expected_files"), list) else []
    output_files = set(meta.get("output_files") or [])

    if file_to_open and expected_files and file_to_open not in expected_files:
        errors.append(f"case_meta.json 中 expected_files={expected_files} 未包含 file_to_open={file_to_open!r}")

    # 1. Query check first so turn count is available for Selections.json & input_attachments
    q_errs, q_warns, q_ops = evaluate_query_file(runner_dir / "ExamRequirements.txt")
    errors.extend(q_errs)
    warnings.extend(q_warns)
    turn_count = len(q_ops) if q_ops else None

    # 2. Isolation & file completeness on runner_files/
    if runner_dir.is_dir():
        for p in runner_dir.rglob("*"):
            if p.is_file() and p.name.lower().startswith("scoring"):
                errors.append(f"runner_files/ 禁止包含评分文件: {p.name}")
        if file_to_open and not (runner_dir / file_to_open).is_file():
            errors.append(f"runner_files/ 缺少主样张: {file_to_open}")
        for ef in expected_files:
            if isinstance(ef, str) and ef not in output_files and not (runner_dir / ef).is_file():
                errors.append(f"runner_files/ 缺少 expected_files 中的初始文件: {ef}")

        # Validate declared input_attachments
        att_list = meta.get("input_attachments")
        if att_list is not None:
            if not isinstance(att_list, list):
                errors.append("case_meta.json 的 input_attachments 必须是列表")
            else:
                for idx_a, att in enumerate(att_list, 1):
                    if not isinstance(att, dict) or not att.get("file"):
                        errors.append(f"case_meta.json input_attachments[{idx_a}] 缺少 file 字段")
                        continue
                    fname = str(att["file"])
                    if Path(fname).name != fname or ":" in fname or fname.lower().startswith("scoring"):
                        errors.append(f"case_meta.json input_attachments[{idx_a}] 文件名非法: {fname!r}")
                    if fname == file_to_open or fname in output_files:
                        errors.append(f"case_meta.json input_attachments[{idx_a}] 与主样张或输出文件重名: {fname!r}")
                    if att.get("status") != "ready":
                        errors.append(f"case_meta.json input_attachments[{idx_a}] 必须设置 status='ready'，实际: {att.get('status')!r}")
                    if not (runner_dir / fname).is_file():
                        errors.append(f"runner_files/ 缺少声明的附件文件: {fname}")
                    bt = att.get("before_turn", 1)
                    if isinstance(bt, bool) or not isinstance(bt, int) or bt < 1 or (turn_count and bt > turn_count):
                        errors.append(f"case_meta.json input_attachments[{idx_a}] before_turn 无效: {bt!r}")

        sel_path = runner_dir / "Selections.json"
        if sel_path.is_file():
            try:
                sel_obj = load_json(sel_path)
                errors.extend(validate_selections_schema(sel_obj, turn_count))
            except EvalkitError as exc:
                errors.append(f"runner_files/Selections.json 非法: {exc}")

    # 3. Scoring.xml check
    resolved = resolve_tool_paths(args.config)
    dj_dir = expand_path_str(args.data_json) if args.data_json else resolved["data_json"]
    xml_path = scorer_dir / "Scoring.xml"
    x_errs, x_warns, x_sum = evaluate_scoring_xml(
        xml_path,
        expected_file=file_to_open or None,
        data_json_dir=dj_dir,
        allow_missing_data_json=args.allow_missing_data_json,
    )
    errors.extend(x_errs)
    warnings.extend(x_warns)

    # 4. Calibration artifacts & anti-tamper SHA256 check
    for req_cal in ("_spec.json", "build_fixtures.py", "negative.docx", "golden.docx", "calibration_report.json"):
        if not (cal_dir / req_cal).is_file():
            errors.append(f"calibration/ 缺少必要文件: {req_cal}")

    cal_report_path = cal_dir / "calibration_report.json"
    if cal_report_path.is_file():
        cr = load_json(cal_report_path)
        if cr.get("passed") is not True:
            errors.append(f"calibration_report.json 未标记 passed=true (gate_errors={cr.get('gate_errors')})")

        # Anti-stale / anti-tamper hash checks
        if xml_path.is_file():
            if not cr.get("xml_sha256"):
                errors.append("calibration_report.json 缺少 xml_sha256，请重新运行 evalkit.py calibrate")
            elif cr.get("xml_sha256") != sha256_file(xml_path):
                errors.append("Scoring.xml 在校准后被修改（xml_sha256 不一致），必须重跑 calibrate")

        states = cr.get("states") or {}
        for req_s in ("baseline", "negative", "golden"):
            if req_s not in states:
                errors.append(f"calibration_report.json 缺少 '{req_s}' 状态")

        baseline_file = runner_dir / file_to_open if file_to_open else None
        if baseline_file and baseline_file.is_file() and "baseline" in states:
            b_hash = states["baseline"].get("sha256")
            if not b_hash:
                errors.append("calibration_report.json 缺少 baseline.sha256，请重跑 calibrate")
            elif b_hash != sha256_file(baseline_file):
                errors.append("runner_files 主样张在校准后被修改（baseline.sha256 不一致），必须重跑 calibrate")

        for cal_state, cal_fname in (("golden", "golden.docx"), ("negative", "negative.docx")):
            cal_f = cal_dir / cal_fname
            if cal_f.is_file() and cal_state in states:
                c_hash = states[cal_state].get("sha256")
                if not c_hash:
                    errors.append(f"calibration_report.json 缺少 {cal_state}.sha256，请重跑 calibrate")
                elif c_hash != sha256_file(cal_f):
                    errors.append(f"calibration/{cal_fname} 在校准后被修改（{cal_state}.sha256 不一致），必须重跑 calibrate")

        if "golden" in states:
            g = states["golden"]
            if g.get("error_msg"):
                errors.append(f"calibration_report.json 中 golden 存在引擎报错: {g.get('error_msg')}")
            if not math.isclose(float(g.get("total_score", 0)), 100.0, abs_tol=1e-4):
                errors.append(f"calibration_report.json 中 golden 得分非 100: {g.get('total_score')}")
            if any(not pt.get("passed") for pt in (g.get("points") or [])):
                errors.append("calibration_report.json 中 golden 存在 passed=false 的评分点")

        max_b = float(cr.get("max_baseline_score", 50.0))
        max_n = float(cr.get("max_negative_score", 85.0))
        if "baseline" in states:
            bs = float(states["baseline"].get("total_score", 100))
            if bs >= 100.0 or bs > max_b:
                errors.append(f"calibration_report.json 中 baseline 得分过高: {bs} (上限 {max_b})")

        for label, entry in states.items():
            if label.startswith("negative"):
                ns = float(entry.get("total_score", 100))
                if ns >= 100.0 or ns > max_n:
                    errors.append(f"calibration_report.json 中 {label} 未显著扣分: {ns} (上限 {max_n})")

    # 5. README check (existence, desensitization, and explicit scoring-point explanation)
    if not readme_path.is_file() or not readme_path.read_text(encoding="utf-8").strip():
        errors.append("缺少人工审阅卡 README.md")
    else:
        rtxt = readme_path.read_text(encoding="utf-8")
        if SECRET_RE.search(rtxt):
            errors.append("README.md 疑似包含未脱敏凭据/JWT")
        score_ids = x_sum.get("score_ids") or []
        missing_sids = [sid for sid in score_ids if sid not in rtxt]
        if missing_sids:
            errors.append(
                f"README.md 未完整说明评分点（缺少 ScoreId: {missing_sids}），"
                "必须逐项写明每个评分点评价了什么点及具体怎么评"
            )
        if not any(k in rtxt for k in ("评分标准", "评分点", "评分细则", "判分", "怎么评")):
            errors.append("README.md 缺少评分标准说明章节，必须写明评价了什么点及具体判分规则")

    print(f"Bundle verify ({bundle.name}): warnings={len(warnings)} | errors={len(errors)}")
    for w in warnings:
        print(f"WARN: {w}")
    for e in errors:
        print(f"ERROR: {e}")
    return 1 if errors else 0


# ---------------------------------------------------------------------------
# CLI entrypoint
# ---------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="cowork-trace-to-eval deterministic CLI")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_ex = sub.add_parser("extract", help="Extract session/trace spec and structure clues")
    p_ex.add_argument("trace_dir")
    p_ex.add_argument("--sid")
    p_ex.add_argument("--tid")
    p_ex.add_argument("--out")
    p_ex.add_argument("--tracekit", default=None)
    p_ex.add_argument("--config", default=None, help="Path to shared cowork-skills env.local.json")

    p_cq = sub.add_parser("check-query", help="Validate ExamRequirements.txt turns and desensitization")
    p_cq.add_argument("query_file")
    p_cq.add_argument("--expected-turns", type=int, default=None)
    p_cq.add_argument("--forbid-terms", help="Comma-separated sensitive terms forbidden in query")

    p_cp = sub.add_parser("check-path", help="Validate Scoring.xml syntax, FullScore=100, and data-json paths")
    p_cp.add_argument("xml_file")
    p_cp.add_argument("--expected-file")
    p_cp.add_argument("--data-json", default=None)
    p_cp.add_argument("--config", default=None)
    p_cp.add_argument("--allow-missing-data-json", action="store_true")

    p_cal = sub.add_parser("calibrate", help="Run three-state calibration via local word_score engine")
    p_cal.add_argument("--xml", required=True)
    p_cal.add_argument("--baseline", required=True)
    p_cal.add_argument("--negative", required=True)
    p_cal.add_argument("--extra-negative", action="append", help="Additional negative as name:path")
    p_cal.add_argument("--golden", required=True)
    p_cal.add_argument("--out")
    p_cal.add_argument("--max-baseline-score", type=float, default=50.0)
    p_cal.add_argument("--max-negative-score", type=float, default=85.0)
    p_cal.add_argument("--score-engine", default=None)
    p_cal.add_argument("--data-json", default=None)
    p_cal.add_argument("--config", default=None)
    p_cal.add_argument("--allow-missing-data-json", action="store_true")

    p_vb = sub.add_parser("verify-bundle", help="Audit standalone reproduction bundle completeness")
    p_vb.add_argument("bundle_dir")
    p_vb.add_argument("--data-json", default=None)
    p_vb.add_argument("--config", default=None)
    p_vb.add_argument("--allow-missing-data-json", action="store_true")

    return p


def main() -> int:
    args = build_parser().parse_args()
    dispatch = {
        "extract": cmd_extract,
        "check-query": cmd_check_query,
        "check-path": cmd_check_path,
        "calibrate": cmd_calibrate,
        "verify-bundle": cmd_verify_bundle,
    }
    try:
        return dispatch[args.cmd](args)
    except EvalkitError as exc:
        print(f"ERROR: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
