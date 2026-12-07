# -*- coding: utf-8 -*-
"""校验四环境报告：逐题详情表（100 行 × 分数/胜者/领先）、胜者分布、合计、总览、分类表加粗规则。"""
import pathlib, re, sys

ROOT = pathlib.Path(r"E:\repository\kos")
P = "799294806812524544"
QS = [f"Q{i:02d}" for i in range(1, 101)]
RE = re.compile(r"得分:\s*([\d.]+|\?)/([\d.]+|\?)\s+通过:\s*(\d+)/(\d+)")
DIRS = {"jsapi": ROOT / "kos-result/res-jsapi-20260922",
        "layer": ROOT / "kos_auto_exam_cowork_L2L1all_20261010/kos_exam_cowork",
        "cowork": ROOT / "kos-result/res-cowork-20260921",
        "docx": ROOT / "kos-result/res-docx-resave-20260923"}
NAME = {"jsapi": "纯 jsapi", "layer": "分层 cowork", "cowork": "线上 cowork", "docx": "docx 另存后"}
ORDER = ("jsapi", "layer", "cowork", "docx")

def load(d):
    o = {}
    for q in QS:
        m = RE.search((d / "report" / P / f"{P}_{q}.txt").read_text(encoding="utf-8", errors="replace"))
        o[q] = (0.0 if m.group(1) == "?" else float(m.group(1)),
                None if m.group(2) == "?" else float(m.group(2)), int(m.group(3)), int(m.group(4)))
    return o

S = {e: load(d) for e, d in DIRS.items()}
S["docx"]["Q08"] = (0.0, 4.0, 0, 2)
S["docx"]["Q40"] = (0.0, 4.0, 0, 1)
SC = {e: {q: S[e][q][0] for q in QS} for e in ORDER}
MD_PATH = (pathlib.Path(sys.argv[1]) if len(sys.argv) > 1
           else ROOT / "analysis/out/Docx另存轮_vs_线上Cowork_对比报告_20260923.md")
MD = MD_PATH.read_text(encoding="utf-8")
print(f"校验对象：{MD_PATH}")
r1 = lambda x: f"{int(x * 10 + 0.5) / 10:.1f}"

# ---------------------------------------------------------------- 三、逐题详情
ROW = re.compile(r"^\|\s*(Q\d{2,3})\s*\|" + r"\s*([\d.]+)(?:\s*†)?\s*\|" * 4
                 + r"\s*([^|]+?)\s*\|\s*([0+][\d.]*)\s*\|\s*$")
rows, tally = {}, {}
for line in MD.splitlines():
    m = ROW.match(line)
    if m:
        rows[m.group(1)] = tuple(float(m.group(i)) for i in (2, 3, 4, 5)) + (m.group(6), m.group(7))
print(f"解析到 {len(rows)} 行详情（应 100）")
bad = 0
for q in QS:
    if q not in rows:
        print(f"  ✗ {q} 缺行"); bad += 1; continue
    got = rows[q]
    exp_sc = tuple(SC[e][q] for e in ORDER)
    if got[:4] != exp_sc:
        print(f"  ✗ {q} 分数不符：报告 {got[:4]} vs 一手 {exp_sc}"); bad += 1
    v = {e: SC[e][q] for e in ORDER}
    mx = max(v.values()); win = [e for e in ORDER if abs(v[e] - mx) < 1e-9]
    srt = sorted(v.values(), reverse=True)
    exp_lead = 0.0 if len(win) == 4 else srt[0] - srt[len(win)]
    exp_win = "平" if len(win) == 4 else " / ".join(NAME[e] for e in win)
    if got[4] != exp_win:
        print(f"  ✗ {q} 胜者不符：报告 {got[4]!r} vs 应为 {exp_win!r}"); bad += 1
    if abs((float(got[5]) if got[5] != "0" else 0.0) - exp_lead) > 1e-9:
        print(f"  ✗ {q} 领先不符：报告 {got[5]} vs 应为 {exp_lead:.1f}"); bad += 1
    tally[exp_win] = tally.get(exp_win, 0) + 1
