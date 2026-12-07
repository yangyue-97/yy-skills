# -*- coding: utf-8 -*-
"""4_answers.py — 把机评报告里的「文件URL」下成可离线求值的答卷包。

布局：<out>/exam_questions/<Qxx>/<原名>_答卷.<ext>；文件名来自 rubric 的 file_name
（多文件按扩展名配对），配不上的落成 _未命名_N_答卷.<ext>。
并发下载（默认 8 线程），已存在的文件跳过，所以可以放心重跑。

用法:
    python 4_answers.py --failures failures.json --out out/bundle_<round>
    python 4_answers.py --failures failures.json --out out/bundle --all-questions   # 连没失败的题一起下
"""
from __future__ import annotations

import argparse
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import koslib as K  # noqa: E402

BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def safe_name(s: str) -> str:
    """Windows 非法字符换成下划线，去尾部空格/点。"""
    return BAD.sub("_", s).strip().rstrip(". ")[:120] or "答卷"


def fetch(url: str, dest: Path, retries: int = 2) -> int:
    last = None
    for i in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=90) as r:
                data = r.read()
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            return len(data)
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as e:
            last = e
            time.sleep(1.5 * (i + 1))
    raise last  # type: ignore[misc]


def plan(d: dict, rdir: Path | None, all_q: bool) -> list[tuple[str, str, Path]]:
    """算出 (题号, url, 相对路径) 清单，不下载。"""
    root = K.find_root()
    rj = root / "analysis/data/rubric.json"
    fb = K.read_json(rj) if rj.is_file() else {}
    engine = root / "analysis/scripts"

    urls_by_q: dict[str, list[str]] = {}
    for f in d["fails"]:
        got = urls_by_q.setdefault(f["q"], [])
        for u in f["urls"]:            # 同题多个失败子项会重复带同一批 URL，去重保序
            if u not in got:
                got.append(u)

    if all_q:
        rep_dir = Path(d.get("report_dir") or "")
        if not rep_dir.is_dir():
            raise SystemExit(f"缺 report_dir，无法 --all-questions：{rep_dir}")
        for q in K.qids_of(rep_dir, d["paper"]):
            if urls_by_q.get(q):
                continue
            p = rep_dir / f"{d['paper']}_{q}.txt"
            if p.is_file():
                urls_by_q[q] = K.parse_report(p)["urls"]

    tasks = []
    for q, urls in sorted(urls_by_q.items()):
        ov = K.override_rubric_path(root, d["paper"], q)
        groups = K.load_groups(rdir, q, fb, override=ov, engine_dir=engine)
        names = []
        for g in groups:
            fn = g.get("file_name") or ""
            if fn and fn not in names:
                names.append(fn)
        used, unnamed = set(), 0
        for u in urls:
            ext = Path(u.split("?")[0]).suffix.lower() or ".docx"
            cand = [n for n in names if Path(n).suffix.lower() == ext and n not in used]
            if len(cand) == 1:
                used.add(cand[0])
                rel = Path(safe_name(Path(cand[0]).stem) + "_答卷" + Path(cand[0]).suffix)
            else:
                unnamed += 1
                rel = Path(f"_未命名_{unnamed}_答卷{ext}")
            tasks.append((q, u, rel))
    return tasks


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--failures", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--all-questions", action="store_true",
                    help="不看 failures，按报告里所有题下载")
    a = ap.parse_args()

    d = K.read_json(Path(a.failures))
    rdir = Path(d.get("rubric_dir") or "") if d.get("rubric_dir") else None
    out = Path(a.out) / "exam_questions"
    tasks = plan(d, rdir, a.all_questions)

    print(f"待下载 {len(tasks)} 个文件 / {len({t[0] for t in tasks})} 题（{a.workers} 线程）")
    ok = dup = 0
    missing = []
    todo = []
    for q, u, rel in tasks:
        dest = out / q / rel
        if dest.is_file() and dest.stat().st_size > 0:
            dup += 1
        else:
            todo.append((q, u, dest))

    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        futs = {ex.submit(fetch, u, dest): (q, u) for q, u, dest in todo}
        for fu in as_completed(futs):
            q, u = futs[fu]
            try:
                fu.result()
                ok += 1
            except Exception as e:  # noqa: BLE001
                missing.append((q, u, str(e)[:80]))

    print(f"完成：新增 {ok}，已存在 {dup}，失败 {len(missing)}")
    if missing:
        print("失败清单（多半是 gitee 403 / 文件已删；缺失的题只能做报告层归因）：")
        for q, u, e in sorted(missing)[:10]:
            print(f"  {q} {u.split('/')[-1]}  {e}")
    print(f"-> {out}")


if __name__ == "__main__":
    main()
