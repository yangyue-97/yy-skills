# -*- coding: utf-8 -*-
"""koslib — 考试结果根因分析的共用函数。

不依赖任何具体轮次/试卷：所有路径、paper_id、题目清单都从数据里推断。
"""
from __future__ import annotations

import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

# ---------------------------------------------------------------- 仓库根定位


def find_root(start: Path | None = None) -> Path:
    """向上找到含 analysis/ 或任一 kos_auto_exam_* 目录的仓库根。"""
    env = os.environ.get("KOS_ROOT")
    if env and Path(env).is_dir():
        return Path(env)
    p = (start or Path.cwd()).resolve()
    for cand in [p, *p.parents]:
        if (cand / "analysis").is_dir() or list(cand.glob("kos_auto_exam_*")):
            return cand
    raise SystemExit("找不到 KOS 仓库根：请设置 KOS_ROOT 或在仓库内运行")


ROOT = None  # 惰性初始化


# ---------------------------------------------------------------- 轮次发现

ROUND_KINDS = {
    "L2L1all": "同族",   # 分层全量
    "L2L1": "同族",      # 分层 L1/L2
    "docx": "通道",
    "cowork": "通道",
    "jsapi": "通道",
    "edit": "通道",
}


def classify_round(name: str) -> tuple[str, str]:
    """返回 (kind, label)。kind: 同族 / 通道。"""
    low = name.lower()
    if "l2l1all" in low:
        return "同族", "L2L1all"
    if "l2l1" in low:
        return "同族", "L2L1"
    for key in ("docx", "cowork", "jsapi", "edit"):
        if key in low:
            return "通道", key
    return "通道", name


def qids_of(report_dir: Path, paper: str) -> list[str]:
    """该轮次该卷实际有哪些题（不写死 100 题）。"""
    qs = []
    for p in report_dir.glob(f"{paper}_Q*.txt"):
        m = re.search(rf"{re.escape(paper)}_(Q\d+)\.txt$", p.name)
        if m:
            qs.append(m.group(1))
    return sorted(set(qs))


def is_backup(name: str) -> bool:
    low = name.lower()
    return any(k in low for k in ("备份", "backup", "_bak", "-old", "copy")) and "old_edit" not in low


def find_rounds(root: Path) -> list[dict]:
    """扫描仓库，返回所有带 report 的轮次。

    每项：{name, kind, family, dir, papers, reports:{paper: dir}}
    """
    out = []
    if not root.is_dir():
        return out
    for d in sorted(root.iterdir()):
        if not d.is_dir() or d.name.startswith(("_", ".")):
            continue
        if d.name in ("analysis", "kos-result", "kos-trace"):
            continue
        if is_backup(d.name):
            continue
        reports = {}
        for pat in ("kos_exam_cowork/report", "report"):
            base = d / pat
            if not base.is_dir():
                continue
            for pd in base.iterdir():
                if pd.is_dir() and re.fullmatch(r"\d{10,}", pd.name):
                    if any(pd.glob(f"{pd.name}_Q*.txt")):
                        reports[pd.name] = pd
        if reports:
            kind, fam = classify_round(d.name)
            out.append({"name": d.name, "kind": kind, "family": fam,
                        "dir": d, "papers": sorted(reports),
                        "reports": reports})
    # kos-result 下的结果快照
    kr = root / "kos-result"
    if kr.is_dir():
        for d in sorted(kr.iterdir()):
            if not d.is_dir():
                continue
            reports = {}
            for base in (d / "report", d / "baseline_orig/report"):
                if base.is_dir():
                    for pd in base.iterdir():
                        if pd.is_dir() and re.fullmatch(r"\d{10,}", pd.name) \
                                and any(pd.glob(f"{pd.name}_Q*.txt")):
                            reports[pd.name] = pd
            if reports:
                kind, fam = classify_round(d.name)
                out.append({"name": f"kos-result/{d.name}", "kind": kind, "family": fam,
                            "dir": d, "papers": sorted(reports), "reports": reports})
    return out


# ---------------------------------------------------------------- 报告解析