print(f"  → 100 行逐格（4 个分数 / 胜者 / 领先）：{'全部一致 ✓' if bad == 0 else f'{bad} 处不一致 ✗'}")

# 合计行 + 分布行
sums = {e: sum(SC[e].values()) for e in ORDER}
m = re.search(r"\|\s*\*\*合计\*\*\s*\|" + r"\s*\*\*([\d.]+)\*\*\s*\|" * 4, MD)
exp = tuple(f"{sums[e]:.1f}" for e in ORDER)
print(f"  {'✓' if m and m.groups() == exp else '✗'} 详情合计行：{m.groups() if m else '未找到'} vs 一手 {exp}")
pk3 = [k for k in tally if k.count(" / ") == 2]
pk2 = [k for k in tally if k.count(" / ") == 1]
zero4 = [q for q in QS if all(SC[e][q] == 0 for e in ORDER)]
n3, n2 = sum(tally[k] for k in pk3), sum(tally[k] for k in pk2)
m = re.search(r"四者全同写「平」(\d+) 题\*\*（含 (\d+) 题四者均 0 分：([^）]+)）；\*\*三者同分 (\d+) 题\*\*（其中 [^）]+）；"
              r"\*\*两者并列 (\d+) 题\*\*；\*\*单独最高 (\d+) 题\*\* —— 纯 jsapi (\d+)、分层 cowork (\d+)、"
              r"docx 另存后 (\d+)、线上 cowork (\d+)", MD)
got = tuple(int(x) for x in m.groups()[:2]) + (m.group(3),) + tuple(int(x) for x in m.groups()[3:]) if m else None
want = (tally.get("平", 0), len(zero4), "、".join(zero4), n3, n2,
        tally.get(NAME["jsapi"], 0) + tally.get(NAME["layer"], 0) + tally.get(NAME["cowork"], 0) + tally.get(NAME["docx"], 0),
        tally.get(NAME["jsapi"], 0), tally.get(NAME["layer"], 0), tally.get(NAME["docx"], 0),
        tally.get(NAME["cowork"], 0))
print(f"  {'✓' if got == want else '✗'} 胜者分布行：报告 {got}")
print(f"     实算 平 {want[0]}（均 0 分 {want[1]} 题 {want[2]}）｜三同分 {want[3]}｜两并列 {want[4]}｜"
      f"单独 {want[5]}（jsapi {want[6]}、layer {want[7]}、docx {want[8]}、cowork {want[9]}）")

# ---------------------------------------------------------------- 一、总览
for pat, want_s, tag in (
        (r"\| 得分 \| \*\*([\d.]+) / 768\*\* \| ([\d.]+) / 768 \| ([\d.]+) / 768 \| ([\d.]+) / 768", "558.0|555.0|524.0|490.5", "得分"),
        (r"\| 子项通过 \| (\d+) / (\d+) \| \*\*(\d+) / (\d+)\*\* \| (\d+) / (\d+) \| (\d+) / (\d+)", "315|409|316|407|301|407|275|409", "子项"),
        (r"\| 满分题 \| \*\*(\d+) 题\*\* \| (\d+) 题 \| (\d+) 题 \| (\d+) 题", "51|46|44|38", "满分题"),
        (r"\| 零分题 \| \*\*(\d+) 题\*\* \| (\d+) 题 \| (\d+) 题 \| (\d+) 题", "12|16|20|24", "零分题"),
        (r"\| 平均工具调用 / 题 ※ \| \*\*([\d.]+)\*\*（(\d+)） \| ([\d.]+)（(\d+)） \| ([\d.]+)（(\d+)） \| ([\d.]+)（(\d+)）",
         "19.21|1921|24.51|2451|21.41|2141|21.71|2171", "工具/题"),
        (r"\| 平均 LLM 轮次 / 题 ※ \| \*\*([\d.]+)\*\*（(\d+)） \| ([\d.]+)（(\d+)） \| ([\d.]+)（(\d+)） \| ([\d.]+)（(\d+)）",
         "19.81|1981|25.47|2547|22.14|2214|22.67|2267", "轮次/题")):
    m = re.search(pat, MD)
    ok = m and "|".join(m.groups()) == want_s
    print(f"  {'✓' if ok else '✗'} 总览 {tag}：{m.groups() if m else '未找到'}（应 {want_s.replace('|', '/')}）")

