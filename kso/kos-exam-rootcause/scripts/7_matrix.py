# -*- coding: utf-8 -*-
"""7_matrix.py — 跨环境「每题的每个子项得分」矩阵（xlsx）。

一行 = 一道题的一个子项，一列 = 一个轮次；空白格单独成页并说明原因（空白 ≠ 0 分）。

用法:
    python 7_matrix.py --out 各环境子项得分矩阵.xlsx
    python 7_matrix.py --paper 799294806812524544 --rounds L2L1_20261013,L2L1_20261016
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import koslib as K  # noqa: E402

SHORT = {"docx": "灵犀docx", "cowork": "线上cowork", "jsapi": "纯jsapi", "edit": "edit"}


def label_of(r: dict) -> str:
    """环境短名：分层轮次 L2L1_日期 / L2L1all_日期；kos-result 快照按通道命名，其余保留目录名。"""
    name = r["name"].split("/")[-1]
    m = re.search(r"(L2L1all|L2L1)_(\d{8})", name)
    if m:
        return f"{m.group(1)}_{m.group(2)}"
    if name.startswith("res-"):
        low = name.lower()
        suffix = "-resave" if "resave" in low else ""
        for key, alias in (("docx", "灵犀docx"), ("cowork", "线上cowork"),
                           ("jsapi", "纯jsapi"), ("edit", "线上edit")):
            if key in low:
                return alias + suffix
    return name[:22]


DEFAULT_CHANNELS = ["res-docx-resave-20260923", "res-cowork-20260921", "res-jsapi-20260922"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--paper", default="")
    ap.add_argument("--rounds", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--all", action="store_true", help="包含所有历史实验轮次")
    a = ap.parse_args()

    root = K.find_root()
    rounds = K.find_rounds(root)
    if a.rounds:
        want = [s.strip() for s in a.rounds.split(",") if s.strip()]
        rounds = [r for r in rounds if any(w in r["name"] or r["name"].endswith(w) for w in want)]
    elif not a.all:
        rounds = [r for r in rounds
                  if K.is_layered(r["name"]) or r["name"] in [f"kos-result/{c}" for c in DEFAULT_CHANNELS]]
    paper = a.paper or next((pp for r in rounds for pp in r["papers"]), "")
    rounds = [r for r in rounds if paper in r["reports"]]
    if not rounds:
        raise SystemExit("没有匹配的轮次/试卷")

    qs = sorted({q for r in rounds for q in K.qids_of(r["reports"][paper], paper)}) \
        or [f"Q{i:02d}" for i in range(1, 101)]
    data, lab_by_name = {}, {}
    for r in rounds:
        lab = label_of(r)
        n = 2
        while lab in data:
            n += 1
            lab = f"{label_of(r)}#{n}"
            print(f"  ⚠ 环境短名碰撞：{label_of(r)} 已被占用，改用 {lab}（完整轮次名 {r['name']}）")
        lab_by_name[r["name"]] = lab
        data[lab] = K.load_round(r, paper, qs)["per_q"]
    envs = list(data)

    # 以条目最全的轮次作为子项清单
    canon_q = {}
    for q in qs:
        best = None
        for e in envs:
            rep = data[e].get(q)
            if rep and rep["items"] and (best is None or len(rep["items"]) > len(best["items"])):
                best = rep
        canon_q[q] = best

    rows = []
    for q in qs:
        base = canon_q[q]
        if not base:
            continue
        for i, it in enumerate(base["items"]):
            vals = {}
            for e in envs:
                rep = data[e].get(q)
                if not rep:
                    vals[e] = None
                    continue
                hit = next((x for x in rep["items"] if x["norm"] == it["norm"]), None)
                if hit is None and len(rep["items"]) == len(base["items"]):
                    hit = rep["items"][i]
                vals[e] = None if hit is None else hit["got"]
            rows.append({"q": q, "label": it["label"], "text": it["text"],
                         "max": it["max"], "vals": vals})

    # ---------- xlsx ----------
    from openpyxl import Workbook
    from openpyxl.comments import Comment
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    FONT, big, thin = "微软雅黑", Font(name="微软雅黑", size=10, bold=True, color="FFFFFF"), Side(style="thin", color="D9D9D9")
    bd = Border(left=thin, right=thin, top=thin, bottom=thin)
    head_fill = PatternFill("solid", fgColor="1F4E79")
    zero_fill = PatternFill("solid", fgColor="FCE4E4")
    full_fill = PatternFill("solid", fgColor="E2EFDA")
    na_fill = PatternFill("solid", fgColor="F2F2F2")

    wb = Workbook()
    ws = wb.active
    ws.title = "子项得分矩阵"
    head = ["#", "题号", "子项号", "子项", "满分", *envs, "拿到环境数", "最高分", "分层全灭", "12 全灭"]
    ws.append(head)
    for c in range(1, len(head) + 1):
        cell = ws.cell(1, c)
        cell.font, cell.fill, cell.border = big, head_fill, bd
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[1].height = 32

    layered = [e for e in envs if K.is_layered(e)]
    for i, r in enumerate(rows, 1):
        vals = [r["vals"].get(e) for e in envs]
        got = [v for v in vals if v is not None]
        best = max(got) if got else 0
        npass = sum(1 for v in got if v > 0)
        lay = [r["vals"].get(e) for e in layered if r["vals"].get(e) is not None]
        lay_all = "是" if lay and all(v <= 0 for v in lay) and len(lay) == len(layered) else \
                  ("是*" if lay and all(v <= 0 for v in lay) else "")
        ws.append([i, r["q"], r["label"], r["text"], r["max"], *vals,
                   f"{npass}/{len(envs)}", best, lay_all,
                   "是" if best <= 0 else ""])

    for r_i in range(2, ws.max_row + 1):
        mx = ws.cell(r_i, 5).value
        for idx, e in enumerate(envs):
            c = 6 + idx
            cell = ws.cell(r_i, c)
            v = cell.value
            cell.border = bd
            cell.font = Font(name=FONT, size=9)
            cell.alignment = Alignment(horizontal="center", vertical="center")
            if v is None:
                cell.fill = na_fill
                cell.font = Font(name=FONT, size=9, color="808080")
                continue
            if v <= 0:
                cell.fill, cell.font = zero_fill, Font(name=FONT, size=9, color="C00000")
            elif v >= mx - 1e-9:
                cell.fill, cell.font = full_fill, Font(name=FONT, size=9, bold=True, color="006100")
        for c in (1, 2, 3, 5, 6 + len(envs), 7 + len(envs), 8 + len(envs), 9 + len(envs)):
            cell = ws.cell(r_i, c)
            cell.font = Font(name=FONT, size=9)
            cell.alignment = Alignment(horizontal="center", vertical="center")
        tc = ws.cell(r_i, 4)
        tc.alignment, tc.font = Alignment(horizontal="left", vertical="center", wrap_text=True), Font(name=FONT, size=9)

    ws.column_dimensions["A"].width = 5
    ws.column_dimensions["B"].width = 7
    ws.column_dimensions["C"].width = 7
    ws.column_dimensions["D"].width = 62
    ws.column_dimensions["E"].width = 6
    for idx in range(len(envs)):
        ws.column_dimensions[get_column_letter(6 + idx)].width = 9
    ws.freeze_panes = "E2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(head))}{ws.max_row}"

    # 按题汇总
    ws2 = wb.create_sheet("按题汇总")
    h2 = ["题号", "满分", *envs, "最高分", "分层全灭子项数"]
    ws2.append(h2)
    for c in range(1, len(h2) + 1):
        cell = ws2.cell(1, c)
        cell.font, cell.fill, cell.border = big, head_fill, bd
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for q in dict.fromkeys(r["q"] for r in rows):
        rel = [r for r in rows if r["q"] == q]
        full = sum(r["max"] for r in rel)
        vals = []
        for e in envs:
            vs = [r["vals"].get(e) for r in rel if r["vals"].get(e) is not None]
            vals.append(round(sum(vs), 2) if vs else None)
        got = [v for v in vals if v is not None]
        nlay = 0
        for r in rel:
            lay = [r["vals"].get(e) for e in layered if r["vals"].get(e) is not None]
            if lay and all(v <= 0 for v in lay):
                nlay += 1
        ws2.append([q, full, *vals, max(got) if got else None, nlay])
    for r_i in range(2, ws2.max_row + 1):
        for c in range(1, len(h2) + 1):
            cell = ws2.cell(r_i, c)
            cell.border, cell.font = bd, Font(name=FONT, size=9)
            cell.alignment = Alignment(horizontal="center", vertical="center")
    ws2.column_dimensions["A"].width = 8
    ws2.column_dimensions["B"].width = 7
    for idx in range(len(envs)):
        ws2.column_dimensions[get_column_letter(3 + idx)].width = 9
    ws2.freeze_panes = "C2"

    # 环境总览
    ws3 = wb.create_sheet("环境总览")
    h3 = ["环境", "题数", "总分", "满分", "判出子项", "满分子项", "未判出子项", "说明"]
    ws3.append(h3)
    for c in range(1, len(h3) + 1):
        cell = ws3.cell(1, c)
        cell.font, cell.fill, cell.border = big, head_fill, bd
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for r in rounds:
        e = lab_by_name[r["name"]]
        per = data[e]
        sc = sum(v["score"] for v in per.values() if v and v["score"] is not None)
        fu = sum(v["full"] for v in per.values() if v and v["full"] is not None)
        unj = sum(1 for r2 in rows if r2["vals"].get(e) is None)
        items = [(r2["vals"].get(e), r2["max"]) for r2 in rows if r2["vals"].get(e) is not None]
        ws3.append([e, r["name"], round(sc, 1), round(fu, 1), len(items),
                    sum(1 for v, m in items if v >= m - 1e-9), unj, ""])
    for r_i in range(2, ws3.max_row + 1):
        for c in range(1, len(h3) + 1):
            cell = ws3.cell(r_i, c)
            cell.border, cell.font = bd, Font(name=FONT, size=9)
            cell.alignment = Alignment(horizontal="left" if c in (1, 2) else "center", vertical="center")
    ws3.column_dimensions["A"].width = 14
    ws3.column_dimensions["B"].width = 40
    for j in range(3, 8):
        ws3.column_dimensions[get_column_letter(j)].width = 11
    ws3.column_dimensions["H"].width = 40
    ws3.freeze_panes = "A2"

    # 未判出明细
    ws4 = wb.create_sheet("未判出明细")
    h4 = ["#", "环境", "题号", "子项号", "满分", "成因"]
    ws4.append(h4)
    for c in range(1, len(h4) + 1):
        cell = ws4.cell(1, c)
        cell.font, cell.fill, cell.border = big, head_fill, bd
        cell.alignment = Alignment(horizontal="center", vertical="center")
    n = 0
    for r in rows:
        for e in envs:
            if r["vals"].get(e) is not None:
                continue
            n += 1
            rep = data[e].get(r["q"])
            if rep is None:
                why = "该环境没有这道题的报告"
            elif rep["score_api_failed"]:
                why = "评分 API 请求失败（得分 ?/?）"
            elif rep["watchdog"]:
                why = "看门狗超时，整题未判"
            elif rep["no_eval_section"]:
                why = "评分子进程返回但结果未写入报告"
            else:
                why = "子项集与该轮不同 / 未判出"
            ws4.append([n, e, r["q"], r["label"], r["max"], why])
    for r_i in range(2, ws4.max_row + 1):
        for c in range(1, len(h4) + 1):
            cell = ws4.cell(r_i, c)
            cell.border, cell.font = bd, Font(name=FONT, size=9)
            cell.alignment = Alignment(horizontal="left" if c == 6 else "center", vertical="center")
    for col, w in {"A": 5, "B": 14, "C": 7, "D": 8, "E": 6, "F": 52}.items():
        ws4.column_dimensions[col].width = w

    out = Path(a.out) if a.out else K.find_root() / "analysis/out" / f"子项得分矩阵_{paper}.xlsx"
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    blanks = sum(1 for r in rows for e in envs if r["vals"].get(e) is None)
    print(f"矩阵 {len(rows)} 行 × {len(envs)} 环境；空白 {blanks} 格（见「未判出明细」）")
    print(f"环境：{', '.join(envs)}")
    print(f"-> {out}")


if __name__ == "__main__":
    main()
