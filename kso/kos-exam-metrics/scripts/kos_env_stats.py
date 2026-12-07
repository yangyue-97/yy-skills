# -*- coding: utf-8 -*-
"""KOS 自动考试：单/多环境评分与运行指标统计器（第一步：取数）。

对一个「工作目录」（考试产物 bundle）解析出：
  - 逐题评分：得分 / 满分 / 子项通过 / 子项分母（识别 `?/?` 未判出）
  - 汇总：总分、得分率、子项通过率、满分题数、零分题数
  - 运行指标：耗时 / 工具调用 / LLM 轮次 / 输入输出 token
      优先读官方 `output/<paper>_trace_map.tsv`；
      没有则从 `output/trace_logs/<trace_id>.txt`（或 `<bundle>/trace_logs/`）按 span 现算
  - 与 bundle 自带 `output/exam_summary.md` 对账
  - token 异常题自动识别（输入 token 远超中位数的「上下文重算」题）

输出 JSON（`--out`，缺省打到 stdout），供 `kos_env_report.py` 生成汇总报告。

用法示例：
  python kos_env_stats.py \
      --env "纯 jsapi=kos-result/res-jsapi-20260922" \
      --env "分层 cowork=kos_auto_exam_cowork_L2L1all_20261010/kos_exam_cowork" \
      --env "线上 cowork=kos-result/res-cowork-20260921" \
      --env "docx 另存后=kos-result/res-docx-resave-20260923" \
      --runtime "docx 另存后=kos-result/res-docx-20260921" \
      --zero "docx 另存后=Q08,Q40" \
      --note "纯 jsapi=bundle only_jsapi：编辑靠 client_execute_wps_jsapi_v8" \
      --out analysis/data/env_stats.json
"""
from __future__ import annotations

import argparse, json, re, statistics as st, sys
from pathlib import Path
from typing import Any, Optional

QS = [f"Q{i:02d}" for i in range(1, 101)]
RE_SCORE = re.compile(r"得分:\s*([\d.]+|\?)/([\d.]+|\?)\s+通过:\s*(\d+)/(\d+)")
RE_TRACE = re.compile(r"^trace_id:\s*(\S+)", re.M)


# --------------------------------------------------------------------------- span 现算
def _tags(span: dict) -> dict:
    return {str(t["key"]): t.get("value") for t in (span.get("tags") or [])
            if isinstance(t, dict) and t.get("key")}


def _tag_int(tags: dict, key: str) -> int:
    try:
        return int(float(tags.get(key)))
    except (TypeError, ValueError):
        return 0


def _parent(span: dict) -> Optional[str]:
    for ref in span.get("references") or []:
        if isinstance(ref, dict) and ref.get("refType") == "CHILD_OF" and ref.get("spanID"):
            return str(ref["spanID"])
    return None


def summarize_spans(spans: list[dict]) -> dict[str, Any]:
    """工具调用 = direct parent 为 agent_turn N 的 execute_tool（排除 run_end），
    按 `gen_ai.tool.call.id` 去重（同一调用会以多个 span 重复出现，不去重虚高 2~3 倍，
    与 trace_metrics.py 同口径，被跳过的重复记 dedup_skipped）；
    LLM 轮次 = agent_turn span 数；token 取各轮 chat span，输入按增量累加。"""
    if not spans:
        return {"tool_calls": 0, "llm_turns": 0, "input_tokens": 0, "output_tokens": 0,
                "dedup_skipped": 0, "span_count": 0}
    by_id = {str(s["spanID"]): s for s in spans if isinstance(s, dict) and s.get("spanID")}
    is_turn = lambda s: bool(re.match(r"agent_turn\s+\d+", (s.get("operationName") or "")))
    has_turn = any(is_turn(s) for s in spans if isinstance(s, dict))
    tools = turns = 0
    seen_ids: set[str] = set()
    dedup_skipped = 0
    usage: list[tuple[int, int, int]] = []
    for s in spans:
        if not isinstance(s, dict):
            continue
        op = s.get("operationName") or ""
        tags = _tags(s)
        if is_turn(s):
            turns += 1
        if op.startswith("execute_tool") and "run_end" not in op:
            if not has_turn or is_turn(by_id.get(_parent(s) or "", {})):
                cid = str(tags.get("gen_ai.tool.call.id") or "")
                if cid:
                    if cid in seen_ids:
                        dedup_skipped += 1
                        continue
                    seen_ids.add(cid)
                tools += 1
        if "chat" in op and ("gen_ai.usage.input_tokens" in tags or "gen_ai.usage.output_tokens" in tags):
            try:
                start = int(s.get("startTime") or 0)
            except (TypeError, ValueError):
                start = 0
            usage.append((_tag_int(tags, "gen_ai.usage.input_tokens"),
                          _tag_int(tags, "gen_ai.usage.output_tokens"), start))
    usage.sort(key=lambda x: x[2])
    tin = tout = prev = 0
    for i, o, _ in usage:
        tout += o
        tin += (i - prev) if i >= prev else i
        prev = max(prev, i)
    return {"tool_calls": tools, "llm_turns": turns or len(usage),
            "input_tokens": tin, "output_tokens": tout,
            "dedup_skipped": dedup_skipped, "span_count": len(spans)}


