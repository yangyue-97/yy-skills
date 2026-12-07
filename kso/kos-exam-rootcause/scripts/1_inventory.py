# -*- coding: utf-8 -*-
"""1_inventory.py — 扫描仓库里所有轮次/试卷，输出数据完整性总览。

用法:
    python 1_inventory.py                # 全部轮次
    python 1_inventory.py --round <名字或路径> [--round ...]
    python 1_inventory.py --json out.json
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
    ap.add_argument("--round", action="append", default=[])
    ap.add_argument("--json", default="")
    ap.add_argument("--root", default="")
    a = ap.parse_args()

    root = Path(a.root) if a.root else K.find_root()
    rounds = K.find_rounds(root)
    if a.round:
        want = [Path(x).name for x in a.round]
        rounds = [r for r in rounds if r["name"] in want or r["dir"].name in want]
    if not rounds:
        raise SystemExit("没有找到任何带 report 的轮次")

    papers = sorted({p for r in rounds for p in r["papers"]})
    print(f"仓库：{root}")
    print(f"轮次：{len(rounds)}　试卷：{', '.join(papers)}\n")

    hdr = f"{'轮次':34} {'类型':4} {'试卷':18} {'题':>4} {'未判出':>5} {'缺报告':>5} {'得分':>7} {'满分':>6}"
    print(hdr)
    print("-" * len(hdr))
    inv = {"root": str(root), "papers": papers, "rounds": []}
    for r in rounds:
        for paper in r["papers"]:
            d = r["reports"][paper]
            qs = K.qids_of(d, paper) or [f"Q{i:02d}" for i in range(1, 101)]
            have = [q for q in qs if (d / f"{paper}_{q}.txt").is_file()]
            score = full = 0.0
            unjudged, api_fail, wd = [], [], []
            for q in have:
                rep = K.parse_report(d / f"{paper}_{q}.txt")
                if rep["score"] is None:
                    unjudged.append(q)
                    if rep["score_api_failed"]:
                        api_fail.append(q)
                    if rep["watchdog"]:
                        wd.append(q)
                else:
                    score += rep["score"]
                    full += rep["full"] or 0
            miss = [q for q in qs if q not in have]
            print(f"{r['name'][:34]:34} {r['kind']:4} {paper:18} {len(have):4} "
                  f"{len(unjudged):5} {len(miss):5} {score:7.1f} {full:6.1f}")
            inv["rounds"].append({
                "round": r["name"], "kind": r["kind"], "family": r["family"],
                "dir": str(r["dir"]), "paper": paper, "n_reports": len(have),
                "missing": miss, "unjudged": unjudged,
                "score_api_failed": api_fail, "watchdog": wd,
                "score": round(score, 1), "full": round(full, 1),
            })

    bad = [x for x in inv["rounds"] if x["missing"] or x["unjudged"]]
    print(f"\n有缺口：{len(bad)} 个（轮次, 试卷）")
    for x in bad:
        bits = []
        if x["missing"]:
            bits.append(f"缺报告 {x['missing'][:6]}{'…' if len(x['missing']) > 6 else ''}")
        if x["unjudged"]:
            bits.append(f"未判出 {x['unjudged'][:6]}{'…' if len(x['unjudged']) > 6 else ''}")
        print(f"  {x['round']} / {x['paper']}: " + "；".join(bits))
    c = Counter((x["round"], q) for x in inv["rounds"] for q in x["unjudged"])
    if c:
        print("\n未判出成因（按报告内证据自动判定）：")
        for x in inv["rounds"]:
            for q in x["unjudged"]:
                tag = ("评分 API 失败" if q in x["score_api_failed"]
                       else "看门狗超时" if q in x["watchdog"] else "其他/报告缺评测段")
                print(f"  {x['round'][:28]:28} {q}: {tag}")

    if a.json:
        K.write_json(Path(a.json), inv)
        print(f"\n-> {a.json}")


if __name__ == "__main__":
    main()
