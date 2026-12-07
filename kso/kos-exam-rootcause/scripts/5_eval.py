# -*- coding: utf-8 -*-
"""5_eval.py — 用官方规则对失败子项做离线复算，产出「实测 vs 期望」。

这是整个流程里最关键的一步：机评只给分，规则给的是**可复核的属性级事实**。

用法:
    python 5_eval.py --failures failures.json --bundle out/bundle_<round> --out evidence.json
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import koslib as K  # noqa: E402


def load_evaluator(root: Path):
    scripts = root / "analysis/scripts"
    if not (scripts / "ooxml_eval.py").is_file():
        raise SystemExit(f"缺少离线求值模块：{scripts}/ooxml_eval.py\n"
                         f"（需要仓库自带 analysis/scripts：ooxml_doc / ooxml_eval / validate_eval / "
                         f"rule_compare / answers / paths）")
    sys.path.insert(0, str(scripts))
    # paths.py 里 ROOT 是硬编码的；换机器/换仓库时先把模块属性改掉，再 import 依赖它的模块
    import paths  # noqa: E402
    old_root = Path(paths.ROOT).resolve()
    if old_root != root.resolve():
        paths.ROOT = root
        paths.DATA = root / "analysis/data"
        paths.ANALYSIS = root / "analysis"
        paths.OUT = root / "analysis/out"
        paths.RESULT_ROOT = root / "kos-result"
        print(f"  · paths.ROOT 覆盖：{old_root} → {root}")
    from ooxml_doc import Doc                     # noqa: E402
    from ooxml_eval import Evaluator              # noqa: E402
    from validate_eval import eval_group          # noqa: E402
    return Doc, Evaluator, eval_group


def to_eval_group(g: dict) -> dict:
    """scoring_xml 缓存里的 group(rules) → eval_group 需要的 group(items)。"""
    if "items" in g:
        return g
    return {"file_name": g.get("file_name", ""),
            "full_score": g.get("full_score"),
            "logic": (g.get("logic") or "and").lower(),
            "items": [{"kind": "rule", **r} for r in (g.get("rules") or [])]}


def walk(items, out):
    for it in items or []:
        if "sub" in it:
            walk(it.get("sub"), out)
        else:
            r = it.get("res") or it
            out.append({"ok": r.get("ok"), "path": r.get("path"),
                        "actual": r.get("actual"), "expected": r.get("expected"),
                        "operator": r.get("operator"), "note": r.get("note")})


def candidates(qdir: Path, file_name: str) -> list[Path]:
    if not qdir.is_dir():
        return []
    ext = Path(file_name).suffix.lower() if file_name else ""
    stem = Path(file_name).stem if file_name else ""
    fs = [f for f in qdir.iterdir() if f.is_file() and f.suffix.lower() in (".docx", ".doc", ".wps", ".xlsx", ".xls")]
    if ext:
        fs = [f for f in fs if f.suffix.lower() == ext] or fs
    named = [f for f in fs if stem and f.name.startswith(f"{stem}_答卷")]
    return named or [f for f in fs if f.name.startswith("_未命名")] or fs


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--failures", required=True)
    ap.add_argument("--bundle", required=True)
    ap.add_argument("--out", default="")
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()

    root = K.find_root()
    Doc, Evaluator, eval_group = load_evaluator(root)
    d = K.read_json(Path(a.failures))
    bundle = Path(a.bundle) / "exam_questions"
    if not bundle.is_dir():
        bundle = Path(a.bundle)

    fails = d["fails"][: a.limit or None]
    print(f"失败子项 {len(fails)}，答卷包 {bundle}")

    out, ok_eval, agree, no_group, no_file = [], 0, 0, 0, 0
    for f in fails:
        g = f.get("group") or {}
        entry = {"q": f["q"], "label": f["label"], "text": f["text"], "got": f["got"],
                 "max": f["max"], "eval": None, "rules": [], "answer_file": "",
                 "group_desc": (g.get("desc") or "")[:120], "file_name": g.get("file_name", ""),
                 "matched_by": (f.get("rubric") or {}).get("by", ""),
                 "rule_source": (f.get("rubric") or {}).get("src", ""), "error": ""}
        if not g or not (g.get("rules") or g.get("items")):
            no_group += 1
            entry["error"] = "无规则组"
            out.append(entry)
            continue
        cands = candidates(bundle / f["q"], g.get("file_name", ""))
        if not cands:
            no_file += 1
            entry["error"] = "答卷缺失"
            out.append(entry)
            continue
        want = f["got"] >= f["max"] - 1e-9
        best, best_meta, best_score = [], None, (-1, -1)
        for af in cands:
            try:
                ev = Evaluator(Doc(str(af)), af.parent)
                r = eval_group(ev, to_eval_group(g))
            except Exception as e:  # noqa: BLE001
                entry["error"] = f"求值异常: {type(e).__name__}: {e}"[:160]
                continue
            rr = []
            walk(r.get("items") or [], rr)
            score = (r.get("passed") == want, len(rr))
            if score > best_score:
                best, best_score = rr, score
                best_meta = {"passed": r.get("passed"), "unsupported": r.get("unsupported"),
                             "file": af.name}
        if not best:
            out.append(entry)
            continue
        ok_eval += 1
        good = bool(best_meta["passed"]) == want
        agree += good
        n_bad = sum(1 for x in best if not x["ok"])
        logic = best_meta.get("logic") or "and"
        if good:
            suspect = ""
        elif len(cands) > 1:
            suspect = f"多答卷候选（{len(cands)} 个），可能选错文件"
        elif n_bad:
            suspect = f"{logic} 组内有 {n_bad} 条规则未过，离线按 {logic} 判过；评分可能要求全过"
        else:
            suspect = "全部规则通过但机评 0 分，疑似规则集版本/口径差异"
        entry.update(rules=best, answer_file=best_meta["file"], eval={
            "passed": best_meta["passed"], "agrees_with_judge": good,
            "logic": logic, "n_fail_rules": n_bad,
            "unsupported": best_meta.get("unsupported"),
            "n_candidates": len(cands), "suspect": suspect})
        out.append(entry)

    outp = Path(a.out) if a.out else root / "analysis/out" / d["round"] / "evidence.json"
    outp.parent.mkdir(parents=True, exist_ok=True)
    K.write_json(outp, {"round": d["round"], "paper": d["paper"], "items": out})

    print(f"求值成功 {ok_eval}；无规则组 {no_group}；答卷缺失 {no_file}；"
          f"与机评一致 {agree}/{ok_eval}")
    if ok_eval - agree:
        rate = (ok_eval - agree) / max(ok_eval, 1)
        print("  ⚠ 与机评不一致的条目 → 优先怀疑「评分口径 / 规则集版本 / 答卷文件选错」而不是模型：")
        for e in out:
            if e["eval"] and not e["eval"]["agrees_with_judge"]:
                print(f"    {e['q']}#{e['label']} 机评 {e['got']:g}/{e['max']:g}，"
                      f"离线 {sum(1 for x in e['rules'] if x['ok'])}/{len(e['rules'])} 条通过"
                      f"（{e['eval'].get('suspect', '')}）")
        if rate > 0.2:
            qs = sorted({e["q"] for e in out
                         if e["eval"] and not e["eval"]["agrees_with_judge"]})
            print(f"  ⚠ 不一致率 {rate:.0%} 偏高：先人工抽查 {qs[:6]} 的答卷文件是否选对"
                  f"（同题多文件时按扩展名配对，可能配错），再判断是不是规则版本差异。")
    misses = [e for e in out if e["error"]]
    if misses:
        print(f"  {len(misses)} 条没拿到规则级证据（只能靠报告 + trace 归因）")
    print(f"-> {outp}")


if __name__ == "__main__":
    main()
