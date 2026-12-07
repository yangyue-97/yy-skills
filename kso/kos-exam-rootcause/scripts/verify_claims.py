# -*- coding: utf-8 -*-
"""结论体检：校验 verdicts.json 每条结论是否「可跑、可引、可反证」。

用法：
    python scripts/verify_claims.py <verdicts.json>
    python scripts/verify_claims.py <verdicts.json> --cites --code-root <Coding 目录> [--code-root ...]
    python scripts/verify_claims.py <verdicts.json> -j          # 附带 JSON

检查项：
    [闸门1 跑过]  evidence_level 必填且 ∈ {L1,L2,L3,L4}
                  类别=评分口径 → 必须有 L1（服务端复核），否则记「待服务端复核」
                  类别=环境/工具故障 → 必须有 L1 或 L2，否则记「环境致因·待复核」
    [闸门2 出处]  code/cause/evidence 里出现的 `文件名:行号` 是否真实存在
                  （--cites 时扫描 --code-root 下的源码文件名建索引；行号不得越界）
    [闸门3 反证]  falsifier 必填且 ≥ 10 字
    [闸门4 文风]  语言纪律（与 SKILL「语言纪律」、8_verify.py 同一套）：
                  plain 必填、≤60 字、无 文件:行号 / 连排 hex；
                  cause ≤200 字（契约 80：要什么→做成了什么，两拍说完）；
                  evidence ≤200 字（契约 120：实测 X / 期望 Y + 文件名）；
                  模型侧类别（未实现/参数错误/机制不符/位置错/落盘丢失）必填 fix；
                  cat ∈ 9 类、layer 以 6 落点之一开头（禁自造标签）。

退出码：0 全部合格；1 有不合格项（可当 CI 用）。
"""
import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import koslib as K  # noqa: E402

LEVELS = {"L1", "L2", "L3", "L4"}
CITE = K.RE_CITE        # 出处正则单一来源（koslib；与 8_verify 的 SRC_REF 同一体系，含 json/xml、容空格）
SKIP_DIRS = {".git", "node_modules", "__pycache__", "dist", "build"}


def collect_cites(text: str):
    return [(m.group(1), int(m.group(2)), int(m.group(3)) if m.group(3) else None)
            for m in CITE.finditer(text or "")]


def build_index(roots):
    idx = defaultdict(list)
    for root in roots:
        rp = Path(root)
        if not rp.is_dir():
            print(f"[warn] code-root 不存在: {root}", file=sys.stderr)
            continue
        for p in rp.rglob("*"):
            if p.suffix.lower() in (".py", ".cpp", ".h", ".hpp", ".idl", ".js", ".ts", ".json", ".xml"):
                if SKIP_DIRS & set(p.parts):
                    continue
                try:
                    if p.stat().st_size > 8 * 1024 * 1024:
                        continue
                except OSError:
                    continue
                idx[p.name].append(p)
    return idx


