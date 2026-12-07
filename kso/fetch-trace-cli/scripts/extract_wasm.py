# -*- coding: utf-8 -*-
"""从 kae-gf 的前端插件 bundle 里重新抽取 utosec 的 wasm 与 wasm-bindgen import 表。

插件：kso-unified-tracing（作者 liyachuan），前端 bundle 约 2 MB，
里面以 base64 data-URL 内联了一个 802 KB 的 wasm，负责全部解密。
本 skill 的 scripts/utosec.wasm + wasm_imports.js 就是这么来的。

什么时候需要重跑：
  - 插件升级、解密逻辑变化，导致 probe/decrypt 报错
  - 换了环境（服务端地址或插件版本不同）

用法：
  python extract_wasm.py                    # 下载并使用默认地址
  python extract_wasm.py --module path/to/module.js   # 用本地已下载的 bundle
  python extract_wasm.py --check            # 只校验当前 wasm 能否实例化
"""
import argparse
import base64
import json
import os
import re
import subprocess
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402

common.ensure_utf8_stdout()

HERE = os.path.dirname(os.path.abspath(__file__))
WASM_OUT = os.path.join(HERE, "utosec.wasm")
IMPORT_OUT = os.path.join(HERE, "wasm_imports.js")
PLUGIN_PATH = "/public/plugins/kso-unified-tracing/module.js"
BG_KEY = "./unified_tracing_bg.js"


def download(url):
    for auth in (True, False):
        try:
            r = urllib.request.Request(url)
            if auth:
                r.add_header("Cookie", "kso_jwt_token=" + common.cookie())
            r.add_header("User-Agent", "Mozilla/5.0")
            with urllib.request.urlopen(r, timeout=180, context=common.CTX) as resp:
                body = resp.read()
                enc = (resp.headers.get("Content-Encoding") or "").lower()
                if "gzip" in enc:
                    import gzip
                    body = gzip.decompress(body)
            if len(body) > 10000:
                return body.decode("utf-8", "replace")
        except Exception as e:
            last = e
    raise RuntimeError(f"下载插件 bundle 失败: {last}")


def find_wasm(text):
    """找最长的 base64 串，解出来校验 wasm 魔数。"""
    best = None
    for m in re.finditer(r"[A-Za-z0-9+/]{50000,}={0,2}", text):
        s = m.group(0)
        try:
            raw = base64.b64decode(s + "=" * (-len(s) % 4))
        except Exception:
            continue
        if raw[:4] == b"\x00asm":
            if best is None or len(raw) > len(best[1]):
                best = (s, raw, m.start())
    if not best:
        raise RuntimeError("在 bundle 里没找到 wasm base64（插件可能改版，需人工排查）")
    return best[1], best[0], best[2]


def find_imports(text):
    """定位 wasm-bindgen 的 import 对象字面量。"""
    idx = text.find('"%s"' % BG_KEY)
    if idx < 0:
        idx = text.find(BG_KEY)
    if idx < 0:
        raise RuntimeError(f"bundle 里没找到 {BG_KEY} 这个 import 键")
    start = text.rfind("{__proto__:null", 0, idx)
    if start < 0:
        start = text.rfind("{", 0, idx)
    # 从 start 起做平衡扫描（跳过字符串内容）
    depth, i, n = 0, start, len(text)
    quote = None
    while i < n:
        c = text[i]
        if quote:
            if c == "\\":
                i += 2
                continue
            if c == quote:
                quote = None
        elif c in "\"'`":
            quote = c
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
        i += 1
    raise RuntimeError("import 对象字面量括号不平衡，抽取失败")


def check():
    js = (
        "const {createEngine}=require(%s);"
        "try{const e=createEngine();console.log('OK instantiated, initialized=',e.isInitialized());}"
        "catch(err){console.log('FAIL',err.message);process.exit(1);}"
        % json.dumps(os.path.join(HERE, "utosec.js"))
    )
    r = subprocess.run(["node", "-e", js], capture_output=True, text=True)
    print((r.stdout or "").strip() or (r.stderr or "").strip()[:500])
    return r.returncode == 0


def main():
    ap = argparse.ArgumentParser(description="从插件 bundle 重新抽取 utosec wasm")
    ap.add_argument("--module", help="本地 module.js 路径（不给则联网下载）")
    ap.add_argument("--check", action="store_true", help="只校验当前 wasm")
    a = ap.parse_args()

    if a.check:
        sys.exit(0 if check() else 1)

    if a.module:
        text = open(a.module, encoding="utf-8", errors="replace").read()
        print(f"读取本地 bundle: {a.module} ({len(text)} 字符)")
    else:
        url = common.BASE + PLUGIN_PATH
        print(f"下载 {url} …")
        text = download(url)
        print(f"  {len(text)} 字符")

    raw, b64, pos = find_wasm(text)
    print(f"wasm: base64 {len(b64)} 字符 → {len(raw)} 字节（偏移 {pos}）")
    with open(WASM_OUT, "wb") as f:
        f.write(raw)
    print(f"  写出 {WASM_OUT}")

    lit = find_imports(text)
    with open(IMPORT_OUT, "w", encoding="utf-8") as f:
        f.write("module.exports = " + lit + "\n")
    print(f"imports: {len(lit)} 字符 → {IMPORT_OUT}")

    print("\n自检实例化 …")
    sys.exit(0 if check() else 1)


if __name__ == "__main__":
    main()