# token 三行（总 = 输入均 + 输出均，四环境同一算法；分层输入剔 Q15/Q28）
L_IN, L_OUT = 8656102, 2816529
TIN = {"jsapi": 8592135 / 100, "layer": L_IN / 98, "cowork": 10035411 / 100, "docx": 9907683 / 100}
TOUT = {"jsapi": 2278223 / 100, "layer": L_OUT / 100, "cowork": 2572937 / 100, "docx": 2798791 / 100}
for tag, fn in (("平均输入 token / 题", lambda e: f"{TIN[e]:,.0f}"),
                ("平均输出 token / 题", lambda e: f"{TOUT[e]:,.0f}"),
                # 总 token/题 = 上两行「显示值」相加（保证表内可加），非精确和的四舍五入
                ("总 token / 题", lambda e: f"{int(TIN[e] + 0.5) + int(TOUT[e] + 0.5):,}")):
    cells = [fn(e) for e in ORDER]
    m = re.search(r"\| " + tag + r" ※ \| \*{0,2}([\d,]+)\*{0,2}(?:（口径 6）)? \|" +
                  r" \*{0,2}([\d,]+)\*{0,2}(?:（口径 6）)? \| \*{0,2}([\d,]+)\*{0,2}(?:（口径 6）)? \|" +
                  r" \*{0,2}([\d,]+)\*{0,2}(?:（口径 6）)? \|", MD)
    got = m.groups() if m else None
    print(f"  {'✓' if got == tuple(cells) else '✗'} 总览 {tag}：{got}（应 {cells}）")

# ---------------------------------------------------------------- 二、两两胜负
print("  两两胜负：")
for i, a in enumerate(ORDER):
    for b in ORDER[i + 1:]:
        wa = wb = tie = 0; na = nb = 0.0
        for q in QS:
            va, vb = SC[a][q], SC[b][q]
            if va > vb: wa += 1; na += va - vb
            elif vb > va: wb += 1; nb += vb - va
            else: tie += 1
        m = re.search(r"\| " + re.escape(f"{NAME[a]} vs {NAME[b]}") +
                      r" \| \*{0,2}" + re.escape(NAME[a]) + r" (\d+) 题（\+([\d.]+)）\*{0,2} \| \*{0,2}" +
                      re.escape(NAME[b]) + r" (\d+) 题（\+([\d.]+)）\*{0,2} \| (\d+) \| \*{0,2}" +
                      re.escape(NAME[a] if na > nb else NAME[b]) + r" \*{0,2}\+([\d.]+)", MD)
        ok = m and tuple(m.groups()) == (str(wa), f"{na:.1f}", str(wb), f"{nb:.1f}", str(tie),
                                         f"{abs(na - nb):.1f}")
        print(f"    {'✓' if ok else '✗'} {NAME[a]} vs {NAME[b]}：{m.groups() if m else '未找到'} "
              f"vs 实算 ({wa}, +{na:.1f}, {wb}, +{nb:.1f}, {tie}, +{abs(na - nb):.1f})")