def duration_of(spans: list[dict]) -> Optional[float]:
    """Jaeger startTime/duration 单位微秒 → 整 trace 墙钟秒。"""
    ends = []
    for s in spans:
        if isinstance(s, dict) and s.get("startTime") is not None:
            try:
                st_, du = int(s["startTime"]), int(s.get("duration") or 0)
            except (TypeError, ValueError):
                continue
            ends.append((st_, st_ + du))
    if not ends:
        return None
    return (max(e for _, e in ends) - min(s for s, _ in ends)) / 1_000_000.0


# --------------------------------------------------------------------------- 取数
def find_paper(bundle: Path, want: Optional[str]) -> Optional[str]:
    rdir = bundle / "report"
    if not rdir.is_dir():
        return None
    if want and (rdir / want).is_dir():
        return want
    cands = [d.name for d in rdir.iterdir() if d.is_dir()]
    return cands[0] if len(cands) == 1 else (want if want in cands else (cands[0] if cands else None))


def load_question_bank(roots: list[Path]) -> dict[str, float]:
    """题库满分表：<root>/Qxx/ExamRequirements.txt 里的「满分：x 分」。

    满分是题目的属性，不能因为某轮评分为 0/0 就记成 0——否则分母被压小、得分率虚高。
    """
    bank: dict[str, float] = {}
    for root in roots:
        if not root or not root.is_dir():
            continue
        for d in root.iterdir():
            if not d.is_dir() or d.name not in QS:
                continue
            f = d / "ExamRequirements.txt"
            if not f.exists():
                continue
            m = re.search(r"满分[:：]\s*([\d.]+)", f.read_text(encoding="utf-8", errors="replace"))
            if m:
                bank[d.name] = float(m.group(1))
    return bank


def trace_logs_dir(bundle: Path) -> Optional[Path]:
    for p in (bundle / "output" / "trace_logs", bundle / "trace_logs"):
        if p.is_dir():
            return p
    return None


def load_runtime(bundle: Path, paper: str, qs: list[str], paths: dict,
                 drop_tokens: Optional[list[str]] = None) -> dict[str, Any]:
    """优先官方 trace_map.tsv；否则用 trace_logs 现算。"""
    tsv = bundle / "output" / f"{paper}_trace_map.tsv"
    if tsv.exists():
        import csv
        rows = list(csv.DictReader(tsv.open(encoding="utf-8-sig", newline=""), delimiter="\t"))
        num = lambda r, k: float(str(r.get(k, "") or 0).replace(",", ""))
        per = {r["题序号"]: {"dur": num(r, "耗时秒"), "tools": num(r, "工具调用"),
                             "turns": num(r, "LLM轮次"), "tin": num(r, "输入token"),
                             "tout": num(r, "输出token")} for r in rows if r.get("题序号") in qs}
        return {"source": "官方 trace_map.tsv", "per": per,
                "耗时来源": sorted({r.get("耗时来源", "") for r in rows}),
                "指标来源": sorted({r.get("指标来源", "") for r in rows}),
                "会话状态": sorted({r.get("会话状态", "") for r in rows})}
    tdir = trace_logs_dir(bundle)
    if not tdir:
        return {"source": None, "per": {}, "note": "无 trace_map 也无 trace_logs"}
    per, missing = {}, []
    for q in qs:
        m = RE_TRACE.search(Path(paths[q]).read_text(encoding="utf-8", errors="replace"))
        f = tdir / f"{m.group(1)}.txt" if m else None
        if not f or not f.exists():
            missing.append(q); continue
        try:
            spans = json.loads(f.read_text(encoding="utf-8", errors="replace"))
        except json.JSONDecodeError:
            missing.append(q); continue
        s = summarize_spans(spans)
        per[q] = {"dur": duration_of(spans) or 0.0, "tools": s["tool_calls"], "turns": s["llm_turns"],
                  "tin": s["input_tokens"], "tout": s["output_tokens"], "dedup": s["dedup_skipped"]}
    return {"source": "trace_logs 现算", "per": per, "missing_trace": missing,
            "耗时来源": ["trace_wall"], "指标来源": ["trace_logs"]}


