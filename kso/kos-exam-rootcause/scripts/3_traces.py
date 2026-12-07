# -*- coding: utf-8 -*-
"""3_traces.py — 拉取/解析 trace，产出「模型到底调了什么接口」的证据。

用法:
    python 3_traces.py --failures failures.json --trace-dir traces_L2L1_20261016
    python 3_traces.py --failures failures.json --env test --no-fetch   # 只用本地已有 trace

缺 JWT 时 fetch-trace-cli 会 exit 3；本脚本记为 missing，不中断。
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import koslib as K  # noqa: E402

FETCH_CANDIDATES = [
    Path.home() / ".dsh/skills/fetch-trace-cli/scripts/trace_fetch.py",
    Path.home() / ".cursor/skills/fetch-trace-cli/scripts/trace_fetch.py",
]


def fetcher() -> Path | None:
    return next((p for p in FETCH_CANDIDATES if p.is_file()), None)


def ensure_trace(tid: str, tdir: Path, env: str, allow_fetch: bool) -> Path | None:
    p = tdir / f"{tid}.txt"
    if p.is_file() and p.stat().st_size > 0:
        return p
    if not allow_fetch:
        return None
    fetch_many([tid], tdir, env)
    return p if p.is_file() and p.stat().st_size > 0 else None


def fetch_many(tids: list[str], tdir: Path, env: str) -> None:
    """一次 subprocess 拉多个 trace（trace_fetch.py 的 trace_ids 是 nargs='+'）。"""
    tool = fetcher()
    if tool is None or not tids:
        return
    tdir.mkdir(parents=True, exist_ok=True)
    r = subprocess.run([sys.executable, "-X", "utf8", str(tool), "fetch", *tids,
                        "--env", env, "--out", str(tdir)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        print(f"  ! fetch 批量失败 rc={r.returncode}（缺 JWT 时先 save-jwt）："
              f"{(r.stdout or r.stderr)[-300:]}")


def spans_of(path: Path) -> list[dict]:
    txt = path.read_text(encoding="utf-8", errors="replace").strip()
    if not txt:
        return []
    try:
        data = json.loads(txt)
        if isinstance(data, dict):
            data = data.get("data") or data.get("spans") or []
        return data if isinstance(data, list) else []
    except json.JSONDecodeError:
        return []


def tags_of(span: dict) -> dict:
    return {t.get("key"): t.get("value") for t in (span.get("tags") or []) if isinstance(t, dict)}


def brief(s, n=600) -> str:
    if not isinstance(s, str):
        return ""
    s = s.replace("\\n", "\n").replace("\\r", "")
    s = re.sub(r"\n{2,}", "\n", s)
    return s if len(s) <= n else s[:n] + " …"


def parse_trace(spans: list[dict]) -> dict:
    """按 tool.call.id 去重，抽出工具调用、模型、token。"""
    calls, seen, models, tok_in, tok_out, ttft = [], set(), set(), 0, 0, []
    turns = 0
    for sp in spans:
        tg = tags_of(sp)
        op = sp.get("operationName") or ""
        if op.startswith("title_generation"):   # 标题生成是另一个小模型，别混进归因
            continue
        if tg.get("lingxi.turn"):
            turns = max(turns, int(float(tg["lingxi.turn"])))
        if op.startswith("agent_turn"):
            turns = max(turns, int(op.split()[-1]) if op.split()[-1].isdigit() else turns)
        if tg.get("gen_ai.request.model"):
            models.add(tg["gen_ai.request.model"])
        if op.startswith("chat") and tg.get("gen_ai.usage.input_tokens"):   # 只数 chat，与 trace_metrics 同口径
            tok_in += int(float(tg["gen_ai.usage.input_tokens"]))
        if op.startswith("chat") and tg.get("gen_ai.usage.output_tokens"):
            tok_out += int(float(tg["gen_ai.usage.output_tokens"]))
        if tg.get("gen_ai.client.time_to_first_token"):
            ttft.append(float(tg["gen_ai.client.time_to_first_token"]))
        cid = tg.get("gen_ai.tool.call.id")
        name = tg.get("gen_ai.tool.name")
        if not (cid and name):
            continue
        key = (cid, name)
        if key in seen:
            continue
        seen.add(key)
        raw_in = tg.get("gen_ai.tool.input") or ""
        raw_out = tg.get("gen_ai.tool.output") or ""
        ok, err = True, ""
        try:
            jo = json.loads(raw_out)
            if isinstance(jo, dict):
                ok = jo.get("exit_code", 0) in (0, None) and not jo.get("error")
                err = brief(str(jo.get("error") or jo.get("stderr") or ""), 300)
        except (json.JSONDecodeError, TypeError):
            pass
        calls.append({"tool": name, "call_id": cid, "ok": ok, "err": err,
                      "input": brief(raw_in, 1200), "output": brief(raw_out, 600)})
    counts = {}
    for c in calls:
        counts[c["tool"]] = counts.get(c["tool"], 0) + 1
    return {"models": sorted(models), "turns": turns,
            "tokens_in": tok_in, "tokens_out": tok_out,
            "ttft_avg": round(sum(ttft) / len(ttft), 2) if ttft else None,
            "n_calls": len(calls), "tool_counts": counts, "calls": calls}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--failures", required=True)
    ap.add_argument("--trace-dir", default="")
    ap.add_argument("--env", default="test", choices=["test", "gray"])
    ap.add_argument("--no-fetch", action="store_true")
    ap.add_argument("--out", default="")
    ap.add_argument("--evidence-dir", default="")
    a = ap.parse_args()

    d = K.read_json(Path(a.failures))
    root = K.find_root()
    # AGENTS §9：trace 唯一位置 analysis/traces/<轮次全名>/，禁止散落仓库根
    tdir = Path(a.trace_dir) if a.trace_dir else root / "analysis/traces" / d["round"]
    tdir.mkdir(parents=True, exist_ok=True)

    todo = {}
    for f in d["fails"]:
        if f["trace_id"]:
            todo.setdefault(f["trace_id"], []).append(f["q"])
        else:
            todo.setdefault("", []).append(f["q"])
    print(f"失败子项 {len(d['fails'])}，trace {len([t for t in todo if t])} 个"
          f"，无 trace 的题 {sorted(set(todo.get('', [])))}")

    out = {"round": d["round"], "paper": d["paper"], "env": a.env,
           "trace_dir": str(tdir), "items": []}
    miss = 0
    if not a.no_fetch:
        need = [t for t in todo if t and not (tdir / f"{t}.txt").is_file()]
        if need:
            print(f"  批量拉取 {len(need)} 个 trace（一次 subprocess）…")
            fetch_many(need, tdir, a.env)
    for tid, qs in todo.items():
        if not tid:
            out["items"].append({"trace_id": "", "q": sorted(set(qs)), "status": "no_trace_id"})
            continue
        p = ensure_trace(tid, tdir, a.env, False)
        if p is None:
            miss += 1
            out["items"].append({"trace_id": tid, "q": sorted(set(qs)), "status": "missing"})
            continue
        info = parse_trace(spans_of(p))
        info.update({"trace_id": tid, "q": sorted(set(qs)), "status": "ok",
                     "file": str(p)})
        out["items"].append(info)
        print(f"  {tid[:12]} {','.join(sorted(set(qs)))}　模型 {','.join(info['models']) or '—'}"
              f"　工具调用 {info['n_calls']}")

    outp = Path(a.out) if a.out else tdir / "traces.json"
    K.write_json(outp, out)

    ed = Path(a.evidence_dir) if a.evidence_dir else tdir / "_evidence"
    ed.mkdir(parents=True, exist_ok=True)
    by_q = {}
    for it in out["items"]:
        for q in it["q"]:
            by_q.setdefault(q, []).append(it)
    for q, its in by_q.items():
        lines = [f"### {q} trace 证据\n",
                 "> 口径：工具调用按 call.id 去重；token = 原始累加（仅 chat span）；轮次 = 最大轮号"
                 "（与 metrics 报告的增量法/计数口径不同，不可直接比）\n"]
        for it in its:
            if it["status"] != "ok":
                lines.append(f"- trace `{it['trace_id'] or '无'}`：{it['status']}\n")
                continue
            lines.append(f"- trace `{it['trace_id']}`；模型 {', '.join(it['models'])}；"
                         f"最大轮号 {it['turns']}；工具调用 {it['n_calls']}；"
                         f"输入 {it['tokens_in']} / 输出 {it['tokens_out']} token；"
                         f"TTFT {it['ttft_avg']}s")
            lines.append(f"- 工具分布：{json.dumps(it['tool_counts'], ensure_ascii=False)}")
            for c in it["calls"]:
                flag = "" if c["ok"] else " ⚠失败"
                lines.append(f"\n  - `{c['tool']}`{flag} {('err: ' + c['err']) if c['err'] else ''}"
                             f"\n    ```js\n    {c['input'][:900]}\n    ```")
        (ed / f"{q}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # AGENTS §9 对账文件：每轮必有 _index.json；分批运行时合并 batches，不覆盖历史
    idx_path = tdir / "_index.json"
    prev = {}
    if idx_path.is_file():
        try:
            prev = json.loads(idx_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            prev = {}
    trace_ids = dict(prev.get("trace_ids") or {})
    for f in d["fails"]:
        if f["trace_id"]:
            trace_ids.setdefault(f["q"], f["trace_id"])
    missing = {m["q"]: m for m in (prev.get("missing") or [])}
    for it in out["items"]:
        for q in it["q"]:
            if it["status"] == "ok":
                missing.pop(q, None)
                trace_ids[q] = it["trace_id"]
            elif it["status"] == "no_trace_id":
                missing[q] = {"q": q, "reason": "报告无 trace_id 行（或脏值）"}
            else:
                missing[q] = {"q": q, "reason": "未取到（--no-fetch / 拉取失败 / 缺 JWT）"}
    batches = list(prev.get("batches") or [])
    batches.append({"scope": f"3_traces({a.env}{'，no-fetch' if a.no_fetch else ''})",
                    "count": len(d["fails"])})
    index = {"round": d["round"], "paper": d["paper"], "env": a.env,
             "fetched_at": datetime.now().astimezone().isoformat(timespec="seconds"),
             "trace_ids": dict(sorted(trace_ids.items())),
             "missing": [missing[q] for q in sorted(missing)],
             "batches": batches}
    idx_path.write_text(json.dumps(index, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    print(f"\n-> {outp}")
    print(f"-> {ed}（{len(by_q)} 题证据摘要）")
    print(f"-> {idx_path}（_index.json 对账：{len(trace_ids)} 个 trace，缺 {len(missing)}）")
    if miss:
        hint = ("本轮按 --no-fetch 只用了本地已有 trace" if a.no_fetch else
                "缺 JWT 时先跑 python <fetch-trace-cli>/scripts/trace_fetch.py fetch <tid> "
                "--env gray --jwt \"<JWT>\" --save-jwt")
        print(f"\n⚠ {miss} 个 trace 未取到：{hint}")


if __name__ == "__main__":
    main()
