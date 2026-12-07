# -*- coding: utf-8 -*-
"""KOS 自动考试：由统计 JSON 生成汇总报告（第二步：出报告）。

输入：`kos_env_stats.py` 产出的 JSON（也可从 stdin 读）。
输出：Markdown 报告（`--out`，缺省打到 stdout）。

报告结构：
  环境表 / 口径（按数据自动生成） / 一、总览 / 二、逐题胜负 / 三、逐题详情（含胜者+领先）
  / 四、按题目类型对比（需 --buckets） / 五、结论（由数据推导）

用法：
  python kos_env_stats.py --env ... | python kos_env_report.py --buckets analysis/data/buckets_exclusive.json
"""
from __future__ import annotations

import argparse, json, re, sys
from collections import Counter
from pathlib import Path

r1 = lambda x: f"{int(x * 10 + 0.5) / 10:.1f}"          # 四舍五入（半进位）
r2 = lambda x: f"{int(x * 100 + 0.5) / 100:.2f}"
sep = lambda x: f"{int(x + 0.5):,}"
hms = lambda s: f"{int(s // 3600)}h{int(s % 3600 // 60):02d}m{int(s % 60):02d}s"


def table(head: list[str], rows: list[list[str]], aligns: list[str] | None = None) -> list[str]:
    out = ["| " + " | ".join(head) + " |", "|" + "|".join(aligns or ["---"] * len(head)) + "|"]
    out += ["| " + " | ".join(r) + " |" for r in rows]
    return out


def best_of(vals: list[float], higher: bool) -> list[bool]:
    """返回每项是否为并列最优（全相同则都不算）。"""
    if not vals or len(set(vals)) == 1:
        return [False] * len(vals)
    tgt = max(vals) if higher else min(vals)
    return [abs(v - tgt) < 1e-9 for v in vals]