def official_summary(bundle: Path) -> Optional[dict]:
    f = bundle / "output" / "exam_summary.md"
    if not f.exists():
        return None
    for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
        c = [x.strip() for x in line.strip().strip("|").split("|")]
        if len(c) >= 5 and re.fullmatch(r"[\d.]+", c[3] or ""):
            return {"score": float(c[3]), "full": float(c[4]) if re.fullmatch(r"[\d.]+", c[4]) else None,
                    "source": "output/exam_summary.md", "raw": line.strip()}
    return None


def collect(label: str, bundle: Path, paper: str, runtime_dir: Optional[Path],
            zeros: list[str], note: str, drop_tokens: Optional[list[str]] = None,
            auto_drop_tokens: bool = False, bank: Optional[dict[str, float]] = None,
            full_override: Optional[dict[str, float]] = None,
            include_missing: bool = False) -> dict[str, Any]:
    rdir = bundle / "report" / paper
    bank = bank or {}
    full_override = full_override or {}
    file_qs = sorted(p.stem.rsplit("_", 1)[-1] for p in rdir.glob(f"{paper}_Q*.txt"))
    qs = [q for q in file_qs if q in QS] or QS
    # 卷面 = 题目集合：题库里有的题即使本轮缺报告（--include-missing）或显式给了 --full，也要占分母
    if include_missing and bank:
        qs = sorted(set(qs) | {q for q in bank if q not in qs})
    qs = sorted(set(qs) | set(full_override))
    questions, score_overrides, paths = {}, {}, {}
    for q in qs:
        f = rdir / f"{paper}_{q}.txt"
        if not f.exists():
            questions[q] = {"score": None, "full": full_override.get(q) or bank.get(q),
                            "pass": 0, "denom": 0,
                            "unjudged": True, "missing_report": True}
            continue
        paths[q] = str(f)
        txt = f.read_text(encoding="utf-8", errors="replace")
        m = RE_SCORE.search(txt)
        if not m:
            questions[q] = {"score": None, "full": full_override.get(q) or bank.get(q),
                            "pass": 0, "denom": 0, "unjudged": True}
            continue
        sc = None if m.group(1) == "?" else float(m.group(1))
        fl = None if m.group(2) == "?" else float(m.group(2))
        # 0.0/0.0 ≠ 题目没有分值：先按题面「满分：x 分」补，再按题库补，最后才认 0
        if not fl:
            mf = re.search(r"满分[:：]\s*([\d.]+)", txt)
            fl = float(mf.group(1)) if mf else None
        if not fl:
            fl = bank.get(q)
        fl = full_override.get(q) or fl
        unj = sc is None            # 「未判出」指分数没判出来；满分可由题面补全
        pas = int(m.group(3))
        if q in zeros:
            if sc not in (None, 0.0) or pas:
                score_overrides[q] = {"raw": sc, "applied": 0.0, "raw_pass": pas,
                                      "denom": int(m.group(4))}
            sc, pas = 0.0, 0        # 得分与子项通过都按失败计，满分/分母仍留在卷面
        questions[q] = {"score": sc, "full": fl, "pass": pas, "denom": int(m.group(4)),
                        "unjudged": unj}

    full_total = sum(v["full"] for v in questions.values() if v["full"])
    score = sum(v["score"] or 0.0 for v in questions.values())
    pas = sum(v["pass"] for v in questions.values())
    den = sum(v["denom"] for v in questions.values())
    rt = load_runtime(runtime_dir or bundle, paper, qs, paths, drop_tokens)
    per = rt["per"]
    got = [per[q] for q in qs if q in per]

    def agg(fn) -> float:
        return fn([fn2(v) for v in got]) if got else 0.0

    durs = sorted(v["dur"] for v in got)
    p90 = st.quantiles(durs, n=10)[8] if len(durs) >= 10 else (durs[-1] if durs else 0.0)
    tin = sum(v["tin"] for v in got)
    tout = sum(v["tout"] for v in got)
    n_real = len(got) or 1
    med = st.median([v["tin"] for v in got]) if got else 0.0
    if drop_tokens:
        outliers = [q for q in qs if q in per and q in drop_tokens]
    elif auto_drop_tokens:
        outliers = sorted((q for q in qs if q in per and med and per[q]["tin"] > 5 * med),
                          key=lambda q: -per[q]["tin"])
    else:
        outliers = []      # 缺省不做任何剔除：口径必须由 --drop-tokens 显式给
    tin_ex = tin - sum(per[q]["tin"] for q in outliers)
    n_ex = n_real - len(outliers)

    return {
        "label": label, "dir": str(bundle), "runtime_dir": str(runtime_dir or bundle), "note": note,
        "report_dir": str(rdir), "report_count": len(file_qs), "question_count": len(qs),
        "questions": questions, "score_overrides": score_overrides,
        "totals": {
            "score": round(score, 1), "full_total": full_total,
            "score_rate": score / full_total * 100 if full_total else 0.0,
            "pass": pas, "pass_denom": den, "pass_rate": pas / den * 100 if den else 0.0,
            "full_count": sum(1 for v in questions.values() if v["full"] and v["score"] == v["full"]),
            "zero_count": sum(1 for v in questions.values() if (v["score"] or 0) == 0),
            "zero_count_judged": sum(1 for v in questions.values()
                                     if not v["unjudged"] and (v["score"] or 0) == 0),
            "unknown_full": [q for q, v in questions.items() if not v["full"]],
            "unjudged": [q for q in qs if questions[q]["unjudged"]],
            "missing_report": [q for q in qs if questions[q].get("missing_report")],
        },
        "official": official_summary(bundle),
        "runtime": {
            "source": rt["source"], "耗时来源": rt.get("耗时来源"), "指标来源": rt.get("指标来源"),
            "会话状态": rt.get("会话状态"), "missing_trace": rt.get("missing_trace", []),
            "n": len(got),
            "seconds_total": round(sum(durs), 1), "seconds_mean": round(sum(durs) / n_real, 1),
            "seconds_median": round(st.median(durs), 1) if durs else 0.0, "seconds_p90": round(p90, 1),
            "tools_total": sum(v["tools"] for v in got), "tools_mean": round(sum(v["tools"] for v in got) / n_real, 2),
            "turns_total": sum(v["turns"] for v in got), "turns_mean": round(sum(v["turns"] for v in got) / n_real, 2),
            "input_total": tin, "input_mean": round(tin / n_real, 2),
            "output_total": tout, "output_mean": round(tout / n_real, 2),
            "token_outliers": outliers,
            "input_mean_ex_outliers": round(tin_ex / n_ex, 2) if n_ex else None,
            "input_total_ex_outliers": tin_ex,
            "total_mean_ex_outliers": round(tin_ex / n_ex + tout / n_real, 2) if n_ex else None,
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="KOS 环境评分/运行指标统计器")
    ap.add_argument("dirs", nargs="*", help="bundle 目录（不带 --env 时用，label 取目录名）")
    ap.add_argument("--env", action="append", default=[], metavar="NAME=DIR")
    ap.add_argument("--runtime", action="append", default=[], metavar="NAME=DIR",
                    help="运行指标改从该目录读（如 docx 另存轮借用原始轮）")
    ap.add_argument("--zero", action="append", default=[], metavar="NAME=Q08,Q40",
                    help="口径：把该环境这些题的得分强制记 0（满分仍留在卷面）")
    ap.add_argument("--full", action="append", default=[], metavar="NAME=Q53:4,Q64:20",
                    help="口径：显式指定这些题的满分（覆盖报告与题库）；缺报告的题也可借此纳入卷面")
    ap.add_argument("--questions-root", action="append", default=[],
                    help="题库根目录（含 Qxx/ExamRequirements.txt，可重复）；缺省自动尝试 <bundle>/exam_questions 与 <root>/exam_questions")
    ap.add_argument("--include-missing", action="store_true",
                    help="把题库里有、本轮没有报告的题也纳入卷面（得分 0、未判出），保证分母是整卷")
    ap.add_argument("--note", action="append", default=[], metavar="NAME=TEXT", help="环境说明（写进报告）")
    ap.add_argument("--drop-tokens", action="append", default=[], metavar="NAME=Q15,Q28",
                    help="口径：这些题的输入 token 视为异常（上下文重算重复累加），报告用剔除后的均值；缺省不剔除")
    ap.add_argument("--auto-drop-tokens", action="store_true",
                    help="按「输入 token > 5×中位数」自动识别异常题（启发式，缺省关闭）")
    ap.add_argument("--paper", default="799294806812524544")
    ap.add_argument("--root", default=".", help="相对路径的基准目录")
    ap.add_argument("--out", default=None, help="输出 JSON 路径；缺省打到 stdout")
    a = ap.parse_args()

    root = Path(a.root).resolve()
    specs = list(a.env) + list(a.dirs)
    if not specs:
        ap.error("至少给一个 --env NAME=DIR 或目录")
    kv = lambda items: {s.split("=", 1)[0]: s.split("=", 1)[1] for s in items if "=" in s}
    runtimes, zeros, notes = kv(a.runtime), kv(a.zero), kv(a.note)
    drops = kv(a.drop_tokens)
    fulls = {k: {x.split(":")[0]: float(x.split(":")[1]) for x in v.split(",") if ":" in x}
             for k, v in kv(a.full).items()}

    envs = []
    for spec in specs:
        label, d = spec.split("=", 1) if "=" in spec else (Path(spec).name, spec)
        bundle = (root / d).resolve()
        if not bundle.is_dir():
            print(f"[warn] 目录不存在，跳过：{bundle}", file=sys.stderr); continue
        paper = find_paper(bundle, a.paper)
        if not paper:
            print(f"[warn] 找不到 report/<paper>/：{bundle}", file=sys.stderr); continue
        rdir = (root / runtimes[label]).resolve() if label in runtimes else None
        qroots = [Path(p).resolve() for p in a.questions_root] or [
            bundle / "exam_questions", root / "exam_questions"]
        bank = load_question_bank(qroots)
        e = collect(label, bundle, paper, rdir, [x.strip() for x in zeros.get(label, "").split(",") if x.strip()],
                    notes.get(label, ""), [x.strip() for x in drops.get(label, "").split(",") if x.strip()],
                    a.auto_drop_tokens, bank, fulls.get(label), a.include_missing)
        envs.append(e)

    # 满分是「题目的属性」而不是「环境的属性」：某环境某题未判出（?/?）时用其他环境补全，
    # 得分率一律以整卷满分为分母，保证环境之间可比。
    full_map = {q: max((e["questions"].get(q, {}).get("full") or 0) for e in envs) for q in QS} if envs else {}
    full_total = sum(full_map.values())
    for e in envs:
        e["totals"]["full_total"] = full_total
        e["totals"]["score_rate"] = e["totals"]["score"] / full_total * 100 if full_total else 0.0
    doc = {"paper": a.paper, "full_total": full_total, "question_full": full_map,
           "envs": envs, "schema": "kos-env-stats/1"}

    for e in envs:
        t, o = e["totals"], e["official"]
        flag = "" if not o or abs(o["score"] - t["score"]) < 0.05 else f"  ⚠ 与官方 {o['score']} 不一致"
        zero_extra = t["zero_count"] - t["zero_count_judged"]
        zero_note = f"（含未判出共 {t['zero_count']}）" if zero_extra else ""
        print(f"[{e['label']}] {t['score']}/{t['full_total']} ({t['score_rate']:.2f}%) | "
              f"{t['pass']}/{t['pass_denom']} ({t['pass_rate']:.2f}%) | 满分 {t['full_count']} 零分 {t['zero_count_judged']}{zero_note} | "
              f"题 {e['question_count']}（有报告 {e['report_count']}） | 运行指标 {e['runtime']['source']} | "
              f"未判出 {t['unjudged']} | token 异常 {e['runtime']['token_outliers']}{flag}", file=sys.stderr)
        if t.get("unknown_full"):
            print(f"[warn] {e['label']} 满分未知、未计入卷面：{t['unknown_full']}"
                  f"（用 --full {e['label']}=Qxx:分值 补）", file=sys.stderr)
    text = json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
        print(f"已写出 {a.out}（{len(text)} 字节）", file=sys.stderr)
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
