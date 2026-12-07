# -*- coding: utf-8 -*-
"""2_failures.py — 抽目标轮次的失败子项，并补齐跨轮/跨通道对照与规则组。

用法:
    python 2_failures.py --round kos_auto_exam_cowork_L2L1_20261016
    python 2_failures.py --round <路径> --paper <id> --out failures.json

输出 failures.json:
  {paper, round, header:{score,full,pass,denom}, totals:{items,ok,fail,lost},
   fails:[{q,label,text,norm,got,max,trace_id,urls,session_state,
           rubric:{by,full_score,file_name,n_rules}, cross:{轮次:"g/m"},
           family:{same,other}}],
   cross_rounds:[...], inventory:[{round,score,full,unjudged,missing}]}
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import koslib as K  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--round", required=True)
    ap.add_argument("--paper", default="")
    ap.add_argument("--q", default="", help="只看某些题，逗号分隔，如 Q14,Q21")
    ap.add_argument("--out", default="")
    ap.add_argument("--root", default="")
    a = ap.parse_args()

    root = K.find_root(Path(a.root) if a.root else None)
    rounds = K.find_rounds(root)
    key = Path(a.round).name
    target = next((r for r in rounds if key in (r["name"], r["dir"].name)), None)
    if not target:
        raise SystemExit(f"找不到轮次 {a.round}；可选：{[r['name'] for r in rounds]}")

    paper = a.paper or (target["papers"][0] if len(target["papers"]) == 1 else "")
    if not paper:
        raise SystemExit(f"该轮次有多张卷 {target['papers']}，请用 --paper 指定")

    qs = K.qids_of(target["reports"][paper], paper) or [f"Q{i:02d}" for i in range(1, 101)]
    cur = K.load_round(target, paper, qs)["per_q"]
    only = [s.strip().upper() for s in a.q.split(",") if s.strip()] if a.q else []
    if only:
        qs = [q for q in qs if q in only]
        print(f"只分析 {', '.join(qs)}")

    items_all = [(q, it) for q in qs if cur.get(q) for it in cur[q]["items"]]
    fails = []
    for q, it in items_all:
        if it["got"] >= it["max"] - 1e-9:
            continue
        rep = cur[q]
        fails.append({"q": q, "label": it["label"], "text": it["text"],
                      "norm": it["norm"], "got": it["got"], "max": it["max"],
                      "trace_id": rep["trace_id"], "urls": rep["urls"],
                      "session_state": rep["session_state"]})

    # 跨轮对照（同族 + 异通道）
    peers = [r for r in rounds if r["name"] != target["name"] and paper in r["reports"]]
    cache = K.cross_matrix(fails, peers, paper, qs)
    for f in fails:
        f["family"] = K.family_stats(f, peers + [target], target["name"])

    # 规则组（优先级：rubric_overrides 生效版 > rubric.json > scoring_xml_cache）
    rdir = K.rubric_dir(root, paper)
    fb = None
    rj = root / "analysis/data/rubric.json"
    if rj.is_file():
        fb = K.read_json(rj)
    engine = root / "analysis/scripts"
    for f in fails:
        ov = K.override_rubric_path(root, paper, f["q"])
        groups = K.load_groups(rdir, f["q"], fb, override=ov, engine_dir=engine)
        hit, by = None, ""
        for g in groups:
            if K.norm(g.get("desc")) == f["norm"]:
                hit, by = g, "desc"
                break
        if hit is None:
            rep_items = cur[f["q"]]["items"]
            i = next(i for i, it in enumerate(rep_items) if it["norm"] == f["norm"])
            if len(groups) == len(rep_items):
                g = groups[i]
                try:
                    if abs(float(g.get("full_score") or 0) - rep_items[i]["max"]) < 1e-6:
                        hit, by = g, "index"
                except (TypeError, ValueError):
                    pass
        f["rubric"] = {"by": by,
                       "n_rules": len((hit or {}).get("rules") or (hit or {}).get("items") or []),
                       "src": (hit or {}).get("_src", ""),
                       "full_score": (hit or {}).get("full_score"),
                       "file_name": (hit or {}).get("file_name", "")} if hit else {}
        f["group"] = hit

    K.occ_key(fails)   # Q#label#occ 写进 json，8_verify / 6_render 共用
    ok = sum(1 for _, it in items_all if it["got"] >= it["max"] - 1e-9)
    lost = sum(f["max"] - f["got"] for f in fails)
    score_sum = sum(cur[q]["score"] for q in qs if cur.get(q) and cur[q]["score"] is not None)
    full_sum = sum(cur[q]["full"] for q in qs if cur.get(q) and cur[q]["full"] is not None)
    pass_sum = sum(cur[q]["pass"] for q in qs if cur.get(q) and cur[q]["pass"] is not None)
    denom_sum = sum(cur[q]["denom"] for q in qs if cur.get(q) and cur[q]["denom"] is not None)
    unjudged = []
    for q in qs:
        rep = cur.get(q)
        if rep is None:
            unjudged.append({"q": q, "reason": "无报告文件", "detail": ""})
        elif not rep["items"]:
            if rep["score_api_failed"]:
                r, det = "评分 API 请求失败（得分 ?/?）", "答卷已上传但评测服务未返回"
            elif rep["watchdog"]:
                r, det = "看门狗超时（>30 分钟）", f"会话状态 {rep['session_state']}"
            elif rep["no_eval_section"]:
                r, det = "评分子进程返回但结果未写入报告", "报告缺「评测结果」段"
            else:
                r, det = "机评返回 0 条子项", "评测段存在但无子项评分"
            unjudged.append({"q": q, "reason": r, "detail": det})
    out = {
        "paper": paper, "round": target["name"], "dir": str(root),
        "report_dir": str(target["reports"][paper]),
        "rubric_dir": str(rdir) if rdir else "",
        "header": {"score": round(score_sum, 1), "full": round(full_sum, 1),
                   "pass": pass_sum, "denom": denom_sum},
        "totals": {"items": len(items_all), "ok": ok, "fail": len(fails),
                   "lost": round(lost, 2)},
        "unjudged": unjudged,
        "only_q": only,
        "fails": fails,
        "cross_rounds": [{"name": r["name"], "kind": r["kind"], "family": r["family"],
                          "score": round(sum(v["score"] for v in cache.get(r["name"], {}).values()
                                             if v and v["score"] is not None), 1)}
                         for r in peers],
        "inventory": [{"round": r["name"], "kind": r["kind"], "family": r["family"]}
                      for r in rounds],
    }
    outp = Path(a.out) if a.out else root / "analysis/out" / target["name"] / "failures.json"
    outp.parent.mkdir(parents=True, exist_ok=True)
    K.write_json(outp, out)

    # 恒等式自检：Σ(子项 max-got) 必须等于 该轮满分 - 得分
    diff = round((full_sum - score_sum) - lost, 2)
    if abs(diff) > 1e-6:
        print(f"⚠ 恒等式不成立：满分-得分={full_sum - score_sum:g}，Σ丢分={lost:g}，差 {diff:g}"
              f"（多半是子项 max 与题满分不一致，或有题既无得分又有子项）")

    print(f"轮次 {target['name']}　卷 {paper}")
    print(f"得分 {score_sum:g}/{full_sum:g}，通过 {pass_sum}/{denom_sum}")
    print(f"判出子项 {len(items_all)}，通过 {ok}，失败 {len(fails)}，丢分 {lost:g}")
    print(f"规则缓存 {rdir if rdir else '（未找到，rubric 组为空）'}")
    by = {"desc": 0, "index": 0, "": 0}
    for f in fails:
        by[f["rubric"].get("by", "")] += 1
    print(f"规则组对齐：desc {by['desc']}，index {by['index']}（文本有出入，靠序号+满分兜底），"
          f"未匹配 {by['']}")
    src = Counter(f["rubric"].get("src", "") for f in fails if f["rubric"])
    print(f"  规则来源：rubric_override(生效版) {src.get('rubric_override', 0)}，"
          f"rubric.json {src.get('rubric.json', 0)}，scoring_xml_cache {src.get('scoring_xml_cache', 0)}")
    ovq = sorted({f["q"] for f in fails if f.get("rubric", {}).get("src") == "rubric_override"})
    if ovq:
        print(f"  生效版规则（rubric_overrides 改判题）：{', '.join(ovq)}")
    if src.get("scoring_xml_cache"):
        print("  ⚠ 有子项只能用 scoring_xml 缓存（扁平 rules，嵌套 or_block 会丢）→ "
              "离线复算可能与机评冲突，报告里要标「对齐待确认」")
    if by["index"]:
        print("  ⚠ index 对齐的题，rubric 文本与报告文本不一致（例如缓存写『橙色，着色4』"
              "而报告写『巧克力黄，着色4』），建议抽查 1-2 条确认没串行")
    print(f"对照轮次 {len(peers)}：{', '.join(r['name'] for r in peers[:8])}"
          f"{' …' if len(peers) > 8 else ''}")
    miss = [q for q in qs if not cur.get(q) or not cur[q]["items"]]
    if miss:
        print(f"未判出/无子项 {len(miss)} 题：{miss}")
        for u in unjudged:
            print(f"  {u['q']}: {u['reason']}（{u['detail']}）")
    print(f"-> {outp}")


if __name__ == "__main__":
    main()