def main() -> int:
    ap = argparse.ArgumentParser(description="KOS 环境对比报告生成器")
    ap.add_argument("stats", nargs="+", help="统计 JSON 路径，可给多个（把多次 kos_env_stats 的结果并成一份报告）；"
                                            "单个 \"-\" 表示从 stdin 读")
    ap.add_argument("--buckets", default=None, help="考察点分桶 JSON（四、按题目类型对比）")
    ap.add_argument("--order", default=None, help="环境顺序，逗号分隔的 label；缺省按总分降序")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()

    docs = []
    for p in a.stats:
        raw = sys.stdin.read() if p == "-" else Path(p).read_text(encoding="utf-8")
        docs.append(json.loads(raw))
    paper = docs[0]["paper"]
    envs = [e for d in docs for e in d["envs"]]
    seen = Counter(e["label"] for e in envs)
    for l, c in seen.items():
        if c > 1:
            print(f"[warn] 环境名重复 {l!r} × {c}，请用不同 --env 名称区分", file=sys.stderr)
    # 合并满分表（同一题在不同 JSON 里取最大，兼容某环境未判出 ?/? 的情况）
    qfull_merged = {}
    for d in docs:
        for q, v in (d.get("question_full") or {}).items():
            qfull_merged[q] = max(qfull_merged.get(q, 0), v or 0)
    doc = {"paper": paper, "full_total": sum(qfull_merged.values()) or docs[0].get("full_total", 0),
           "question_full": qfull_merged, "envs": envs}
    if a.order:
        want = [x.strip() for x in a.order.split(",")]
        envs = sorted(envs, key=lambda e: want.index(e["label"]) if e["label"] in want else 99)
    else:
        envs = sorted(envs, key=lambda e: -e["totals"]["score"])
    labels = [e["label"] for e in envs]
    qs = sorted({q for e in envs for q in e["questions"]}, key=lambda q: int(q[1:]))
    full_total = doc.get("full_total") or sum(v["full"] or 0 for v in envs[0]["questions"].values())
    n_env = len(envs)
    word = {1: "一", 2: "两", 3: "三", 4: "四", 5: "五"}.get(n_env, str(n_env))
    single = n_env < 2          # 单环境：没有「胜者/领先」可言，三、四节相应退化

    def sc(e, q) -> float:      # 该环境该题得分（未判出/缺失按 0）
        return e["questions"].get(q, {}).get("score") or 0.0

    qfull = doc.get("question_full") or {}

    def full(q) -> float:       # 题目满分：优先用统计 JSON 的合并满分表（未判出题由其他环境补全）
        if qfull.get(q):
            return float(qfull[q])
        for e in envs:
            f = e["questions"].get(q, {}).get("full")
            if f:
                return f
        return 0.0

    L: list[str] = []
    L.append(f"# {word}环境对比：" + " / ".join(labels))
    L.append("")
    L.append(f"试卷 **KOS {paper}**（{len(qs)} 题 / 满分 {full_total:g}）。全文列顺序"
             + ("按总分从高到低。" if not a.order else "按指定顺序。")
             + "（由 `kos_env_stats.py` 的统计 JSON 自动生成）")
    L.append("")
    L += table(["环境", "得分", "数据源", "说明"],
               [[f"**{e['label']}**", f"**{e['totals']['score']:.1f}**", f"`{Path(e['dir']).name}`",
                 e.get("note") or ""] for e in envs])
    L.append("")

    # ---------------------------------------------------------------- 口径
    L.append("## 口径（按数据自动生成）")
    L.append("")
    notes: list[str] = []
    for e in envs:
        t, rt = e["totals"], e["runtime"]
        bits = []
        if t["unjudged"]:
            bits.append(f"{len(t['unjudged'])} 题未判出（{'、'.join(t['unjudged'])}，`?/?`）⇒ 这些题满分不计入子项分母")
        if t["missing_report"]:
            bits.append(f"{len(t['missing_report'])} 题无评分报告（{'、'.join(t['missing_report'])}）")
        if bits:
            notes.append(f"**{e['label']} 得分 = {t['score']:.1f}**：子项分母 {t['pass_denom']}；" + "；".join(bits) + "。")
        else:
            notes.append(f"**{e['label']} 得分 = {t['score']:.1f}**：{len(qs)} 题全部判出，子项分母 {t['pass_denom']}，"
                         f"无需口径取舍。")
        if e.get("score_overrides"):
            det = "、".join(f"{q}（实测 {v['raw']:g} 分不采用）" for q, v in e["score_overrides"].items())
            notes.append(f"**{e['label']} 口径覆盖**：{det} —— 得分按 0 计，但满分仍留在卷面。")
        if rt.get("source") is None:
            notes.append(f"**{e['label']} 运行指标缺失**：bundle 内既无 `*_trace_map.tsv` 也无 `trace_logs/`"
                         + (f"，改从 `{Path(e['runtime_dir']).name}` 借取。" if e["runtime_dir"] != e["dir"] else "。"))
        elif rt.get("n", 0) < len(qs):
            notes.append(f"**{e['label']} 运行指标覆盖 {rt['n']}/{len(qs)} 题**"
                         + (f"（缺 trace：{'、'.join(rt['missing_trace'])}）" if rt.get("missing_trace") else "") + "。")
        if rt.get("token_outliers"):
            notes.append(f"**{e['label']} 输入 token 异常题**：{'、'.join(rt['token_outliers'])}"
                         f"（增量法在会话中途上下文重算时重复累加）⇒ 报告用**剔除后 {sep(rt['input_mean_ex_outliers'])}/题**"
                         f"（未剔除为 {sep(rt['input_mean'])}/题），`总 token` 同口径。")
        if e.get("official"):
            o = e["official"]
            same = abs(o["score"] - t["score"]) < 0.05
            notes.append(f"**{e['label']} 官方对账**：`{o['source']}` 记 {o['score']:.1f}"
                         + ("，与复算一致。" if same else f"，与复算 {t['score']:.1f} **不一致**，报告采用复算值。"))
    for i, n in enumerate(notes, 1):
        L.append(f"{i}. {n}")
    L.append(f"{len(notes) + 1}. 运行指标口径（各环境统一）：LLM 轮次 = `agent_turn N` span 数；工具调用 = direct parent 为 "
             f"`agent_turn N` 的 `execute_tool*` span 数（排除 `run_end`；无 trace_map.tsv 按 span 现算时，"
             f"按 `gen_ai.tool.call.id` 去重，与 trace_metrics 同口径）；token = 各轮 `chat` span 的 "
             f"`gen_ai.usage.input_tokens/output_tokens`，输入按增量累加；耗时 = span 墙钟 "
             f"`(max(startTime+duration) − min(startTime))/1e6` 秒。")
    L.append(f"{len(notes) + 2}. 通过率 = 子项通过 / 子项分母；得分率 = 得分 / 满分。"
             + "；".join(f"{e['label']} 运行指标来源 = {e['runtime']['source']}" for e in envs) + "。")
    L.append("")

    # ---------------------------------------------------------------- 一、总览
    def row(name: str, vals: list[float], disp: list[str], higher: bool, note: str = " ※") -> list[str]:
        b = best_of(vals, higher)
        cells = []
        for d, bi in zip(disp, b):
            m = re.match(r"^([\d.]+)(（\d+）)$", d)     # 「19.21（1921）」只加粗数值本身
            cells.append(f"**{m.group(1)}**{m.group(2)}" if (bi and m) else (f"**{d}**" if bi else d))
        win = [e["label"] for e, bi in zip(envs, b) if bi]
        return [name + note, *cells, "、".join(win) if win else "—"]

    zeroed = lambda e, q: q in (e.get("score_overrides") or {})
    L.append("## 一、总览")
    L.append("")
    rt_ok = [e for e in envs if e["runtime"].get("n")]
    rows = [
        row("得分", [e["totals"]["score"] for e in envs],
            [f"{e['totals']['score']:.1f} / {full_total:g}" for e in envs], True, ""),
        row("得分率", [e["totals"]["score_rate"] for e in envs],
            [f"{r2(e['totals']['score_rate'])}%" for e in envs], True, ""),
        row("子项通过", [e["totals"]["pass_rate"] for e in envs],
            [f"{e['totals']['pass']} / {e['totals']['pass_denom']}" for e in envs], True, ""),
        row("通过率", [e["totals"]["pass_rate"] for e in envs],
            [f"{r2(e['totals']['pass_rate'])}%" for e in envs], True, ""),
        row("满分题", [e["totals"]["full_count"] for e in envs],
            [f"{e['totals']['full_count']} 题" for e in envs], True, ""),
        row("零分题", [-e["totals"]["zero_count"] for e in envs],
            [f"{e['totals']['zero_count']} 题" for e in envs], True, ""),
    ]
    if rt_ok:
        rows += [
            row("总耗时", [e["runtime"]["seconds_total"] for e in envs],
                [hms(e["runtime"]["seconds_total"]) if e["runtime"].get("n") else "—" for e in envs], False),
            row("平均耗时 / 题", [e["runtime"]["seconds_mean"] for e in envs],
                [f"{r1(e['runtime']['seconds_mean'])} s" if e["runtime"].get("n") else "—" for e in envs], False),
            row("耗时中位", [e["runtime"]["seconds_median"] for e in envs],
                [f"{r1(e['runtime']['seconds_median'])} s" if e["runtime"].get("n") else "—" for e in envs], False),
            row("耗时 p90", [e["runtime"]["seconds_p90"] for e in envs],
                [f"{r1(e['runtime']['seconds_p90'])} s" if e["runtime"].get("n") else "—" for e in envs], False),
            row("平均工具调用 / 题", [e["runtime"]["tools_mean"] for e in envs],
                [f"{r2(e['runtime']['tools_mean'])}（{int(e['runtime']['tools_total'])}）"
                 if e["runtime"].get("n") else "—" for e in envs], False),
            row("平均 LLM 轮次 / 题", [e["runtime"]["turns_mean"] for e in envs],
                [f"{r2(e['runtime']['turns_mean'])}（{int(e['runtime']['turns_total'])}）"
                 if e["runtime"].get("n") else "—" for e in envs], False),
            row("平均输入 token / 题",
                [(e["runtime"]["input_mean_ex_outliers"] if e["runtime"]["token_outliers"] else e["runtime"]["input_mean"])
                 for e in envs],
                [sep(e["runtime"]["input_mean_ex_outliers"] if e["runtime"]["token_outliers"] else e["runtime"]["input_mean"])
                 if e["runtime"].get("n") else "—" for e in envs], False),
            row("平均输出 token / 题", [e["runtime"]["output_mean"] for e in envs],
                [sep(e["runtime"]["output_mean"]) if e["runtime"].get("n") else "—" for e in envs], False),
            row("总 token / 题",
                [((e["runtime"]["input_mean_ex_outliers"] if e["runtime"]["token_outliers"] else e["runtime"]["input_mean"])
                  + e["runtime"]["output_mean"]) for e in envs],
                [sep(int((e["runtime"]["input_mean_ex_outliers"] if e["runtime"]["token_outliers"]
                          else e["runtime"]["input_mean"]) + 0.5) + int(e["runtime"]["output_mean"] + 0.5))
                 if e["runtime"].get("n") else "—" for e in envs], False),
        ]
    L += table(["指标", *labels, "占优"], rows)
    L.append("")
    L.append("`占优` = 得分类指标取最高、成本类指标取最低；`※` 表示运行指标（来自 trace）。"
             "`子项通过` 一行的加粗按**通过率**判定（分母可能不同）。"
             "各环境运行指标来源：" + "；".join(f"{e['label']} = {e['runtime']['source']}" for e in envs) + "。")
    for e in envs:
        if e["runtime"]["token_outliers"]:
            L.append(f"> {e['label']} 的输入/总 token 已剔除异常题 "
                     f"{'、'.join(e['runtime']['token_outliers'])}（未剔除为 {sep(e['runtime']['input_mean'])}/题）。")
    L.append("")

    # ---------------------------------------------------------------- 二、逐题胜负
    pairs = []
    for i, x in enumerate(envs):
        for y in envs[i + 1:]:
            wx = wy = tie = 0
            nx = ny = 0.0
            for q in qs:
                vx, vy = sc(x, q), sc(y, q)
                if vx > vy: wx += 1; nx += vx - vy
                elif vy > vx: wy += 1; ny += vy - vx
                else: tie += 1
            pairs.append((abs(nx - ny), x, y, wx, nx, wy, ny, tie))
    L.append("## 二、逐题胜负")
    L.append("")
    if not pairs:
        L.append("（只有 1 个环境，无两两对比。）")
        L.append("")
    else:
        L.append("两两比较（**净差** = 胜方净多得分数 − 败方净多得分数；**平** = 该题两环境同分）：")
        L.append("")
        rows = []
        for _, x, y, wx, nx, wy, ny, tie in sorted(pairs, key=lambda p: p[0]):
            xn, yn = x["label"], y["label"]
            bx, by = nx > ny, ny > nx
            rows.append([f"{xn} vs {yn}",
                         (f"**{xn} {wx} 题（+{r1(nx)}）**" if bx else f"{xn} {wx} 题（+{r1(nx)}）"),
                         (f"**{yn} {wy} 题（+{r1(ny)}）**" if by else f"{yn} {wy} 题（+{r1(ny)}）"),
                         str(tie),
                         (f"**{xn if bx else yn} +{r1(abs(nx - ny))}**")])
        L += table(["对比", "前者胜", "后者胜", "平", "净差"], rows)
        L.append("")

    # ---------------------------------------------------------------- 三、逐题详情
    win_cnt, tie_kind, singles = Counter(), Counter(), Counter()
    body = []
    for q in qs:
        v = {e["label"]: sc(e, q) for e in envs}
        mx = max(v.values())
        win = [l for l in labels if abs(v[l] - mx) < 1e-9]
        srt = sorted(v.values(), reverse=True)
        lead = 0.0 if len(win) == n_env else srt[0] - srt[len(win)]
        lab = "平" if len(win) == n_env else " / ".join(win)
        if len(win) == n_env: tie_kind["平"] += 1
        elif len(win) == 1: singles[win[0]] += 1
        else: tie_kind[lab] += 1
        cells = []
        for e in envs:
            t = f"{sc(e, q):.1f}" + (" †" if zeroed(e, q) else "")
            cells.append(t)
        body.append([q, *cells] + ([] if single else [lab, "0" if lead == 0 else f"+{lead:.1f}"]))
        win_cnt[lab] += 1
    L.append(f"## 三、逐题详情（{qs[0]}–{qs[-1]}）")
    L.append("")
    twenty = [q for q in qs if full(q) == max(full(x) for x in qs)]
    rest = [q for q in qs if q not in twenty]
    L.append(f"> **满分**：{'/'.join(twenty)} 共 {len(twenty)} 题为 **{full(twenty[0]):g} 分**，"
             f"其余 {len(rest)} 题为 {full(rest[0]):g} 分（{len(twenty)}×{full(twenty[0]):g} + "
             f"{len(rest)}×{full(rest[0]):g} = {full_total:g}）。")
    if not single:
        L.append(f"> **胜者**：该题各环境中得分最高者（写全名）；**{word}者全同才写「平」**；"
                 f"部分环境同分时把并列的名字都写上。")
        L.append("> **领先**：最高分 − 未并列者中的最高分（全同记 0）。")
    for e in envs:
        if e.get("score_overrides"):
            L.append(f"> **†**：{e['label']} 列 "
                     f"{'、'.join(e['score_overrides'])} 的 `0.0 †` 是按口径覆盖的记分（实测不为 0），满分仍在卷面。")
    L.append("")
    L += table(["题号", *labels] + ([] if single else ["胜者", "领先"]), body)
    if single:
        L.append(f"| **合计** | " + " | ".join(f"**{e['totals']['score']:.1f}**" for e in envs) + " |")
    else:
        L.append(f"| **合计** | " + " | ".join(f"**{e['totals']['score']:.1f}**" for e in envs)
                 + f" | **{envs[0]['label']}**（领先次高 "
                   f"{envs[0]['totals']['score'] - envs[1]['totals']['score']:.1f} 分） | — |")
    L.append("")
    if single:
        e = envs[0]
        L.append(f"**汇总**：{e['label']} 合计 {e['totals']['score']:.1f}/{full_total:g}，"
                 f"满分题 {e['totals']['full_count']}、零分题 {e['totals']['zero_count']}"
                 f"（零分题：" + "、".join(q for q in qs if abs(sc(e, q)) < 1e-9) + "）。")
        L.append("")
    zero_all = [q for q in qs if all(abs(sc(e, q)) < 1e-9 for e in envs)]
    n3 = sum(v for k, v in tie_kind.items() if k != "平" and k.count(" / ") == n_env - 2)
    n2 = sum(v for k, v in tie_kind.items() if k.count(" / ") == 1)
    n_other = sum(v for k, v in tie_kind.items() if k != "平") - n3 - n2
    detail3 = "；".join(f"`{k}` {v} 题" for k, v in tie_kind.most_common() if k != "平" and k.count(" / ") == n_env - 2)
    tail = " + ".join(str(x) for x in ([tie_kind.get("平", 0), n3, n2] + ([n_other] if n_other else [])
                                       + [sum(singles.values())]))
    if not single:
        L.append(f"**胜者分布**（合计 {len(qs)} 题）：**{word}者全同写「平」{tie_kind.get('平', 0)} 题**"
                 f"（含 {len(zero_all)} 题{word}者均 0 分：{'、'.join(zero_all)}）；"
                 f"**三者同分 {n3} 题**" + (f"（其中 {detail3}）" if detail3 else "")
                 + (f"、**其他并列 {n_other} 题**" if n_other else "")
                 + f"；**两者并列 {n2} 题**；**单独最高 {sum(singles.values())} 题** —— "
                 + "、".join(f"{k} {v}" for k, v in singles.most_common())
                 + f"（{tail} = {len(qs)}）。")
        L.append("")

    # ---------------------------------------------------------------- 四、按题目类型对比
    if a.buckets:
        bj = json.loads(Path(a.buckets).read_text(encoding="utf-8"))
        buckets = bj["buckets"] if isinstance(bj, dict) else bj
        L.append("## 四、按题目类型对比")
        L.append("")
        L.append(f"一题一主考察点（互斥分桶，{len(qs)} 题不重不漏）。**加粗 = 该列（指标）下各环境中的最高值**；"
                 f"多个环境并列最高则一并加粗；全相同则都不加粗。")
        L.append("")
        head = ["考察点", "题数", "满分"]
        for l in labels:
            head += [f"{l} 得分率", f"{l} 通过率"]
        rows, tot = [], {l: [0.0, 0, 0] for l in labels}
        for b in buckets:
            ql = [q for q in b["questions"] if q in qs]
            f = sum(full(q) for q in ql)
            cells = [b["name"], str(len(ql)), f"{f:g}"]
            for e in envs:
                s = sum(sc(e, q) for q in ql)
                pn = sum(e["questions"].get(q, {}).get("pass", 0) for q in ql)
                pd = sum(e["questions"].get(q, {}).get("denom", 0) for q in ql)
                cells += [f"{r1(s / f * 100)}%", f"{r1(pn / pd * 100) if pd else 0}%"]
                tot[e["label"]][0] += s; tot[e["label"]][1] += pn; tot[e["label"]][2] += pd
            rows.append(cells)
        total_cells = ["**合计**", str(len(qs)), f"{full_total:g}"]
        for e in envs:
            total_cells += [f"{r1(e['totals']['score_rate'])}%", f"{r1(e['totals']['pass_rate'])}%"]
        rows.append(total_cells)
        # 加粗：每行内、按「同一指标」在各环境之间取最高（并列全加粗、全相同不加粗）
        for r in rows:
            for idxs in ((3, 5, 7, 9), (4, 6, 8, 10)):
                idxs = [i for i in idxs if i < len(r)]
                vals = [float(r[i].strip("*").rstrip("%")) for i in idxs]
                for i, bi in zip(idxs, best_of(vals, True)):
                    if bi:
                        r[i] = f"**{r[i]}**"
        L += table(head, rows)
        L.append("")
        # 每个环境「最有信息量」的强弱桶：跳过各环境全同的桶（如只有 1 题且都满分）
        rate = {b["name"]: {e["label"]: (sum(sc(e, q) for q in b["questions"] if q in qs)
                                        / max(1e-9, sum(full(q) for q in b["questions"] if q in qs)) * 100)
                            for e in envs} for b in buckets}
        info = [n for n, d in rate.items() if len({round(v, 1) for v in d.values()}) > 1] or list(rate)
        stat = []
        for e in envs:
            per_b = [(n, rate[n][e["label"]]) for n in info]
            stat.append((e["label"], max(per_b, key=lambda x: x[1]), min(per_b, key=lambda x: x[1])))
        for l, (bn, bv), (wn, wv) in stat:
            L.append(f"- **{l}**：最强 **{bn}**（{r1(bv)}%），最弱 {wn}（{r1(wv)}%）。")
        L.append("")

    # ---------------------------------------------------------------- 五、结论
    L.append("## 五、结论")
    L.append("")
    n = 0
    num = lambda: f"{n}."  # noqa: E731
    rank = " ＞ ".join(f"{e['label']} {e['totals']['score']:.1f}" for e in envs)
    n += 1; L.append(f"{num()} **排序：{rank}**（得分率 " + " / ".join(f"{r2(e['totals']['score_rate'])}%" for e in envs)
                     + "；满分题 " + " / ".join(str(e["totals"]["full_count"]) for e in envs)
                     + "，零分题 " + " / ".join(str(e["totals"]["zero_count"]) for e in envs) + "）。")
    if pairs:
        close = min(pairs, key=lambda p: p[0])
        pairs_to_show = [("最接近", close)] + ([("最悬殊", max(pairs, key=lambda p: p[0]))] if len(pairs) > 1 else [])
        for tag, p in pairs_to_show:
            _, x, y, wx, nx, wy, ny, tie = p
            top = x if nx > ny else y
            n += 1; L.append(f"{num()} **{tag}的一组**：{x['label']} vs {y['label']} —— 净差 **{r1(p[0])} 分**"
                             f"（{x['label']} {wx} 题 / {y['label']} {wy} 题 / 平 {tie} 题），{top['label']} 领先。")
    singles_txt = "、".join(f"{k} {v}" for k, v in singles.most_common()) or "无"
    n += 1; L.append(f"{num()} **逐题格局**：{word}者全同 {tie_kind.get('平', 0)} 题"
                     f"（其中 {len(zero_all)} 题{word}者均 0 分：{'、'.join(zero_all)}）；单独最高 "
                     f"{sum(singles.values())} 题——{singles_txt}；其余为部分并列。")
    if rt_ok:
        cheap = []
        for name, key in (("总耗时", "seconds_total"), ("平均耗时/题", "seconds_mean"),
                          ("中位耗时", "seconds_median"), ("p90 耗时", "seconds_p90"),
                          ("工具/题", "tools_mean"), ("轮次/题", "turns_mean"),
                          ("输入 token/题", "input_mean"), ("输出 token/题", "output_mean")):
            e = min(rt_ok, key=lambda x: x["runtime"][key])
            cheap.append(f"{name} → {e['label']}")
        n += 1; L.append(f"{num()} **成本最优归属**：" + "；".join(cheap) + "。")
    if a.buckets:
        n += 1; L.append(f"{num()} **能力画像**：" + "；".join(
            f"{l} 最强 {bn}（{r1(bv)}%）、最弱 {wn}（{r1(wv)}%）" for l, (bn, bv), (wn, wv) in stat) + "。")
    L.append("")

    text = "\n".join(L) + "\n"
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
        print(f"已写出 {a.out}（{len(text)} 字节）", file=sys.stderr)
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
