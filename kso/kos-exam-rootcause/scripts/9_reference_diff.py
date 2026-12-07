# -*- coding: utf-8 -*-
"""9_reference_diff.py — 标答基线：同一套规则，答卷与标答逐条对照。

为什么要有这一步：
    本地求值器（analysis/scripts/ooxml_*）只是**规则路径的近似实现**，不是线上引擎。
    对形状/文本框/域这类结构，它会读空——标答也会读空。只看"答卷实测为空"就断言
    "模型没写"，正是 1020 Q10 误判的根源（真因是 fldChar run 没带 rPr）。

用法：
    python 9_reference_diff.py --failures failures.json --q Q10
    python 9_reference_diff.py --paper <id> --q Q10 --round <轮次> --answer <答卷docx>

输出（每题）：
    规则路径 | 期望 | 答卷实测 | 标答实测 | 判定
判定：
    OK            两边都满足
    ANSWER_ONLY   ✅ 只有答卷不满足 → 可能是模型问题
    BOTH_EMPTY    ⚠ 标答也读空 → 本地读取器偏差，**不要**据此下结论
    REF_EMPTY     ⚠ 标答读空、答卷有值 → 读取路径/规则对齐可疑
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import koslib as K  # noqa: E402

REPO_SCRIPTS = Path(r"E:\repository\kos\analysis\scripts")


def _ve():
    sys.path.insert(0, str(REPO_SCRIPTS))
    import validate_eval as VE  # noqa: E402
    from ooxml_doc import Doc  # noqa: E402
    from ooxml_eval import Evaluator  # noqa: E402
    return VE, Doc, Evaluator


def eval_group(path: Path, group: dict) -> dict:
    VE, Doc, Evaluator = _ve()
    r = VE.eval_group(Evaluator(Doc(path)), group)
    rows = []
    for ir in r["items"]:
        if ir["kind"] == "rule":
            x = ir["res"]
            rows.append({"path": x["path"], "expected": x["expected"],
                         "actual": x["actual"], "ok": x["ok"]})
        else:
            for s in ir["sub"]:
                rows.append({"path": s["path"], "expected": s["expected"],
                             "actual": s["actual"], "ok": s["ok"], "or": True})
    return {"passed": r["passed"], "rows": rows}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--failures", default="", help="2_failures.py 产物")
    ap.add_argument("--q", default="", help="只看某些题")
    ap.add_argument("--round", default="", help="轮次目录名（与 --answer 二选一）")
    ap.add_argument("--paper", default="799294806812524544")
    ap.add_argument("--answer", default="", help="直接指定答卷 docx")
    ap.add_argument("--root", default="")
    a = ap.parse_args()

    root = K.find_root(Path(a.root) if a.root else None)
    qs = [x.strip().upper() for x in a.q.split(",") if x.strip()] if a.q else []
    if not qs:
        raise SystemExit("请用 --q 指定题号")

    ans_map: dict[str, Path] = {}
    if a.failures:
        data = K.read_json(Path(a.failures))
        for f in data["fails"]:
            if qs and f["q"] not in qs:
                continue
            url = (f.get("urls") or [""])[0]
            bundle = Path(a.failures).parent / "bundle"
            cands = list(bundle.glob(f"**/{f['q']}/*.docx"))
            if cands:
                ans_map[f["q"]] = cands[0]
            elif url:
                print(f"⚠ {f['q']} 本地没有答卷，只有 URL: {url}")
    elif a.answer:
        ans_map[qs[0]] = Path(a.answer)

    rj = root / "analysis/data/rubric.json"
    rubric = K.read_json(rj) if rj.is_file() else {}
    engine = root / "analysis/scripts"

    for q in qs:
        ov = K.override_rubric_path(root, a.paper, q)
        groups = (K.load_override_groups(ov, engine) if ov else None) \
            or (rubric.get(q, {}).get("rubric") or {}).get("groups") or []
        src = "rubric_override(生效版)" if ov and groups else "rubric.json"
        ref = root / "wps_kos/exam_questions" / q / "reference"
        refs = [p for p in ref.glob("*.docx") if not p.name.startswith("~$")]
        if not groups or not refs:
            print(f"{q}: 缺规则组或标答（rules={len(groups)}, ref={len(refs)}）")
            continue
        ans = ans_map.get(q)
        print("=" * 96)
        print(f"{q}  标答: {refs[0].name}   答卷: {ans.name if ans else '（缺）'}   规则源={src}")
        for gi, g in enumerate(groups):
            ra = eval_group(refs[0], g)
            print(f"\n[{gi}] {g.get('desc', '')[:70]}  逻辑={g.get('logic')} 满分={g.get('full_score')}")
            if ans is None:
                for r in ra["rows"]:
                    print(f"   - {r['path'].split(')')[-1].strip()[:64]:<66} 标答={r['actual']!r}")
                continue
            rf = eval_group(ans, g)
            for i, r in enumerate(ra["rows"]):
                f = rf["rows"][i] if i < len(rf["rows"]) else {}
                fa, aa = f.get("actual", "?"), r["actual"]
                if r["ok"] and f.get("ok"):
                    tag = "OK"
                elif r["ok"] and not f.get("ok"):
                    tag = "ANSWER_ONLY"
                elif not r["ok"] and not f.get("ok") and not aa and not fa:
                    tag = "BOTH_EMPTY"
                else:
                    tag = "REF_EMPTY"
                print(f"   {tag:<12} {r['path'].split(')')[-1].strip()[:58]:<60} "
                      f"期望={r['expected']} 答卷={fa!r} 标答={aa!r}")

    print("\n提示：BOTH_EMPTY 一律视为「本地读取器偏差」，结论要改用线上评分复核"
          "（评分文件_KS3测试\\评分验证.py <xml或改版URL>）。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
