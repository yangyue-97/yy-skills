# -*- coding: utf-8 -*-
"""把 seq_v1 编码的 trace 回填成完整 input.messages（复刻插件的前端重建逻辑）。

背景：ES 里 chat span 不存完整对话，只存引用 ——
    gen_ai.input.message_seq  = ["system:0","sha1:…","asst:tc:call_…","tool:call_…", …]
    gen_ai.storage.message_codec = "seq_v1"
正文分散在 message_defs / tool.result_message_def / 助手输出 / prompt-snip 里，
浏览器插件在展示前会按 id 拼回去。本脚本做同一件事。

三步，与 bundle 里的 pN → pF → pC 一一对应：
    pN  注册表展开：按 (conversation.id, epoch) 建注册表，解析 message_seq 写回 input.messages
    pF  取系统提示词：收集 40 位 hash，GET /prompt-snip（每批 32 个）
    pC  把系统消息插回 input.messages 的 system.index 位置

用法：
    python hydrate.py --in <解密后目录> --out <回填后目录>
    python hydrate.py --in <解密后目录> --out <回填后目录> --only 1 ——

注意：只依赖 JWT，不需要 MFA；原始文件不动，回填结果另存一份。
"""
import argparse
import copy
import json
import os
import re
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402

common.ensure_utf8_stdout()

# ---------------- 常量（与插件一致）----------------
OP = "gen_ai.operation.name"
MSGS = "gen_ai.input.messages"
SEQ = "gen_ai.input.message_seq"
DEFS = "gen_ai.input.message_defs"
CODEC = "gen_ai.storage.message_codec"
INCOMPLETE = "gen_ai.storage.registry_incomplete"
ID_CONFLICT = "gen_ai.storage.registry_id_conflict"
MIXED_CODEC = "gen_ai.storage.registry_mixed_codec"
SYS_HASH = "gen_ai.input.messages.system.hash"
SYS_INDEX = "gen_ai.input.messages.system.index"
SYS_INSTR = "gen_ai.system_instructions"
SYS_INSTR_HASH = "gen_ai.system_instructions.hash"
CHAT = "chat"
SEQ_V1 = "seq_v1"
HEX40 = re.compile(r"^[0-9a-f]{40}$")


# ---------------- tag 读写（与插件同名同语义）----------------
def suffix_strip(k):
    """D6：去掉加密/压缩后缀"""
    if k.endswith(".z.s"):
        return k[:-4]
    if k.endswith(".s") or k.endswith(".z"):
        return k[:-2]
    return k


def is_enc(k):
    """D3：是否仍是加密态"""
    return k.endswith(".z.s") or k.endswith(".s")


def get_exact(tags, key):
    """pd：按原样 key 精确取第一个值"""
    for t in tags or []:
        if t.get("key") == key:
            return t.get("value")
    return None


def get_base(tags, key):
    """D7：按去后缀后的基名取第一个未加密的 value"""
    for t in tags or []:
        if suffix_strip(t.get("key")) == key and not is_enc(t.get("key")):
            return t.get("value")
    return None


def jset(x):
    """pD：稳定 JSON 串，用于判等"""
    return json.dumps(x, ensure_ascii=False, separators=(",", ":"))


def parse_arr(v):
    """pt/ph：只接受 JSON 数组"""
    if v is None or v == "":
        return None
    if not isinstance(v, str):
        return None
    try:
        j = json.loads(v)
        return j if isinstance(j, list) else None
    except Exception:
        return None


def parse_obj(v):
    if not isinstance(v, str) or not v:
        return None
    try:
        j = json.loads(v)
        return j if isinstance(j, dict) and not isinstance(j, list) else None
    except Exception:
        return None


def set_base(tags, key, value):
    """把基名 == key 的 tag 全部删掉，再追加一条明文 tag"""
    return [t for t in (tags or []) if suffix_strip(t.get("key")) != key] + [{"key": key, "value": value}]


def set_bool(tags, key, val):
    """pp：精确同名替换成 "true"/"false" """
    return [t for t in (tags or []) if t.get("key") != key] + [
        {"key": key, "value": "true" if val else "false"}]


def drop(tags, key):
    return [t for t in (tags or []) if t.get("key") != key]


def sys_index(tags):
    """pi：只有 system.hash 是 40 位 hex 且 system.index == 0 时返回 0，否则 None"""
    h = get_exact(tags, SYS_HASH)
    if not isinstance(h, str) or not HEX40.match(h):
        return None
    g = get_exact(tags, SYS_INDEX)
    try:
        i = int(g) if g is not None else 0
    except (TypeError, ValueError):
        return None
    return 0 if i == 0 else None