# ---------------------------------------------------------------- 四、分类表
sec4 = MD[MD.index("## 四、"):MD.index("## 五、")]
bad4 = nrow = 0
for line in sec4.splitlines():
    if not line.startswith("|") or "---" in line or "考察点" in line:
        continue
    cells = [c.strip() for c in line.strip().strip("|").split("|")]
    if len(cells) != 11:
        continue
    nrow += 1
    name = cells[0].strip("*")
    for grp_idx, idxs in (("得分率", (3, 5, 7, 9)), ("通过率", (4, 6, 8, 10))):
        grp = [(float(cells[i].strip("*").rstrip("%")), cells[i].startswith("**")) for i in idxs]
        mx = max(v for v, _ in grp)
        allsame = len({v for v, _ in grp}) == 1
        for v, b in grp:
            if b != ((v == mx) and not allsame):
                bad4 += 1
                print(f"  ✗ 分类表「{name}」{grp_idx} {v}% 加粗={b}，应为 {(v == mx) and not allsame}（最高 {mx}%）")
print(f"  {'✓' if bad4 == 0 else '✗'} 分类表加粗规则：{nrow} 行 × 2 指标组 × 4 环境，"
      f"{'全部与「加粗=最高值」一致' if bad4 == 0 else f'{bad4} 处不符'}")

# 分类表数值：每个分桶的 得分率/通过率 逐格与一手数据比对
BUCKETS = {
    "域/目录/题注/自动更新": "Q01,Q15,Q23,Q26,Q65,Q93",
    "邮件合并与数据源": "Q08,Q14,Q34,Q74",
    "表格": "Q02,Q06,Q12,Q27,Q32,Q37,Q52,Q54,Q57,Q58,Q62,Q82,Q83,Q88",
    "图片/形状/艺术字/文本框/图表": "Q03,Q07,Q09,Q10,Q11,Q18,Q22,Q24,Q30,Q38,Q39,Q48,Q68,Q78,Q79,Q81,Q90,Q91",
    "页面设置/分节/分栏/边框": "Q20,Q31,Q51,Q61,Q63,Q75,Q77,Q89,Q94,Q95,Q98,Q100",
    "页眉页脚与页码": "Q29,Q40,Q41,Q49,Q84,Q86",
    "样式与主题": "Q33,Q60,Q66,Q70,Q71,Q99",
    "编号与项目符号": "Q45,Q46",
    "字符与段落格式": "Q04,Q05,Q13,Q17,Q19,Q21,Q36,Q42,Q43,Q47,Q50,Q55,Q56,Q59,Q72,Q76,Q80,Q85,Q92,Q96",
    "查找替换/格式刷/文本处理": "Q16,Q25,Q44,Q67,Q73,Q97",
    "批注/修订/链接/脚注尾注": "Q28,Q35,Q53,Q64,Q69",
    "文档属性与输出": "Q87",
}
bad5 = 0
for line in sec4.splitlines():
    if not line.startswith("|") or "---" in line or "考察点" in line:
        continue
    cells = [c.strip() for c in line.strip().strip("|").split("|")]
    if len(cells) != 11:
        continue
    name = cells[0].strip("*")
    ql = QS if name == "合计" else BUCKETS.get(name, "").split(",")
    exp = []
    FULLQ = {q: next(S[e][q][1] for e in ORDER if S[e][q][1] is not None) for q in QS}
    for e in ORDER:
        f = sum(FULLQ[q] for q in ql)
        sc = sum(S[e][q][0] for q in ql)
        pn = sum(S[e][q][2] for q in ql); pd = sum(S[e][q][3] for q in ql)
        exp += [f"{r1(sc / f * 100)}%", f"{r1(pn / pd * 100)}%"]
    got = [cells[i].strip("*") for i in (3, 4, 5, 6, 7, 8, 9, 10)]
    if got != exp:
        bad5 += 1
        print(f"  ✗ 分类表「{name}」数值不符：报告 {got} vs 实算 {exp}")
print(f"  {'✓' if bad5 == 0 else '✗'} 分类表数值：13 行 × 4 环境 × 2 指标，"
      f"{'全部与一手数据一致' if bad5 == 0 else f'{bad5} 行不符'}")