RE_HDR = re.compile(r"得分:\s*([\d.]+|\?)\s*/\s*([\d.]+|\?)\s+通过:\s*(\d+)\s*/\s*(\d+)")
RE_ITEM = re.compile(r"^\s*([√×])\s*\[([\d.]+)/([\d.]+)\]\s*(.*)$")
RE_LABEL = re.compile(r"^(\d+(?:\.\d+)*)\s+(.*)$")
RE_TID = re.compile(r"trace_id:\s*(\S+)")
RE_URL = re.compile(r"文件URL:\s*(\S+)")


def norm(s: str | None) -> str:
    """子项文本规范化：去编号（含「1.」「1、」形态）、去空白、统一引号。跨轮对齐的唯一键。"""
    s = (s or "").strip()
    s = re.sub(r"^\d+(?:\.\d+)*[.、．]?\s*", "", s)
    s = (s.replace("“", '"').replace("”", '"')
          .replace("‘", "'").replace("’", "'")
          .replace("「", '"').replace("」", '"')
          .replace("『", '"').replace("』", '"'))
    return re.sub(r"\s+", "", s)


def parse_report(path: Path) -> dict:
    txt = path.read_text(encoding="utf-8", errors="replace")
    out = {"path": str(path), "score": None, "full": None, "pass": None,
           "denom": None, "trace_id": "", "urls": [], "items": [],
           "session_state": "", "watchdog": False, "score_api_failed": False,
           "no_eval_section": False, "bytes": len(txt)}

    m = RE_HDR.search(txt)
    if m:
        out["score"] = None if m.group(1) == "?" else float(m.group(1))
        out["full"] = None if m.group(2) == "?" else float(m.group(2))
        out["pass"] = int(m.group(3))
        out["denom"] = int(m.group(4))

    m = RE_TID.search(txt)
    if m and re.fullmatch(r"[0-9a-f]{16,}", m.group(1)):
        out["trace_id"] = m.group(1)

    out["urls"] = RE_URL.findall(txt)
    out["watchdog"] = "watchdog_timeout" in txt or "看门狗超时" in txt
    out["score_api_failed"] = "评测提交失败" in txt or "评分 API 请求失败" in txt
    out["no_eval_section"] = "===== 评测结果" not in txt

    m = re.search(r"=====\s*会话状态\s*=====\s*\n\s*(\S+)", txt)
    if m:
        out["session_state"] = m.group(1)

    on = False
    for ln in txt.split("\n"):
        if "子项评分" in ln:
            on = True
            continue
        if on:
            if ln.startswith("====="):
                break
            mm = RE_ITEM.match(ln)
            if not mm:
                continue
            text = mm.group(4).strip()
            lab = ""
            lm = RE_LABEL.match(text)
            if lm:
                lab, text = lm.group(1), lm.group(2).strip()
            out["items"].append({"mark": mm.group(1), "got": float(mm.group(2)),
                                 "max": float(mm.group(3)), "label": lab,
                                 "text": text, "norm": norm(text)})
    return out


def load_round(rep: dict, paper: str, qs: list[str]) -> dict:
    """解析一轮某卷的全部题（缺失题记为 None）。"""
    res, missing = {}, []
    d = rep["reports"][paper]
    for q in qs:
        p = d / f"{paper}_{q}.txt"
        if p.is_file():
            res[q] = parse_report(p)
        else:
            res[q] = None
            missing.append(q)
    return {"per_q": res, "missing": missing}


# ---------------------------------------------------------------- 规则（rubric）


def rubric_dir(root: Path, paper: str) -> Path | None:
    """找 scoring_xml 缓存目录（任意层级）。"""
    for pat in (f"**/scoring_xml_cache/{paper}",
                f"**/scoring_xml/{paper}",
                f"**/rubric/{paper}"):
        for c in root.glob(pat):
            if (c / "Q01.json").is_file():
                return c
    return None