def check_cite(idx, name, line, end):
    paths = idx.get(name) or []
    if not paths:
        return f"引用的文件不存在: {name}"
    if len(paths) > 1:
        paths = sorted(paths, key=lambda p: len(str(p)))
    p = paths[0]
    try:
        n = sum(1 for _ in p.open("r", encoding="utf-8", errors="replace"))
    except OSError as e:
        return f"读取失败 {name}: {e}"
    if line > n:
        return f"{name}:{line} 越界（该文件只有 {n} 行）"
    if end and end > n:
        return f"{name}:{line}-{end} 越界（该文件只有 {n} 行）"
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("verdicts")
    ap.add_argument("--cites", action="store_true", help="校验 file:line 引用")
    ap.add_argument("--code-root", action="append", default=[], help="源码根目录，可多次给")
    ap.add_argument("-j", "--json", action="store_true")
    a = ap.parse_args()

    d = json.loads(Path(a.verdicts).read_text(encoding="utf-8"))
    items = d.get("items") or {}
    idx = build_index(a.code_root) if (a.cites and a.code_root) else {}

    # schema 版本：2 = 当前字段契约（plain/cause/fix/evidence/code/level/falsifier）
    schema = d.get("schema")
    if schema is None:
        print("⚠ verdicts 无 schema 标记（旧版文件）：按当前契约校验，建议补 \"schema\": 2")
    elif schema != 2:
        print(f"✗ 不支持的 verdicts schema: {schema!r}（当前=2）——旧结构混用会出假阳，先转换再校验")
        return 1

    problems = defaultdict(list)
    levels = Counter()
    for key, v in items.items():
        lv = (v.get("evidence_level") or "").strip()
        cat = (v.get("cat") or "").strip()
        levels[lv or "(缺失)"] += 1

        if lv not in LEVELS:
            problems[key].append(f"evidence_level 缺失或非法: {lv!r}")
        if len((v.get("falsifier") or "").strip()) < 10:
            problems[key].append("falsifier 缺失或过短（写不出反证条件=没分析）")

        if cat == "评分口径" and lv != "L1":
            problems[key].append("判「评分口径」但无 L1 服务端复核（标答提交评分）")
        if cat == "环境/工具故障" and lv not in ("L1", "L2"):
            problems[key].append("判「环境/工具故障」但无 L1/L2 证据")

        # —— 闸门4 文风（语言纪律，与 8_verify.py 同一套词表/上限）——
        plain = (v.get("plain") or "").strip()
        if not plain:
            problems[key].append("plain 缺失：每条要有一句不看代码也能懂的人话")
        elif len(plain) > K.LIMIT_PLAIN:
            problems[key].append(f"plain {len(plain)} 字超上限（≤{K.LIMIT_PLAIN}）：人话版只留一句")
        elif K.RE_SRC_REF.search(plain) or len(K.RE_HEX6.findall(plain)) >= 2:
            problems[key].append("plain 含代码/色值痕迹：标识符与 hex 不属于人话版（挪 evidence/code）")
        if len(v.get("cause") or "") > K.LIMIT_CAUSE:
            problems[key].append(f"cause {len(v['cause'])} 字超上限：四句式两拍说完，考据挪 code 字段")
        if len(v.get("evidence") or "") > K.LIMIT_EVIDENCE:
            problems[key].append(f"evidence {len(v['evidence'])} 字超上限（≤{K.LIMIT_EVIDENCE}）："
                                 f"实测 X / 期望 Y + 文件名，超出的部分挪 code")
        if cat in K.MODEL_CATS and not (v.get("fix") or "").strip():
            problems[key].append(f"模型侧类别（{cat}）必填 fix：一句话修法")
        if cat and cat not in K.CATEGORIES:
            problems[key].append(f"类别非法: {cat!r}（合法：taxonomy 八档 + 证据不足）")
        layer = (v.get("layer") or "").strip()
        if layer and not any(layer.startswith(x) for x in K.LAYERS):
            problems[key].append(f"落点非法: {layer!r}（须以 {' / '.join(K.LAYERS)} 之一开头）")

        if a.cites and idx:
            blob = " ".join(str(v.get(k) or "") for k in ("code", "cause", "evidence"))
            for name, line, end in collect_cites(blob):
                err = check_cite(idx, name, line, end)
                if err:
                    problems[key].append(err)

    total = len(items)
    ok = total - len(problems)
    print(f"共 {total} 条；合格 {ok}；有问题 {len(problems)}")
    print("证据级别分布:", dict(levels))
    l3l4 = levels.get("L3", 0) + levels.get("L4", 0) + levels.get("(缺失)", 0)
    if total:
        print(f"推测占比（L3+L4+缺失）: {l3l4 / total * 100:.1f}%"
              + ("  ⚠ >30%，这轮分析不合格" if l3l4 / total > 0.3 else ""))
    if not (a.cites and a.code_root):
        print("（闸门2 出处核对未跑：需要 --cites --code-root <源码目录>，本结果不含引用核对）")

    for key, errs in sorted(problems.items()):
        print(f"\n{key}")
        for e in errs:
            print(f"   ! {e}")

    if a.json:
        print(json.dumps({"total": total, "ok": ok, "levels": dict(levels),
                          "problems": problems}, ensure_ascii=False, indent=1))
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
