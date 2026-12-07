#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""verify_env_report — 通用校验器：把汇总报告里的**每个数字**回查统计 JSON。

替代只认识 2026-09 四环境报告的 `verify_report_table_4env.py`（legacy）。
环境数量不限；单一 JSON 或多 JSON 合并（与 `kos_env_report.py` 同一套合并逻辑）。

校验内容（对不上即 ✗，退出码 1）：
  1. JSON 自洽：各环境 totals 与 questions 逐项重算对账（得分/通过/满分题/零分/未判出）；
  2. 环境表：每个环境的得分格；
  3. 口径节：各环境「得分 = x」行、口径覆盖（--zero）、token 异常、运行指标缺失、未判出说明——
     有数据必须有说明，没数据不许凭空出现；
  4. 总览六行：得分/得分率/子项通过/通过率/满分题/零分题，逐格对账；
  5. 逐题详情：每题每环境得分格（含 † 口径覆盖标记）、胜者、领先；
  6. 两两胜负：胜场数、净得分、平数、净差；
  7. 结论排序行：每个环境的「名 得分」与得分率；
  8. 分桶表（给 --buckets 且报告含第四节时）：逐桶得分率/通过率与合计行。

用法：
  python verify_env_report.py <报告.md> --stats env_stats.json [--stats more.json] [--buckets buckets.json]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

r1 = lambda x: f"{int(x * 10 + 0.5) / 10:.1f}"   # 与 kos_env_report 同一套格式化
r2 = lambda x: f"{int(x * 100 + 0.5) / 100:.2f}"

TOL = 0.051  # 分数带一位小数的容差


class Rep:
    def __init__(self):
        self.checks = 0
        self.fails = 0

    def ok(self, name):
        self.checks += 1
        print(f"  ✓ {name}")

    def bad(self, name, detail):
        self.checks += 1
        self.fails += 1
        print(f"  ✗ {name}  {detail}")


def close(a, b, tol=TOL):
    return abs(float(a) - float(b)) <= tol


def block_of(text: str, marker: str) -> str:
    """从含 marker 的行起，到下一个 '## ' 标题行为止。"""
    lines = text.split("\n")
    out, on = [], False
    for ln in lines:
        if not on and marker in ln:
            on = True
            continue
        if on and ln.startswith("## "):
            break
        if on:
            out.append(ln)
    return "\n".join(out)


def rows_of(block: str) -> list[list[str]]:
    """md 表格 → 去星号的单元格行。"""
    out = []
    for ln in block.split("\n"):
        if not ln.startswith("|") or "---" in ln:
            continue
        cells = [c.strip().replace("*", "") for c in ln.strip().strip("|").split("|")]
        out.append(cells)
    return out


def find_row(rows, first, *contains) -> list[str] | None:
    for r in rows:
        if r and r[0] == first and all(c in " ".join(r) for c in contains):
            return r
    return None


def load_doc(stats_paths: list[str]) -> dict:
    docs = [json.loads(Path(p).read_text(encoding="utf-8")) for p in stats_paths]
    envs = [e for d in docs for e in d["envs"]]
    qfull: dict[str, float] = {}
    for d in docs:
        for q, v in (d.get("question_full") or {}).items():
            qfull[q] = max(qfull.get(q, 0), v or 0)
    full_total = sum(qfull.values()) or docs[0].get("full_total", 0)
    return {"paper": docs[0]["paper"], "envs": envs, "question_full": qfull,
            "full_total": full_total}