def override_rubric_path(root: Path, paper: str, q: str) -> Path | None:
    """生效版判分标准：wps_kos 的 rubric_overrides/<paper>/<qid>/rubric.xml（存在即覆盖，
    随卷上传到云端的那份，见 kos 仓 AGENTS §0/§3）。"""
    for base in (root / "wps_kos/kos_auto_exam/kos_exam_cowork/rubric_overrides",
                 root / "kos_auto_exam/kos_exam_cowork/rubric_overrides"):
        p = base / paper / q / "rubric.xml"
        if p.is_file():
            return p
    return None


def load_override_groups(override: Path, engine_dir: Path) -> list[dict] | None:
    """现场解析生效版 rubric.xml（与 rubric.json 同一套 parse_rubric.parse_scoring_xml，
    保留 or_block）。失败返回 None，调用方退回下一级规则源。"""
    if str(engine_dir) not in sys.path and engine_dir.is_dir():
        sys.path.insert(0, str(engine_dir))
    try:
        import parse_rubric  # noqa: E402  analysis/scripts（模块级 import paths，仅常量）
        d = parse_rubric.parse_scoring_xml(override.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        print(f"  ⚠ 生效版规则解析失败 {override}: {e} → 退回下一级规则源")
        return None
    gs = [dict(g, _src="rubric_override") for g in (d.get("groups") or [])]
    return gs or None


def load_groups(rdir: Path | None, q: str, fallback: dict | None = None,
                override: Path | None = None, engine_dir: Path | None = None) -> list[dict]:
    """读某题的评测组（groups），优先级：

    1. rubric_overrides 生效版（传 override + engine_dir 才启用；parse_scoring_xml 现解析，保留 or_block）；
    2. `analysis/data/rubric.json`（完整解析，保留 or_block）；
    3. scoring_xml 缓存（只有扁平 rules，嵌套规则会丢，需在报告里标「对齐待确认」）。
    每条 group 带 `_src` ∈ {rubric_override, rubric.json, scoring_xml_cache}。
    """
    if override is not None and engine_dir is not None and override.is_file():
        gs = load_override_groups(override, engine_dir)
        if gs:
            return gs
    if fallback and q in fallback:
        gs = (fallback[q].get("rubric") or {}).get("groups") or []
        if gs:
            for g in gs:
                g.setdefault("_src", "rubric.json")
            return gs
    if rdir is not None:
        p = rdir / f"{q}.json"
        if p.is_file():
            d = json.loads(p.read_text(encoding="utf-8"))
            gs = []
            for sp in d.get("score_points") or []:
                for g in sp.get("groups") or []:
                    g = dict(g)
                    g.setdefault("file_name", sp.get("file_name", ""))
                    g["_src"] = "scoring_xml_cache"
                    gs.append(g)
            return gs
    return []


def align_groups(items: list[dict], groups: list[dict]) -> list[dict]:
    """把报告子项与规则组对齐：先文本，再序号 + full_score 校验。

    返回 [{item, group, by}]，by ∈ {"desc","index",""}。
    """
    out = []
    for i, it in enumerate(items):
        hit, by = None, ""
        for g in groups:
            if norm(g.get("desc")) == it["norm"]:
                hit, by = g, "desc"
                break
        if hit is None and len(groups) == len(items):
            g = groups[i]
            try:
                if abs(float(g.get("full_score") or 0) - it["max"]) < 1e-6:
                    hit, by = g, "index"
            except (TypeError, ValueError):
                pass
        out.append({"item": it, "group": hit, "by": by})
    return out


# ---------------------------------------------------------------- 跨轮对照


def cross_matrix(fails: list[dict], rounds: list[dict], paper: str,
                 qs: list[str]) -> dict:
    """给每个失败子项补 cross{轮次名: "got/max" | "—" | "N/A"}。"""
    cache = {}
    for r in rounds:
        if paper not in r["reports"]:
            continue
        cache[r["name"]] = load_round(r, paper, qs)["per_q"]

    for f in fails:
        row = {}
        for r in rounds:
            if r["name"] not in cache:
                continue
            rep = cache[r["name"]].get(f["q"])
            if rep is None:
                row[r["name"]] = "N/A"
                continue
            hit = next((it for it in rep["items"] if it["norm"] == f["norm"]), None)
            row[r["name"]] = "—" if hit is None else f"{hit['got']:g}/{hit['max']:g}"
        f["cross"] = row
    return cache


def passed(v) -> bool:
    """"4/4" / "0.5/1" → 是否拿到分。"""
    if not isinstance(v, str) or "/" not in v or v == "N/A":
        return False
    num = v.split("/")[0]
    try:
        return float(num) > 0
    except ValueError:
        return False


def is_layered(name: str) -> bool:
    return "l2l1" in name.lower()


def family_stats(f: dict, rounds: list[dict], target: str) -> dict:
    """三档对照：

    same    = 同 family（L2L1 与 L2L1、L2L1all 与 L2L1all）
    layered = 所有分层轮次（L2L1 + L2L1all）
    channel = 所有通道轮次（docx / cowork / jsapi / edit）
    """
    fam = next((r["family"] for r in rounds if r["name"] == target), "")
    names = [r["name"] for r in rounds if r["name"] in f["cross"]]
    same = [n for n in names if next((r["family"] for r in rounds if r["name"] == n), "") == fam
            and n != target]
    layered = [n for n in names if is_layered(n) and n != target]
    channel = [n for n in names if not is_layered(n)]

    def cnt(xs):
        ok = [n for n in xs if passed(f["cross"][n])]
        return {"ratio": f"{len(ok)}/{len(xs)}", "ok": ok}

    return {"same": cnt(same), "layered": cnt(layered), "channel": cnt(channel)}


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


def read_json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


# ---------------------------------------------------------------- 归因词表（单一来源）
# 6_render.py / 8_verify.py / verify_claims.py 共用；改这里，三处同时生效。

CATEGORIES = (
    "未实现", "参数错误", "机制不符", "位置错", "落盘丢失",
    "工具能力缺失", "评分口径", "环境/工具故障", "证据不足",
)

LAYERS = ("L1工具", "L2_wps_doc_js", "高级API", "自写JSAPI", "非接口", "工具链")

# 领导版三大类（A/B/C）与类别的映射
EXEC_GROUPS = (
    ("A. 整项没落实（没做 / 做了丢）", ("未实现", "落盘丢失")),
    ("B. 做了但和人工不一致", ("参数错误", "机制不符", "位置错")),
    ("C. 与模型无关（规则 / 环境 / 工具）", ("评分口径", "环境/工具故障", "工具能力缺失")),
)

# 模型侧类别（这些类别必须给 fix 一句话修法；规则/环境侧可不填）
MODEL_CATS = ("未实现", "参数错误", "机制不符", "位置错", "落盘丢失")

# 语言纪律上限（与 SKILL.md「语言纪律」一节一致，8_verify / verify_claims 机检用）
LIMIT_CAUSE = 200      # 契约 80 字，>200 一定是把考据堆进来了
LIMIT_PLAIN = 60
LIMIT_EVIDENCE = 200   # 契约 120 字
LIMIT_MD_CELL = 200    # md 明细表单元格硬上限

# 语言纪律机检正则（单一来源：8_verify / verify_claims 共用；范围含 json/xml 引用）
RE_SRC_REF = re.compile(r"\.(?:py|cpp|h|hpp|idl|js|ts|json|xml)\s*:\s*\d")
RE_CITE = re.compile(r"([A-Za-z0-9_.\-]+\.(?:py|cpp|h|hpp|idl|js|ts|json|xml))\s*:\s*(\d+)(?:\s*-\s*(\d+))?")
RE_HEX6 = re.compile(r"\b[0-9A-Fa-f]{6}\b")


def occ_key(fails) -> None:
    """给每个失败子项算 Q#label#occ（同题同 label 多次出现按出现序编号）并写入 f["key"]。

    单一来源：2_failures 落盘，6_render / 8_verify 共用；
    旧做法（8_verify 用 enumerate 下标现拼）是恒真检查，拦不住串行。
    """
    seen = Counter()
    for f in fails:
        seen[(f["q"], f["label"])] += 1
        f["key"] = f"{f['q']}#{f['label']}#{seen[(f['q'], f['label'])] - 1}"