def expand_blocked(tags):
    """pG：seq 或 defs 本身还是密文时不展开"""
    seq_key = next((t.get("key") for t in (tags or []) if suffix_strip(t.get("key")) == SEQ), None)
    def_key = next((t.get("key") for t in (tags or []) if suffix_strip(t.get("key")) == DEFS), None)
    return bool((seq_key is not None and is_enc(seq_key)) or
                (def_key is not None and is_enc(def_key)))


def register(reg, msg, idx, conflicts):
    """pw：按 id 入册；同 id 不同内容 → 记冲突（先到者胜）"""
    if not isinstance(msg, dict):
        return
    mid = msg.get("id")
    if not isinstance(mid, str) or not mid:
        return
    if mid not in reg:
        reg[mid] = msg
    elif jset(reg[mid]) != jset(msg):
        conflicts.add(idx)


# ---------------- pN：注册表展开 ----------------
def expand_registry(spans):
    if not spans:
        return
    tags0 = lambda s: s.get("tags") or []

    # 老式完整消息 + 新式 seq_v1 混用 → 打标记（插件行为）
    has_seq = any(get_exact(tags0(s), OP) == CHAT and get_exact(tags0(s), CODEC) == SEQ_V1
                  for s in spans)
    has_legacy = any(get_exact(tags0(s), OP) == CHAT
                     and get_exact(tags0(s), CODEC) != SEQ_V1
                     and get_base(tags0(s), MSGS) is not None
                     for s in spans)
    if has_seq and has_legacy:
        spans[0]["tags"] = set_bool(tags0(spans[0]), MIXED_CODEC, True)

    order = sorted(range(len(spans)),
                   key=lambda i: (spans[i].get("startTime") or 0, spans[i].get("spanID") or ""))

    regs = {}
    conflicts = set()

    for idx in order:
        s = spans[idx]
        tags = s.get("tags") or []
        op = get_exact(tags, OP)
        conv = get_exact(tags, "gen_ai.conversation.id")
        if conv is None:
            conv = "__default__"
        try:
            epoch = int(get_exact(tags, "gen_ai.conversation.epoch") or 0)
        except (TypeError, ValueError):
            epoch = 0
        key = (conv, epoch)

        if get_exact(tags, "gen_ai.conversation.baseline") == "true":
            regs[key] = {}
        reg = regs.setdefault(key, {})

        if op == "execute_tool":
            d = parse_obj(get_base(tags, "gen_ai.tool.result_message_def"))
            if d:
                rid = get_exact(tags, "gen_ai.tool.result_message_id")
                if rid:
                    d = dict(d)
                    d["id"] = rid
                register(reg, d, idx, conflicts)
            continue

        if op != CHAT:
            continue

        defs = parse_arr(get_base(tags, DEFS))
        if defs:
            for m in defs:
                register(reg, m, idx, conflicts)

        outs = parse_arr(get_base(tags, "gen_ai.output.messages"))
        if outs:
            for m in outs:
                if not isinstance(m, dict) or m.get("role") != "assistant":
                    continue
                mid = m.get("id")
                if not isinstance(mid, str) or not mid:
                    continue
                g = {"id": mid, "role": "assistant"}
                if "parts" in m:
                    g["parts"] = m["parts"]
                if "name" in m:
                    g["name"] = m["name"]
                register(reg, g, idx, conflicts)

        if get_exact(tags, CODEC) != SEQ_V1 or expand_blocked(tags):
            continue

        raw = get_base(tags, SEQ)
        arr = parse_arr(raw)
        if arr is None:
            if raw is not None and len(str(raw)) > 0:
                s["tags"] = set_bool(s.get("tags") or [], INCOMPLETE, True)
            continue

        sidx = sys_index(tags)
        out, incomplete = [], False
        for i, mid in enumerate(arr):
            if not isinstance(mid, str) or not mid:
                incomplete = True
                continue
            m = reg.get(mid)
            if m is None:
                if i != sidx:      # 系统提示词另行注入，缺它不算不完整
                    incomplete = True
                continue
            out.append(m)

        s["tags"] = set_base(s.get("tags") or [], MSGS, jset(out))
        s["tags"] = set_bool(s["tags"], INCOMPLETE, True) if incomplete else drop(s["tags"], INCOMPLETE)
        s["tags"] = set_bool(s["tags"], ID_CONFLICT, True) if idx in conflicts \
            else drop(s["tags"], ID_CONFLICT)


# ---------------- pF：取系统提示词 ----------------
def snips_of(body):
    """响应可能是 {snips:[…]} 也可能包一层 data"""
    cands = [body]
    if isinstance(body, dict) and isinstance(body.get("data"), dict):
        cands.append(body["data"])
    for c in cands:
        if isinstance(c, dict) and isinstance(c.get("snips"), list):
            return c["snips"]
    return []