def main() -> int:
    ap = argparse.ArgumentParser(description="通用报告校验器（数字回查 env_stats JSON）")
    ap.add_argument("report", help="kos_env_report.py 生成的 md")
    ap.add_argument("--stats", nargs="+", required=True,
                    help="kos_env_stats.py 的 JSON（可多个，与生成报告时一致）")
    ap.add_argument("--buckets", default=None, help="分桶 JSON（报告含第四节时给）")
    a = ap.parse_args()

    doc = load_doc(a.stats)
    envs = doc["envs"]
    qfull = doc["question_full"]
    full_total = doc["full_total"]
    labels = [e["label"] for e in envs]
    n_env = len(envs)
    qs = sorted({q for e in envs for q in e["questions"]}, key=lambda q: int(q[1:]))
    text = Path(a.report).read_text(encoding="utf-8")
    rep = Rep()

    # 列序以报告环境表为准（生成器缺省按总分降序、--order 可指定），不是 json 的 envs 序
    head_block = text.split("## 口径")[0]
    hrows = rows_of(head_block)
    report_labels = [r[0] for r in hrows if r and r[0] in labels]
    if set(report_labels) == set(labels) and report_labels != labels:
        order = {l: i for i, l in enumerate(report_labels)}
        envs = sorted(envs, key=lambda e: order[e["label"]])
        labels = report_labels
        print(f"（列序按报告环境表：{' / '.join(labels)}）")

    def sc(e, q) -> float:
        return e["questions"].get(q, {}).get("score") or 0.0

    def full(q) -> float:
        if qfull.get(q):
            return float(qfull[q])
        for e in envs:
            f = e["questions"].get(q, {}).get("full")
            if f:
                return f
        return 0.0

    print(f"校验 {Path(a.report).name}：{n_env} 环境 / {len(qs)} 题 / 满分 {full_total:g}")

    # 1. JSON 自洽
    for e in envs:
        t = e["totals"]
        qd = e["questions"]
        k = e["label"]
        score = sum(v["score"] or 0.0 for v in qd.values())
        pas = sum(v["pass"] or 0 for v in qd.values())
        den = sum(v["denom"] or 0 for v in qd.values())
        fc = sum(1 for v in qd.values() if v["full"] and v["score"] == v["full"])
        zj = sum(1 for v in qd.values() if not v.get("unjudged") and (v["score"] or 0) == 0)
        unj = sorted((q for q, v in qd.items() if v.get("unjudged")), key=lambda q: int(q[1:]))
        name = f"JSON 自洽[{k}]"
        if not close(t["score"], score):
            rep.bad(f"{name} 得分", f"totals={t['score']:g} vs 重算={score:g}")
        elif (t["pass"], t["pass_denom"]) != (pas, den):
            rep.bad(f"{name} 子项", f"totals={t['pass']}/{t['pass_denom']} vs 重算={pas}/{den}")
        elif t["full_count"] != fc or t["zero_count_judged"] != zj:
            rep.bad(f"{name} 满分/零分", f"totals={t['full_count']}/{t['zero_count_judged']} vs 重算={fc}/{zj}")
        elif sorted(t["unjudged"], key=lambda q: int(q[1:])) != unj:
            rep.bad(f"{name} 未判出", f"totals={t['unjudged']} vs 重算={unj}")
        elif not close(t["full_total"], full_total):
            rep.bad(f"{name} 卷面满分", f"totals={t['full_total']:g} vs 合并={full_total:g}")
        elif not close(t["score_rate"], score / full_total * 100 if full_total else 0, 0.06):
            rep.bad(f"{name} 得分率", f"totals={t['score_rate']} vs 重算={score / full_total * 100:.4f}")
        else:
            rep.ok(f"JSON 自洽[{k}]")

    # 2. 标题与环境表
    title = text.split("\n", 1)[0]
    miss = [l for l in labels if l not in title]
    hrows = rows_of(head_block)
    if miss:
        rep.bad("标题环境名", f"缺 {miss}")
    else:
        rep.ok("标题环境名")
    for e in envs:
        r = find_row(hrows, e["label"])
        if r is None:
            rep.bad(f"环境表[{e['label']}]", "找不到行")
        elif len(r) < 2 or r[1] != f"{e['totals']['score']:.1f}":
            rep.bad(f"环境表[{e['label']}] 得分", f"报告={r[1] if r else '?'} vs JSON={e['totals']['score']:.1f}")
        else:
            rep.ok(f"环境表[{e['label']}]")

    # 3. 口径节：有数据必须有说明，没数据不许凭空出现
    kj = block_of(text, "## 口径")
    for e in envs:
        t, rt = e["totals"], e["runtime"]
        k = e["label"]
        want = f"**{k} 得分 = {t['score']:.1f}**"
        if want not in kj:
            rep.bad(f"口径[{k}] 得分行", f"缺 {want!r}")
            continue
        bits = []
        if t["unjudged"] and f"{len(t['unjudged'])} 题未判出" not in kj:
            bits.append("缺未判出说明")
        if e.get("score_overrides") and "**" + k + " 口径覆盖**" not in kj:
            bits.append("缺口径覆盖说明")
        if not e.get("score_overrides") and k + " 口径覆盖" in kj:
            bits.append("凭空出现口径覆盖")
        if rt.get("token_outliers") and f"**{k} 输入 token 异常题**" not in kj:
            bits.append("缺 token 异常说明")
        if rt.get("source") is None and f"**{k} 运行指标缺失**" not in kj:
            bits.append("缺运行指标缺失说明")
        if bits:
            rep.bad(f"口径[{k}] 说明", "；".join(bits))
        else:
            rep.ok(f"口径[{k}]")

    # 4. 总览六行
    ov = rows_of(block_of(text, "## 一、总览"))
    specs = [
        ("得分", lambda e: f"{e['totals']['score']:.1f} / {full_total:g}"),
        ("得分率", lambda e: f"{r2(e['totals']['score_rate'])}%"),
        ("子项通过", lambda e: f"{e['totals']['pass']} / {e['totals']['pass_denom']}"),
        ("通过率", lambda e: f"{r2(e['totals']['pass_rate'])}%"),
        ("满分题", lambda e: f"{e['totals']['full_count']} 题"),
        ("零分题", lambda e: f"{e['totals']['zero_count']} 题"),
    ]
    for name, fmt in specs:
        r = find_row(ov, name)
        if r is None or len(r) < n_env + 1:
            rep.bad(f"总览[{name}]", "行缺失或列数不符")
            continue
        bad = [labels[i] for i in range(n_env) if r[1 + i] != fmt(envs[i])]
        if bad:
            rep.bad(f"总览[{name}]", f"{bad} 列不符：报告 {r[1:1 + n_env]}")
        else:
            rep.ok(f"总览[{name}]")

    # 5. 逐题详情：每格 + 胜者 + 领先
    det = rows_of(block_of(text, "## 三、逐题详情"))
    for q in qs:
        v = {e["label"]: sc(e, q) for e in envs}
        mx = max(v.values())
        win = [l for l in labels if abs(v[l] - mx) < 1e-9]
        srt = sorted(v.values(), reverse=True)
        lead = 0.0 if len(win) == n_env else srt[0] - srt[len(win)]
        want_lab = "平" if len(win) == n_env else " / ".join(win)
        want_lead = "0" if lead == 0 else f"+{lead:.1f}"
        r = find_row(det, q)
        if r is None or len(r) < n_env + 1:
            rep.bad(f"详情[{q}]", "行缺失或列数不符")
            continue
        bad = []
        for i, e in enumerate(envs):
            want = f"{sc(e, q):.1f}" + (" †" if q in (e.get("score_overrides") or {}) else "")
            if r[1 + i] != want:
                bad.append(f"{labels[i]} 列 报告={r[1 + i]!r} vs 期望={want!r}")
        if n_env > 1:
            got_lab = r[1 + n_env]
            got_lead = r[2 + n_env] if len(r) > 2 + n_env else "?"
            if set(got_lab.split(" / ")) != set(want_lab.split(" / ")):
                bad.append(f"胜者 报告={got_lab!r} vs 期望={want_lab!r}")
            if got_lead != want_lead:
                bad.append(f"领先 报告={got_lead!r} vs 期望={want_lead!r}")
        if bad:
            rep.bad(f"详情[{q}]", "；".join(bad))
        else:
            rep.ok(f"详情[{q}]")

    # 6. 两两胜负
    if n_env > 1:
        vs = rows_of(block_of(text, "## 二、逐题胜负"))
        for i, x in enumerate(envs):
            for y in envs[i + 1:]:
                wx = sum(1 for q in qs if sc(x, q) > sc(y, q))
                wy = sum(1 for q in qs if sc(y, q) > sc(x, q))
                tie = sum(1 for q in qs if sc(x, q) == sc(y, q))
                nx = sum(sc(x, q) - sc(y, q) for q in qs if sc(x, q) > sc(y, q))
                ny = sum(sc(y, q) - sc(x, q) for q in qs if sc(y, q) > sc(x, q))
                net = abs(nx - ny)
                row = find_row(vs, "对比", x["label"], y["label"]) or \
                      find_row(vs, f"{x['label']} vs {y['label']}") or \
                      find_row(vs, f"{y['label']} vs {x['label']}")
                # find_row 兼容：首列是「A vs B」
                if row is None:
                    row = next((r for r in vs if r and f"{x['label']} vs {y['label']}" in r[0]
                                or f"{y['label']} vs {x['label']}" in r[0]), None)
                if row is None:
                    rep.bad(f"胜负[{x['label']} vs {y['label']}]", "找不到行")
                    continue
                left, right = (x, y) if row[0].startswith(f"{x['label']} vs") else (y, x)
                lw, rw = (wx, wy) if left is x else (wy, wx)
                ln_, rn_ = (nx, ny) if left is x else (ny, nx)
                line = " ".join(row)
                if (f"{lw} 题（+{r1(ln_)}）" not in line or f"{rw} 题（+{r1(rn_)}）" not in line
                        or f"+{r1(net)}" not in line or row[3] != str(tie)):
                    rep.bad(f"胜负[{row[0]}]", f"报告={row} vs 期望 {lw}/+{r1(ln_)}、{rw}/+{r1(rn_)}、平 {tie}、净差 +{r1(net)}")
                else:
                    rep.ok(f"胜负[{row[0]}]")

    # 7. 结论排序行
    concl = block_of(text, "## 五、结论")
    rank_line = next((ln for ln in concl.split("\n") if "排序" in ln), "")
    rank_line_ns = rank_line.replace("*", "")
    miss = [f"{e['label']} {e['totals']['score']:.1f}" for e in envs
            if f"{e['label']} {e['totals']['score']:.1f}" not in rank_line_ns]
    miss += [f"{r2(e['totals']['score_rate'])}%" for e in envs
             if f"{r2(e['totals']['score_rate'])}%" not in rank_line_ns]
    if not rank_line:
        rep.bad("结论排序行", "未找到")
    elif miss:
        rep.bad("结论排序行", f"缺 {miss}")
    else:
        rep.ok("结论排序行")

    # 8. 分桶表（可选）
    if a.buckets and "## 四、" in text:
        bj = json.loads(Path(a.buckets).read_text(encoding="utf-8"))
        buckets = bj["buckets"] if isinstance(bj, dict) else bj
        brows = rows_of(block_of(text, "## 四、按题目类型对比"))
        for b in buckets:
            ql = [q for q in b["questions"] if q in qs]
            f = sum(full(q) for q in ql)
            row = find_row(brows, b["name"])
            if row is None or len(row) < 3 + 2 * n_env:
                rep.bad(f"分桶[{b['name']}]", "行缺失或列数不符")
                continue
            bad = []
            if row[1] != str(len(ql)) or row[2] != f"{f:g}":
                bad.append(f"题数/满分 报告={row[1:3]} vs 期望={len(ql)}/{f:g}")
            for i, e in enumerate(envs):
                s = sum(sc(e, q) for q in ql)
                pn = sum(e["questions"].get(q, {}).get("pass", 0) for q in ql)
                pd = sum(e["questions"].get(q, {}).get("denom", 0) for q in ql)
                want_sr = f"{r1(s / f * 100) if f else 0}%"
                want_pr = f"{r1(pn / pd * 100) if pd else 0}%"
                if row[3 + 2 * i] != want_sr or row[4 + 2 * i] != want_pr:
                    bad.append(f"{labels[i]} 报告={row[3 + 2 * i]}/{row[4 + 2 * i]} vs 期望={want_sr}/{want_pr}")
            if bad:
                rep.bad(f"分桶[{b['name']}]", "；".join(bad))
            else:
                rep.ok(f"分桶[{b['name']}]")
        tot_row = find_row(brows, "合计")
        if tot_row is not None:
            bad = [labels[i] for i in range(n_env)
                   if tot_row[3 + 2 * i] != f"{r1(envs[i]['totals']['score_rate'])}%"
                   or tot_row[4 + 2 * i] != f"{r1(envs[i]['totals']['pass_rate'])}%"]
            if bad:
                rep.bad("分桶合计行", f"{bad} 列不符")
            else:
                rep.ok("分桶合计行")

    print(f"\n[verify] {rep.checks} 项检查，未通过 {rep.fails}；{'PASS' if rep.fails == 0 else 'FAIL'}")
    return 0 if rep.fails == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
