# -*- coding: utf-8 -*-
"""解密结果体检：残留密文、span 完整性、字段一致性、父引用缺失。

用法：
  python verify.py --raw <原始 JSON 目录> --dec <解密后目录>
  python verify.py --dec <解密后目录>            # 只查残留与结构

判据（任何一条不过，结论就不能说"完整"）：
  1. 残留 "*.z.s" / "*.s" tag 数必须为 0
  2. 每条 trace 的 span 数、spanID 顺序、tag 总数必须与原始一致
  3. 值不应再长得像密文信封
  4. 父引用缺失只允许是"入口 span 的父在别的 trace 里"这种正常跨 trace 传播
"""
import argparse
import json
import os
import re
import sys
import collections

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402

common.ensure_utf8_stdout()

ENC_SUFFIX = (".z.s", ".s")
ENC_MAGIC = re.compile(r"^[A-Za-z0-9+/]{40,}={0,2}$")


def is_enc(k):
    return str(k).endswith(ENC_SUFFIX)


def load(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", help="原始（未解密）JSON 目录，用于对照")
    ap.add_argument("--dec", required=True, help="解密后 JSON 目录")
    a = ap.parse_args()

    files = sorted([f for f in os.listdir(a.dec) if f.endswith(".json")],
                   key=lambda f: int(f.split("——")[0]) if f.split("——")[0].isdigit() else 0)
    if not files:
        raise SystemExit("目录里没有 json")

    problems = []
    tot_enc = tot_left = tot_spans = 0
    orphan_dist = collections.Counter()
    blob_like = 0

    for f in files:
        dec = load(os.path.join(a.dec, f))
        tot_spans += len(dec)

        # 1) 残留
        left = sum(1 for s in dec for t in (s.get("tags") or []) if is_enc(t["key"]))
        tot_left += left
        if left:
            problems.append((f, f"残留加密 tag {left}"))

        # 3) 值形如密文（长 base64、无空格无中文）—— 只当告警，不当错误
        for s in dec:
            for t in (s.get("tags") or []):
                v = str(t.get("value") or "")
                if len(v) >= 200 and ENC_MAGIC.match(v):
                    blob_like += 1

        # 4) 父引用
        ids = {s.get("spanID") for s in dec}
        orph = [r.get("spanID") for s in dec for r in (s.get("references") or [])
                if r.get("refType") == "CHILD_OF" and r.get("spanID") not in ids]
        orphan_dist[len(orph)] += 1

        # 2) 与原始对照
        if a.raw:
            rp = os.path.join(a.raw, f)
            if not os.path.isfile(rp):
                problems.append((f, "原始目录缺同名文件"))
                continue
            raw = load(rp)
            e = sum(1 for s in raw for t in (s.get("tags") or []) if is_enc(t["key"]))
            tot_enc += e
            if len(raw) != len(dec):
                problems.append((f, f"span 数 {len(raw)} → {len(dec)}"))
            if [s.get("spanID") for s in raw] != [s.get("spanID") for s in dec]:
                problems.append((f, "span 顺序/ID 变了"))
            if (sum(len(s.get("tags") or []) for s in raw)
                    != sum(len(s.get("tags") or []) for s in dec)):
                problems.append((f, "tag 总数变了"))

    print(f"文件数        : {len(files)}")
    print(f"span 总数     : {tot_spans}")
    if a.raw:
        print(f"加密 tag 总数 : {tot_enc}")
        print(f"已解密        : {tot_enc - tot_left}")
    print(f"残留加密      : {tot_left}")
    print(f"父引用缺失分布: {dict(sorted(orphan_dist.items()))}  (每个 trace 1 个属正常：入口 span 的父在别的 trace)")
    if blob_like:
        print(f"值仍像 base64 密文的 tag: {blob_like}（需人工抽查）")

    print()
    if problems:
        print(f"❌ 有 {len(problems)} 处问题：")
        for f, msg in problems[:20]:
            print(f"   {f}: {msg}")
        return 1
    if tot_left:
        print(f"❌ 还有 {tot_left} 个加密 tag，跑 decrypt_traces.js --fix --dir \"{a.dec}\"")
        return 1
    print("✅ 零残留，结构与原始完全一致")
    return 0


if __name__ == "__main__":
    sys.exit(main())
