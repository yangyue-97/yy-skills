# -*- coding: utf-8 -*-
"""8_verify.py — 交付前自检（把 SKILL.md 里的「三道自检」变成脚本）。

检查项：
  1. 恒等式：Σ(子项 max-got) == 满分 - 得分
  2. 集合划分：共同失败 + 本轮新增 + 基线未判出 == 失败总数（需 --baseline 与 cross 数据）
  3. 唯一性：Q#label#occ 不重复
  4. 归因覆盖：verdicts.items 覆盖所有失败子项（给了 --verdicts 才查）
  4a. 词表：cat ∈ 9 类、layer 以 6 落点之一开头（类别/落点分两列，禁自造标签）
  4b. 语言纪律：plain 必填 ≤60 字且无代码/色值；cause ≤200 字；模型侧类别必填 fix
  5. 证据覆盖：有规则级证据 / 有 trace 的比例
  6. 报告一致性：md 明细表行数与失败数一致（给了 --md 才查）
  6a. 文风：明细单元格 ≤200 字、无「文件:行号」引用；人话/修法两列禁 2 个以上 hex
      （「实测 vs 期望」列的色值豁免）；领导版 `<报告>_领导版.md` 已生成

用法:
    python 8_verify.py --failures failures.json [--evidence evidence.json]
        [--verdicts verdicts.json] [--baseline <轮次>] [--md 报告.md]
退出码：全 PASS 为 0，有 FAIL 为 1（WARN 不影响退出码）。
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import koslib as K  # noqa: E402

rows: list[tuple[str, str, str]] = []
HEX6 = K.RE_HEX6        # 语言纪律正则单一来源（koslib），范围含 json/xml 引用
SRC_REF = K.RE_SRC_REF


def chk(name: str, ok: bool | None, detail: str) -> None:
    rows.append((name, "PASS" if ok else ("WARN" if ok is None else "FAIL"), detail))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--failures", required=True)
    ap.add_argument("--evidence", default="")
    ap.add_argument("--verdicts", default="")
    ap.add_argument("--baseline", default="")
    ap.add_argument("--md", default="")
    a = ap.parse_args()

    d = K.read_json(Path(a.failures))
    fails, tot, hdr = d["fails"], d["totals"], d["header"]

    # 1 恒等式
    got_lost = round(sum(f["max"] - f["got"] for f in fails), 2)
    expect = round((hdr.get("full") or 0) - (hdr.get("score") or 0), 2)
    chk("恒等式 Σ(max-got)=满分-得分", abs(got_lost - expect) < 0.01,
        f"Σ={got_lost:g}，满分-得分={expect:g}")
    chk("失败数与明细条数一致", tot["fail"] == len(fails), f"totals.fail={tot['fail']}，明细 {len(fails)}")

    # 2 集合划分（用 cross 里本轮对照的那一列）
    if a.baseline and fails and "cross" in fails[0]:
        common = new = unknown = 0
        for f in fails:
            v = f["cross"].get(a.baseline, "N/A")
            if v in ("N/A", "—"):
                unknown += 1
            elif K.passed(v):
                new += 1
            else:
                common += 1
        chk("集合划分相加=总数", common + new + unknown == len(fails),
            f"共同 {common} + 新增 {new} + 未判出 {unknown} = {common + new + unknown}")

    # 3 唯一性（key 由 2_failures 用 koslib.occ_key 写入；旧 enumerate 下标拼法恒真，拦不住串行）
    nokey = [f for f in fails if not f.get("key")]
    if nokey:
        chk("子项 key 唯一", None,
            f"{len(nokey)} 条缺 key 字段（旧版 2_failures 产物）→ 唯一性检查跳过，请重新生成 failures")
    else:
        keys = Counter(f["key"] for f in fails)
        dup = [k for k, n in keys.items() if n > 1]
        chk("子项 key 唯一", not dup, f"重复 {len(dup)} 个" + (f"：{dup[:3]}" if dup else ""))

    # 4 归因覆盖
    if a.verdicts:
        vd = K.read_json(Path(a.verdicts))
        it = vd.get("items") or {}
        fkeys = [f"{f['q']}#{f['label']}" for f in fails]
        miss = [k for k in fkeys
                if not any(j.startswith(f"{k}#") for j in it)]
        chk("归因覆盖", not miss, f"缺 {len(miss)} 条" + (f"：{miss[:5]}" if miss else ""))
        used = {j for j in it if any(j.startswith(f"{k}#") for k in fkeys)}
        cats = Counter(it[k].get("cat", "") for k in used)
        bad = [k for k in used if it[k].get("cat") not in K.CATEGORIES]
        chk("类别取值合法", not bad, f"非法 {len(bad)} 条" + (f"：{bad[:5]}" if bad else "")
            + f"；本轮 {len(used)} 条分布 {dict(cats)}")
        badl = [k for k in used
                if (it[k].get("layer") or "")
                and not any((it[k].get("layer") or "").startswith(x) for x in K.LAYERS)]
        chk("落点取值合法（6 落点）", not badl,
            f"非法 {len(badl)} 条（类别与落点是两列，别混写）" + (f"：{badl[:5]}" if badl else ""))

        # —— 语言纪律（与 SKILL「语言纪律」、verify_claims.py 同一套）——
        nplain = [k for k in used if not (it[k].get("plain") or "").strip()]
        chk("人话结论 plain 必填", not nplain,
            f"缺 {len(nplain)} 条（每条给不看代码的人一句人话）" + (f"：{nplain[:5]}" if nplain else ""))
        lplain = [k for k in used if len((it[k].get("plain") or "")) > K.LIMIT_PLAIN]
        chk(f"人话结论 ≤{K.LIMIT_PLAIN} 字", not lplain,
            f"超长 {len(lplain)} 条" + (f"：{lplain[:5]}" if lplain else ""))
        jplain = [k for k in used if (it[k].get("plain") or "")
                  and (SRC_REF.search(it[k]["plain"]) or len(HEX6.findall(it[k]["plain"])) >= 2)]
        chk("人话结论无代码/色值", not jplain,
            f"混入代码痕迹 {len(jplain)} 条（标识符和 hex 挪 evidence/code）" + (f"：{jplain[:5]}" if jplain else ""))
        lcause = [k for k in used if len((it[k].get("cause") or "")) > K.LIMIT_CAUSE]
        chk(f"失败原因 ≤{K.LIMIT_CAUSE} 字（契约 80）", not lcause,
            f"超长 {len(lcause)} 条（考据挪 code 字段，md 不再展示）" + (f"：{lcause[:5]}" if lcause else ""))
        nfix = [k for k in used if it[k].get("cat") in K.MODEL_CATS and not (it[k].get("fix") or "").strip()]
        chk("模型侧类别必填修法 fix", not nfix,
            f"缺 {len(nfix)} 条（未实现/参数错误/机制不符/位置错/落盘丢失）" + (f"：{nfix[:5]}" if nfix else ""))
        extra = [k for k in it if k not in used]
        chk("无多余归因条目", None if extra else True,
            f"{len(extra)} 条 key 不在本轮失败列表里（复用上轮 verdicts 时正常，不参与统计）："
            f"{extra[:5]}" if extra else "0 条")
        thin = [k for k in used if len((it[k].get("cause") or "")) < 12]
        chk("失败原因够具体（≥12 字）", not thin,
            f"{len(thin)} 条过短，疑似「未正确设置」这类空话" + (f"：{thin[:5]}" if thin else ""))
    else:
        chk("归因覆盖", None, "未给 --verdicts，跳过（此时报告里应是「待归因」）")

    # 5 证据覆盖
    no_tid = [f["q"] for f in fails if not f.get("trace_id")]
    has_trace = len(fails) - len(no_tid)
    if no_tid:
        chk("trace 覆盖", None if len(no_tid) <= max(1, len(fails) // 20) else False,
            f"{has_trace}/{len(fails)}，缺 {len(no_tid)} 题（{','.join(sorted(set(no_tid))[:5])}）"
            f"——报告里这些条目要写「仅机评证据」")
    else:
        chk("trace 覆盖", True, f"{has_trace}/{len(fails)}")
    if a.evidence:
        ev = K.read_json(Path(a.evidence))
        ok_eval = len(ev.get("items") or [])
        no_grp = sum(1 for e in ev.get("items", []) if not e.get("rules"))
        chk("规则级证据覆盖", ok_eval == len(fails),
            f"{ok_eval}/{len(fails)} 有证据，{no_grp} 条无规则组")
    else:
        chk("规则级证据覆盖", None, "未给 --evidence，跳过")

    # 6 报告一致性
    if a.md:
        txt = Path(a.md).read_text(encoding="utf-8")
        m = re.search(r"## 3\. 失败子项明细(.*?)(?=\n## |\Z)", txt, re.S)
        if m:
            body = [ln for ln in m.group(1).splitlines()
                    if ln.startswith("| ") and not ln.startswith("| #") and "---" not in ln]
            chk("报告明细行数", len(body) == len(fails), f"md {len(body)} 行 vs 数据 {len(fails)} 条")
            cells = [c.strip() for ln in body for c in ln.strip().strip("|").split("|")]
            longc = [c[:16] + "…" for c in cells if len(c) > K.LIMIT_MD_CELL]
            chk(f"明细单元格 ≤{K.LIMIT_MD_CELL} 字", not longc,
                f"超长 {len(longc)} 格" + (f"：{longc[:3]}" if longc else ""))
            srcc = [c[:16] + "…" for c in cells if SRC_REF.search(c)]
            chk("明细无源码行号引用", not srcc,
                f"{len(srcc)} 格含 文件:行号（溯源应进 xlsx 溯源列）" + (f"：{srcc[:3]}" if srcc else ""))
            # hex 只卡「人话结论/修法」两列；「实测 vs 期望」列的色值是本职，豁免
            hexc = []
            for ln in body:
                cs = [c.strip() for c in ln.strip().strip("|").split("|")]
                for idx in (6, 8):  # 0 起：第 7 列人话结论、第 9 列修法
                    if idx < len(cs) and len(HEX6.findall(cs[idx])) >= 2:
                        hexc.append(cs[idx][:16] + "…")
            chk("人话/修法列无 2 个以上 hex", not hexc,
                f"{len(hexc)} 格色值连排（写成「标准红/绿/蓝」这类人话）" + (f"：{hexc[:3]}" if hexc else ""))
        else:
            chk("报告明细行数", False, "报告里找不到 §3 明细表")
        chk("报告无「待归因」残留", "待归因" not in txt,
            "仍有待归因" if "待归因" in txt else "已全部填写")
        exec_md = Path(a.md).with_name(Path(a.md).stem + "_领导版.md")
        chk("领导版已生成", exec_md.is_file(),
            str(exec_md.name) if exec_md.is_file()
            else "缺领导版：6_render 现在默认双产物（`<报告>_领导版.md`），重跑 6_render")

    w = max(len(r[0]) for r in rows)
    bad = 0
    print(f"\n{'检查项'.ljust(w)}  结果  说明")
    print("-" * (w + 40))
    for name, st, detail in rows:
        bad += st == "FAIL"
        print(f"{name.ljust(w)}  {st}  {detail}")
    print()
    if bad:
        print(f"× {bad} 项未通过，先修再交付")
        raise SystemExit(1)
    print("√ 自检通过")


if __name__ == "__main__":
    main()