def fetch_snips(spans):
    hashes = set()
    for s in spans:
        for k in (SYS_INSTR_HASH, SYS_HASH):
            v = get_exact(s.get("tags") or [], k)
            if isinstance(v, str) and HEX40.match(v):
                hashes.add(v)
    if not hashes:
        return {}

    found, lst = {}, sorted(hashes)
    for i in range(0, len(lst), 32):
        q = urllib.parse.urlencode({"hashes": ",".join(lst[i:i + 32])})
        st, body, _ = common._req(common.API + "/prompt-snip?" + q, timeout=120)
        if st != 200:
            print(f"  [告警] prompt-snip HTTP {st}")
            continue
        try:
            j = json.loads(body)
        except Exception:
            continue
        for sn in snips_of(j):
            if sn.get("hash") and sn.get("text"):
                found[sn["hash"]] = sn["text"]

    miss = [h for h in hashes if h not in found]
    if miss:
        print(f"  [告警] {len(miss)}/{len(hashes)} 个提示词 hash 未取到内容")
    return found


def fill_system_instructions(spans, snips):
    """pF 的后半段：给有 system_instructions.hash 的 span 补 gen_ai.system_instructions"""
    for s in spans:
        tags = s.get("tags") or []
        if get_exact(tags, SYS_INSTR) is not None:
            continue
        h = get_exact(tags, SYS_INSTR_HASH)
        if h is None:
            continue
        text = snips.get(h)
        if not text:
            continue
        try:
            j = json.loads(text)
            val = text if isinstance(j, list) else jset([{"type": "text", "content": text}])
        except Exception:
            val = jset([{"type": "text", "content": text}])
        s["tags"] = set_base(tags, SYS_INSTR, val)


# ---------------- pC：把系统消息插回 ----------------
def inject_system_message(spans, snips):
    if not snips:
        return
    for s in spans:
        tags = s.get("tags") or []
        h = get_exact(tags, SYS_HASH)
        idx = sys_index(tags)
        if h is None or idx is None:
            continue
        text = snips.get(h)
        if not text:
            continue
        try:
            j = json.loads(text)
            sysmsg = j if (isinstance(j, dict) and j.get("role") == "system") else \
                {"role": "system", "content": text}
        except Exception:
            sysmsg = {"role": "system", "content": text}

        cur = parse_arr(get_base(tags, MSGS))
        if not cur:
            continue
        if 0 <= idx < len(cur) and isinstance(cur[idx], dict) \
                and cur[idx].get("role") == "system" and jset(cur[idx]) == jset(sysmsg):
            continue
        new = list(cur)
        new.insert(idx, sysmsg)
        s["tags"] = set_base(tags, MSGS, jset(new))


# ---------------- 汇总 ----------------
def hydrate_file(path):
    spans = json.load(open(path, encoding="utf-8"))
    before = sum(1 for s in spans
                 for t in (s.get("tags") or [])
                 if suffix_strip(t.get("key")) == MSGS and not is_enc(t.get("key")))
    expand_registry(spans)
    snips = fetch_snips(spans)
    fill_system_instructions(spans, snips)
    inject_system_message(spans, snips)
    after = sum(1 for s in spans
                for t in (s.get("tags") or [])
                if suffix_strip(t.get("key")) == MSGS and not is_enc(t.get("key")))
    return spans, before, after


def main():
    ap = argparse.ArgumentParser(description="回填 seq_v1 编码的 trace 输入消息")
    ap.add_argument("--in", dest="indir", required=True, help="解密后的 JSON 目录")
    ap.add_argument("--out", dest="outdir", required=True, help="回填结果输出目录")
    ap.add_argument("--only", help="只处理文件名以该前缀开头的")
    a = ap.parse_args()

    files = [f for f in os.listdir(a.indir) if f.endswith(".json")]
    files.sort(key=lambda f: int(f.split("——")[0]) if f.split("——")[0].isdigit() else 0)
    if a.only:
        files = [f for f in files if f.startswith(a.only)]
    if not files:
        raise SystemExit("没有可处理的 json")

    os.makedirs(a.outdir, exist_ok=True)
    tot_b = tot_a = 0
    for n, f in enumerate(files, 1):
        spans, before, after = hydrate_file(os.path.join(a.indir, f))
        with open(os.path.join(a.outdir, f), "w", encoding="utf-8") as fh:
            json.dump(spans, fh, ensure_ascii=False, indent=2)
        tot_b += before
        tot_a += after
        print(f"[{n}/{len(files)}] {f}  input.messages {before} → {after}")

    print(f"\n完成 {len(files)} 条 | input.messages 合计 {tot_b} → {tot_a}")
    print(f"输出目录: {a.outdir}")
    print("提示：回填只改 input.messages（以及 registry_* 标记），原始 tag 其余不动。")


if __name__ == "__main__":
    main()
