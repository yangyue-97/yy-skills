# -*- coding: utf-8 -*-
"""6_render.py — 把 failures + evidence + verdicts 渲染成归因报告 (md × 2) 与明细表 (xlsx)。

verdicts.json 由模型（你）写，结构见 reference/verdicts.example.json：
{
  "conclusions": ["...", "..."],                 # 可选，§0 手写结论（≤5 条，每条带数字）
  "patterns":    [{"name":"...","items":["Q16#3"],"points":9.5,"note":"..."}],
  "actions":     ["...", "..."],                 # 可选，§7 建议
  "items": {"Q02#1#0": {"cat":"参数错误","layer":"L2_wps_doc_js · doc.form",
                         "plain":"人话一句","cause":"要什么→做成了什么","fix":"怎么修",
                         "evidence":"实测X/期望Y+文件名","code":"溯源 file:line（只进 xlsx）",
                         "evidence_level":"L2","falsifier":"若…则推翻"}}
}

字段契约（语言纪律，机检会卡）：plain ≤60 字且无代码/色值；cause ≤80 字；
evidence ≤120 字；fix ≤60 字；代码出处、XML 片段、长考据一律进 code 字段（只进 xlsx）。

产物默认双份 md：`<out-md>` 明细版 + `<out-md 去后缀>_领导版.md` 一页摘要。

没写 verdicts 时也会出表，类别留「待归因」，方便先看数据再补判断。

用法:
    python 6_render.py --failures failures.json [--evidence evidence.json]
        [--verdicts verdicts.json] [--baseline kos_auto_exam_cowork_L2L1_20261013]
        [--out-md 报告.md] [--out-xlsx 明细.xlsx]
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import koslib as K  # noqa: E402

TRACE_BASE = "https://kae-gf.kso.net/a/kso-unified-tracing/trace/detail?traceID={tid}&eds=cowork-es-jaeger-test"


def ev_text(ev, limit=160):
    """把规则级证据压成一行：实测 vs 期望。"""
    if not ev or not ev.get("rules"):
        return ""
    bad = [r for r in ev["rules"] if r.get("ok") is False]
    if not bad:
        bad = ev["rules"][:1]
    parts = []
    for r in bad[:3]:
        path = (r.get("path") or "").replace('"', "'")
        parts.append(f"`{path}` 实测=`{str(r.get('actual'))[:60]}` 期望=`{str(r.get('expected'))[:60]}`")
    s = "；".join(parts)
    head = f"答卷 `{ev.get('answer_file','')}`；规则 {sum(1 for r in ev['rules'] if r.get('ok'))}/{len(ev['rules'])} 条通过。"
    if ev.get("eval") and not ev["eval"].get("agrees_with_judge", True):
        head = f"答卷 `{ev.get('answer_file','')}`；**离线复算 {sum(1 for r in ev['rules'] if r.get('ok'))}/{len(ev['rules'])} 条全过，与机评冲突**。"
    return (head + s)[:limit]


def md_report(d, ev, vd, baseline_stats):
    fails = d["fails"]
    tot = d["totals"]
    hdr = d["header"]
    items = vd.get("items") or {}
    # 证据对齐唯一通道：main 里按 (q,label) 分组配对挂到 f["_ev"]（旧 evmap 全局下标拼法在
    # evidence 与 fails 不同序/不同长时会拿错证据，已删）

    lines = []
    A = lines.append
    title = vd.get("title") or f"{d['round']} 失败子项根因分析"
    A(f"# {title}\n")
    scope = f"　（仅 {'、'.join(d['only_q'])}）" if d.get("only_q") else ""
    A(f"> 试卷 `{d['paper']}`　轮次 `{d['round']}`{scope}　"
      f"得分 **{hdr['score']}/{hdr['full']}**　通过 {hdr['pass']}/{hdr['denom']}　"
      f"失败子项 **{tot['fail']}** 个 / 丢分 **{tot['lost']:g}**\n")

    # §0
    A("## 0. 核心结论\n")
    concl = vd.get("conclusions")
    if concl:
        for i, c in enumerate(concl, 1):
            A(f"{i}. {c}")
        A("")
    else:
        cat = Counter(items.get(f["key"], {}).get("cat", "待归因") for f in fails)
        A("1. 待补：先看 §2 分布，再按 reference/taxonomy.md 给每条定类别。")
        A(f"2. 当前类别分布：{dict(cat)}")
        A("")

    # §1 口径
    A("## 1. 数据与口径\n")
    A(f"- 机评报告：`{Path(d['dir']) / d['round']}` 下 `*/{d['paper']}_Qxx.txt`，读「评测结果」段的 `得分 / 通过 / 子项评分`。")
    ovq = sorted({f["q"] for f in fails if (f.get("rubric") or {}).get("src") == "rubric_override"})
    A(f"- 规则：优先级 生效版 `rubric_overrides`（wps_kos 改判题）> `analysis/data/rubric.json`（含 or_block）"
      f"> scoring_xml_cache；缓存目录 `{d.get('rubric_dir') or '（未找到）'}`"
      + (f"；本轮用**覆盖版规则**的题：{'、'.join(ovq)}" if ovq else "；本轮未命中覆盖版") + "。")
    A("- 答卷：机评报告里的 `文件URL` 下载到本地 bundle，用 `ooxml_eval` + `eval_group` 逐规则复算，得到 `实测 vs 期望`。")
    A("- trace：`trace_id` → Jaeger span list，按 `gen_ai.tool.call.id` 去重，取工具名/入参/返回。")
    A("- 空白 = 该题未判出（不是 0 分），成因见 §2.4。")
    A("")

    # §2 分布
    A("## 2. 失败分布\n")
    A("### 2.1 按类别\n")
    cat_pts, cat_n = defaultdict(float), Counter()
    for f in fails:
        c = items.get(f["key"], {}).get("cat", "待归因")
        cat_n[c] += 1
        cat_pts[c] += f["max"] - f["got"]
    A("| 类别 | 子项 | 丢分 | 占比 |")
    A("| --- | --- | --- | --- |")
    for c in sorted([c for c in cat_n], key=lambda x: -cat_pts[x]):
        A(f"| {c} | {cat_n[c]} | {cat_pts[c]:g} | {cat_pts[c] / max(tot['lost'], 1e-9) * 100:.1f}% |")
    A("")

    A("### 2.2 按题（丢分 Top 12）\n")
    q_pts = defaultdict(float)
    q_n = Counter()
    for f in fails:
        q_pts[f["q"]] += f["max"] - f["got"]
        q_n[f["q"]] += 1
    A("| 题号 | 子项 | 丢分 | 涉及子项 |")
    A("| --- | --- | --- | --- |")
    for q, p in sorted(q_pts.items(), key=lambda kv: -kv[1])[:12]:
        labs = "，".join(f"{f['label']}({f['got']:g}/{f['max']:g})" for f in fails if f["q"] == q)
        A(f"| {q} | {q_n[q]} | {p:g} | {labs} |")
    A("")

    if baseline_stats:
        A("### 2.3 与上一轮的集合关系\n")
        A(baseline_stats)
        A("")

    unj = d.get("unjudged") or []
    A("### 2.4 未判出（空白 ≠ 0 分）\n")
    if unj:
        A("| 题号 | 原因 | 细节 |")
        A("| --- | --- | --- |")
        for u in unj:
            A(f"| {u['q']} | {u['reason']} | {u['detail']} |")
        A(f"\n共 **{len(unj)}** 题没有机评结果，这些题既不计满分也不计得分，比较总分前先看分母。")
    else:
        A("本轮 100 题全部判出。")
    A("")

    # §3 明细（正文只留人话；trace/同族/考据在 xlsx，题号带 trace 链接）
    A("## 3. 失败子项明细\n")
    A("> 「人话结论」给不看代码的人；trace、同族/异通道对照、代码溯源（file:line、XML 片段）都在 xlsx 明细表。\n")
    A("| # | 题号 | 子项 | 分值 | 类别 | 落点 | 人话结论 | 实测 vs 期望 | 修法 |")
    A("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for i, f in enumerate(fails, 1):
        v = items.get(f["key"], {})
        tid = f["trace_id"]
        qcell = f"[{f['q']}]({TRACE_BASE.format(tid=tid)})" if tid else f"{f['q']}"
        txt = f["text"].replace("|", "／")
        evid = v.get("evidence") or ev_text(f.get("_ev")) or ""
        A(f"| {i} | {qcell} | {txt} | {f['max']:g} | {v.get('cat', '待归因')} | "
          f"{v.get('layer', '')} | {(v.get('plain') or '—').replace('|', '／')} | "
          f"{evid.replace('|', '／')} | {(v.get('fix') or '—').replace('|', '／')} |")
    A("")

    # §4 模式
    A("## 4. 系统性模式\n")
    pats = vd.get("patterns") or []
    if pats:
        A("| 模式 | 子项 | 丢分 | 说明 |")
        A("| --- | --- | --- | --- |")
        for p in pats:
            A(f"| {p.get('name','')} | {', '.join(p.get('items', []))} | "
              f"{p.get('points', '')} | {p.get('note','')} |")
    else:
        A("待补：把同错误常量 / 同 API 误用 / 同单位错 的子项聚成模式（看 xlsx 的「失败原因」列）。")
    A("")

    # §5 规则侧
    A("## 5. 规则侧缺陷（不是模型的锅）\n")
    cat_side = [f for f in fails if items.get(f["key"], {}).get("cat") == "评分口径"]
    hard, soft = [], []
    for f in fails:
        e = f.get("_ev")
        if not e or not e.get("eval") or e["eval"].get("agrees_with_judge", True):
            continue
        if f in cat_side:
            continue
        (hard if e["eval"].get("n_fail_rules") == 0 else soft).append(f)
    ruleside = cat_side + hard + soft
    if ruleside:
        A("| 题号 | 子项 | 分值 | 现象 | 可信度 |")
        A("| --- | --- | --- | --- | --- |")
        for f in ruleside:
            e = f.get("_ev")
            note = items.get(f["key"], {}).get("cause") or ev_text(e) or "离线复算与机评冲突"
            if f in cat_side:
                conf = "已判定为口径问题"
            elif f in hard:
                conf = "高：全部规则通过、机评 0 分"
            else:
                ev_ = e["eval"]
                conf = f"中：{ev_.get('logic', 'and')} 组内有 {ev_.get('n_fail_rules')} 条未过"
            A(f"| {f['q']} | {f['label']} | {f['max']:g} | {note.replace('|', '／')} | {conf} |")
        A(f"\n合计 **{sum(f['max'] - f['got'] for f in ruleside):g}** 分。"
          f"「高」的可以先找评测侧确认规则集；「中」的先确认是不是 or/and 口径不同或答卷选错文件，"
          f"再下结论——**两条都不是模型能改回来的，但别把口径差异算成模型缺陷**。")
    else:
        A("本轮未发现规则侧问题。")
    A("")

    # §6 相对上轮
    A("## 6. 与对照轮次的差异\n")
    if baseline_stats:
        A(baseline_stats)
    else:
        same = [f for f in fails if "/" in str(f.get("family", {}).get("same", {}).get("ratio", ""))
                and not f["family"]["same"]["ratio"].startswith("0/")]
        A(f"- 同族轮次里已经拿到的子项（本轮又丢）：{len(same)} 个，"
          f"合计 {sum(f['max'] - f['got'] for f in same):g} 分 —— 这批是**回归**，优先级最高。")
    A("")

    # §7 建议
    A("## 7. 建议\n")
    acts = vd.get("actions") or []
    if acts:
        for i, a in enumerate(acts, 1):
            A(f"{i}. {a}")
    else:
        A("待补：按 §4 模式逐条给「改提示词 / 改工具层 / 改自检」的动作，并标注能收回多少分。")
    A("")

    A("## 附. 数据文件\n")
    A(f"- 失败子项结构化数据：`{Path(d.get('_src','failures.json')).name}`")
    A(f"- 规则级证据：`{Path((ev or {}).get('_src','evidence.json')).name if ev else '（未生成）'}`")
    A("- 生成命令见 skill 的 `scripts/` 目录。")
    return "\n".join(lines) + "\n"


def exec_report(d, vd, md_name: str, xlsx_name: str) -> str:
    """领导版：一页摘要，只回答「丢在哪、为什么、修什么能收回多少分」。

    与明细版同一份数据（failures + verdicts）；conclusions / patterns / actions 由 verdicts 提供。
    """
    fails = d["fails"]
    tot = d["totals"]
    hdr = d["header"]
    items = vd.get("items") or {}
    lines = []
    A = lines.append
    title = vd.get("title") or f"{d['round']} 失败子项根因分析"
    A(f"# {title}（领导版）\n")
    A(f"> 试卷 `{d['paper']}`　轮次 `{d['round']}`　得分 **{hdr['score']}/{hdr['full']}**　"
      f"失败子项 **{tot['fail']}** 个 / 丢 **{tot['lost']:g}** 分。"
      f"逐条明细见 `{md_name}` 与 `{xlsx_name}`。\n")

    A("## 核心结论\n")
    concl = vd.get("conclusions") or []
    for i, c in enumerate(concl[:5], 1):
        A(f"{i}. {c}")
    if not concl:
        A("（待补：3–5 条，每条带数字）")
    A("")

    A("## 丢分按三大类\n")
    A("| 大类 | 子项 | 丢分 | 占丢分 |")
    A("| --- | --- | --- | --- |")
    known = {c for _, cs in K.EXEC_GROUPS for c in cs}
    for gname, cats in K.EXEC_GROUPS:
        xs = [f for f in fails if items.get(f["key"], {}).get("cat") in cats]
        pts = sum(f["max"] - f["got"] for f in xs)
        A(f"| {gname} | {len(xs)} | {pts:g} | {pts / max(tot['lost'], 1e-9) * 100:.0f}% |")
    rest = [f for f in fails if items.get(f["key"], {}).get("cat", "待归因") not in known]
    if rest:
        pts = sum(f["max"] - f["got"] for f in rest)
        A(f"| 待归因 / 证据不足 | {len(rest)} | {pts:g} | {pts / max(tot['lost'], 1e-9) * 100:.0f}% |")
    A("")

    A("## 模式与修法（修什么、能收回多少分）\n")
    pats = vd.get("patterns") or []
    if pats:
        A("| 模式 | 子项数 | 丢分 | 说明 |")
        A("| --- | --- | --- | --- |")
        for p in pats:
            A(f"| {p.get('name', '')} | {len(p.get('items', []))} | {p.get('points', '')} | {p.get('note', '')} |")
    else:
        A("（待补：把同因子的失败聚成模式，标能收回的分数）")
    A("")

    A("## 建议\n")
    acts = vd.get("actions") or []
    if acts:
        for i, t in enumerate(acts, 1):
            A(f"{i}. {t}")
    else:
        A("（待补：按模式逐条给动作，标能收回多少分）")
    A("")

    lv = Counter(items.get(f["key"], {}).get("evidence_level") or "未知" for f in fails)
    firm = lv.get("L1", 0) + lv.get("L2", 0)
    weak = lv.get("L3", 0) + lv.get("L4", 0)
    A("## 结论强度\n")
    A(f"确证（L1/L2）**{firm}** 条 · 较强假设（L3）**{lv.get('L3', 0)}** 条 · "
      f"推测（L4）**{lv.get('L4', 0)}** 条 · 未标 **{lv.get('未知', 0)}** 条。")
    if fails and weak / len(fails) > 0.3:
        A("\n> ⚠ 推测占比 >30%，本轮分析不合格，以上结论只作线索。")
    A("")
    return "\n".join(lines) + "\n"


def xlsx_report(d, vd, out: Path):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    fails = d["fails"]
    items = vd.get("items") or {}
    FONT = "微软雅黑"
    thin = Side(style="thin", color="D9D9D9")
    bd = Border(left=thin, right=thin, top=thin, bottom=thin)

    wb = Workbook()
    ws = wb.active
    ws.title = "失败子项明细"
    head = ["#", "题号", "trace", "子项", "分值", "类别", "同族", "异通道",
            "失败原因", "失败落点", "关键证据", "人话版", "修法", "溯源", "证据级别", "反证条件"]
    ws.append(head)
    for c in range(1, len(head) + 1):
        cell = ws.cell(1, c)
        cell.font = Font(name=FONT, size=10, bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F4E79")
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = bd
    ws.row_dimensions[1].height = 32

    for i, f in enumerate(fails, 1):
        v = items.get(f["key"], {})
        fam = f.get("family", {})
        ws.append([i, f["q"], f["trace_id"], f["text"], f["max"], v.get("cat", "待归因"),
                   fam.get("same", {}).get("ratio", ""), fam.get("channel", {}).get("ratio", ""),
                   v.get("cause", ""), v.get("layer", ""), v.get("evidence", ""),
                   v.get("plain", ""), v.get("fix", ""), v.get("code", ""),
                   v.get("evidence_level", ""), v.get("falsifier", "")])
    last = ws.max_row
    for row in ws.iter_rows(min_row=2, max_row=last, min_col=1, max_col=len(head)):
        for cell in row:
            cell.border = bd
            cell.font = Font(name=FONT, size=9)
            cell.alignment = Alignment(horizontal="left" if cell.column in (4, 9, 10, 11, 12, 13, 14, 16) else "center",
                                       vertical="center", wrap_text=cell.column in (4, 9, 10, 11, 12, 13, 14, 16))
        r = row[0].row
        tid = ws.cell(r, 3).value
        if tid:
            c = ws.cell(r, 3)
            c.hyperlink = TRACE_BASE.format(tid=tid)
            c.font = Font(name=FONT, size=9, color="0563C1", underline="single")
    for col, w in {"A": 5, "B": 7, "C": 34, "D": 58, "E": 6, "F": 10, "G": 7, "H": 8,
                   "I": 60, "J": 26, "K": 70, "L": 34, "M": 40, "N": 50, "O": 9, "P": 50}.items():
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(head))}{last}"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = "1:1"
    wb.save(out)
    return out


def baseline_text(d, ev, baseline: str):
    """与 baseline 轮次比：本轮新增（基线拿到）/ 共同失败（基线也丢）/ 基线未判出。"""
    if not baseline:
        return ""
    fails = d["fails"]
    common, new, unknown = [], [], []
    for f in fails:
        v = f["cross"].get(baseline, "N/A")
        if v in ("N/A", "—"):
            unknown.append(f)
        elif K.passed(v):
            new.append(f)
        else:
            common.append(f)
    pts = lambda xs: sum(f["max"] - f["got"] for f in xs)  # noqa: E731
    lines = ["| 块 | 子项 | 丢分 | 含义 |", "| --- | --- | --- | --- |",
             f"| 两轮共同失败 | {len(common)} | {pts(common):g} | 难项，两轮都没做到 |",
             f"| 本轮新增失败 | {len(new)} | {pts(new):g} | **回归**，基线拿到、本轮丢掉 |",
             f"| 基线未判出 | {len(unknown)} | {pts(unknown):g} | 无法比较 |",
             f"| 合计 | {len(fails)} | {pts(fails):g} | — |", ""]
    if new:
        lines.append("回归里丢分最多的 10 条：\n")
        lines.append(f"| 题号 | 子项 | 分值 | {baseline} |")
        lines.append("| --- | --- | --- | --- |")
        for f in sorted(new, key=lambda x: -(x["max"] - x["got"]))[:10]:
            lines.append(f"| {f['q']} | {f['label']} | {f['max']:g} | {f['cross'].get(baseline)} |")
        lines.append("")
    return "\n".join(lines)


def style_overruns(d, vd):
    """语言纪律软预警：字段超契约长度（>200 的硬卡在 8_verify / verify_claims）。"""
    items = vd.get("items") or {}
    over = []
    for f in d["fails"]:
        v = items.get(f["key"])
        if not v:
            continue
        for fld, cap in (("cause", 80), ("plain", K.LIMIT_PLAIN), ("evidence", 120)):
            if len(v.get(fld) or "") > cap:
                over.append(f"{f['key']}.{fld}={len(v[fld])}字")
    return over


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--failures", required=True)
    ap.add_argument("--evidence", default="")
    ap.add_argument("--verdicts", default="")
    ap.add_argument("--baseline", default="")
    ap.add_argument("--out-md", default="")
    ap.add_argument("--out-xlsx", default="")
    a = ap.parse_args()

    d = K.read_json(Path(a.failures))
    d["_src"] = a.failures
    ev = K.read_json(Path(a.evidence)) if a.evidence else None
    if ev:
        ev["_src"] = a.evidence
    vd = K.read_json(Path(a.verdicts)) if a.verdicts else {}

    K.occ_key(d["fails"])   # koslib 单一来源（2_failures 已写入，这里幂等重算兜底）
    # evidence 顺序与 fails 顺序一致 → 用出现序号对齐
    if ev:
        by = defaultdict(list)
        for e in ev["items"]:
            by[(e["q"], e["label"])].append(e)
        seen = Counter()
        for f in d["fails"]:
            k = (f["q"], f["label"])
            i = seen[k]
            seen[k] += 1
            f["_ev"] = by[k][i] if i < len(by[k]) else None

    base = baseline_text(d, ev, a.baseline)
    tag = d["round"].split("_")[-1]
    md = md_report(d, ev, vd, base)
    if a.out_md:
        md_path = Path(a.out_md)
    else:
        # 缺省落 analysis/out/<轮次全名>/，不再丢在当前目录
        md_path = K.find_root() / "analysis/out" / d["round"] / f"根因分析_{tag}.md"
    md_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.write_text(md, encoding="utf-8")
    xp = Path(a.out_xlsx) if a.out_xlsx else md_path.with_name(f"失败子项明细_{tag}.xlsx")
    xlsx_report(d, vd, xp)
    # 领导版：默认双产物，与明细版同一份数据
    exec_md = exec_report(d, vd, md_path.name, xp.name)
    exec_path = md_path.with_name(md_path.stem + "_领导版.md")
    exec_path.write_text(exec_md, encoding="utf-8")

    miss = sum(1 for f in d["fails"] if f["key"] not in (vd.get("items") or {}))
    print(f"-> {md_path}（{md.count(chr(10))} 行）")
    print(f"-> {exec_path}（领导版，{exec_md.count(chr(10))} 行）")
    print(f"-> {xp}（{len(d['fails'])} 行 × 16 列，新增：修法 / 溯源 / 证据级别 / 反证条件）")
    if miss:
        print(f"⚠ 还有 {miss} 条没写归因（verdicts.items 缺 key），报告里显示「待归因」")
    over = style_overruns(d, vd)
    if over:
        print(f"⚠ 文风预警：{len(over)} 个字段超语言纪律契约（cause≤80 / plain≤60 / evidence≤120 字）："
              f"{'、'.join(over[:5])}{'…' if len(over) > 5 else ''}"
              f"——超 200 的会被 8_verify.py / verify_claims.py 判 FAIL")


if __name__ == "__main__":
    main()
