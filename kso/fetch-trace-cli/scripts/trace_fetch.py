#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""trace_fetch.py — 后台拉取 Unified Tracing / Jaeger trace，并在本地把密文 tag 解成明文。

用法:
  # 拉 + 解密（正式环境 trace 在 ES 里是密文，必须解密）
  trace_fetch.py fetch <trace_id> [...] --env prod --out trace_logs
  trace_fetch.py batch --report-dir DIR --env prod --out trace_logs
  trace_fetch.py fetch <trace_id> --env prod --mfa-code 123456        # 顺手过 MFA
  trace_fetch.py fetch <trace_id> --env prod --hydrate                # 回填完整 input.messages

  # 既有目录补解 / 回填
  trace_fetch.py decrypt --in trace_logs/_raw --out trace_logs/_dec [--fix] [--verify-raw DIR]
  trace_fetch.py auth {set-cookie <jwt>|status|mfa-send|mfa-verify <code>}

环境（--env）:
  test  ES 明文（可能带 lz4 .z，自动解压）
  gray  常 E2E 加密（.s / .z.s）→ 本地 wasm 解密
  prod  正式环境，必然加密 → 本地 wasm 解密

退出码: 0 成功 / 1 失败 / 2 参数错误 / 3 需要 JWT 或需要 MFA 验证码
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

try:
    import lz4.block as _lz4
except ImportError:
    _lz4 = None

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
import common  # noqa: E402

DEFAULT_OUT = "trace_logs"
ENVS = common.ENVS
DETAIL_URL = "https://kae-gf.kso.net/a/kso-unified-tracing/trace/detail?traceID={tid}&eds={eds}"
TRACE_ID_PATTERN = re.compile(r"(?im)^\s*trace_id\s*[:\uFF1A]\s*([^\s\r\n]+)")
_Z_MAGIC = b"\xbc\xc0\x01"
ENC_SUFFIXES = (".s", ".z.s")
# ai-gateway 的 end_resp_client_time 是每条 trace 都有的噪音 span，拉取时排除
AIGW_MUST_NOT = [
    {
        "bool": {
            "must": [
                {"prefix": {"process.serviceName": "ai-gateway"}},
                {"terms": {"operationName": ["end_resp_client_time"]}},
            ]
        }
    }
]

JWT_PROMPT = """
================================================================================
需要 kso_jwt_token 才能继续拉取 trace
================================================================================

1. 浏览器打开 https://kae-gf.kso.net/a/kso-unified-tracing 并完成登录
2. DevTools → Application → Cookies → kae-gf.kso.net → 复制 kso_jwt_token 的值

填入方式（任选）:
  • 一次性保存:  python scripts/trace_fetch.py auth set-cookie "<JWT>"
  • 本次运行:    --jwt "<JWT>"
  • 环境变量:    KSO_JWT_TOKEN=<JWT>
  • 老文件:      ~/.cursor/kso-tracing.env 里的 KSO_JWT_TOKEN=<JWT>

详细说明: fetch-trace-cli/reference/jwt-refresh.md
================================================================================
"""

MFA_PROMPT = """
================================================================================
这条 trace 在 ES 里是密文（.s / .z.s），解密要过 MFA
================================================================================

解密密钥由前端 wasm 用 MFA 会话换来，**必须先过 MFA 一次**（验证码发到本人手机，
脚本取不到，只能你给）。会话有效期约 4 天，期间不用重复。

  1) 发验证码:  python scripts/trace_fetch.py auth mfa-send
  2) 填验证码:  python scripts/trace_fetch.py auth mfa-verify 123456
  或者一条命令搞定:
     python scripts/trace_fetch.py fetch <trace_id> --env {env} --mfa-code 123456

密文原样已落在 {raw_dir}，过完 MFA 后重跑同一条命令即可，不用重新拉。
================================================================================
"""


class TraceFetchError(RuntimeError):
    pass


class JwtRequiredError(TraceFetchError):
    pass


class MfaRequiredError(TraceFetchError):
    pass


class EncryptedTraceError(TraceFetchError):
    pass


@dataclass
class FetchResult:
    trace_id: str
    success: bool
    output_file: str | None = None
    span_count: int = 0
    method: str = "es_msearch"
    plaintext_ok: bool = False
    error: str | None = None
    needs_jwt: bool = False
    needs_mfa: bool = False
    encrypted: bool = False
    decrypted: bool = False
    browser_decrypt: bool = False
    residual: int = 0
    raw_file: str | None = None
    hydrated_file: str | None = None


# ---------------- span 预处理 ----------------
def _decode_z(b64: str) -> str | None:
    if _lz4 is None:
        return None
    try:
        raw = base64.b64decode(b64)
        if raw[:3] != _Z_MAGIC:
            return None
        size = struct.unpack("<I", raw[3:7])[0]
        return _lz4.decompress(raw[7:], uncompressed_size=size).decode("utf-8", "replace")
    except Exception:
        return None


def decompress_tag_list(tags: list[dict]) -> list[dict]:
    plain_by_key: dict[str, dict] = {}
    z_by_base: dict[str, str] = {}

    for tag in tags:
        if not isinstance(tag, dict):
            continue
        key = tag.get("key")
        if not isinstance(key, str):
            continue
        if key.endswith(".z") and not key.endswith(".z.s"):
            z_by_base[key[:-2]] = str(tag.get("value", ""))
            continue
        plain_by_key[key] = dict(tag)

    for base_key, b64 in z_by_base.items():
        existing = plain_by_key.get(base_key, {}).get("value")
        if existing not in (None, "", "{}"):
            continue
        decoded = _decode_z(b64)
        if decoded is not None:
            plain_by_key[base_key] = {"key": base_key, "type": "string", "value": decoded}

    return list(plain_by_key.values())


def decompress_span_source(source: dict) -> dict:
    copied = dict(source)
    tags = copied.get("tags")
    if isinstance(tags, list):
        copied["tags"] = decompress_tag_list(tags)
    return copied


def _is_span_like(value) -> bool:
    return (
        isinstance(value, dict)
        and isinstance(value.get("operationName"), str)
        and ("spanID" in value or "spanId" in value)
    )


def _span_trace_id(span: dict) -> str:
    return str(span.get("traceID") or span.get("traceId") or "")


def _span_list_matches_trace(spans: list[dict], trace_id: str) -> bool:
    return any(_span_trace_id(span) == trace_id for span in spans)


def _normalize_span_list(spans: list, trace_id: str, processes: dict | None = None) -> list[dict]:
    normalized: list[dict] = []
    for span in spans:
        if not isinstance(span, dict):
            continue
        copied = dict(span)
        if trace_id and not copied.get("traceID") and not copied.get("traceId"):
            copied["traceID"] = trace_id
        process_id = copied.get("processID")
        if process_id and processes and process_id in processes:
            copied.pop("processID", None)
            copied.setdefault("process", processes[process_id])
        copied.setdefault("logs", [])
        normalized.append(copied)
    return normalized


def is_encrypted_key(key) -> bool:
    return str(key).endswith(ENC_SUFFIXES)


def count_encrypted(spans: list[dict]) -> int:
    return sum(1 for span in spans if isinstance(span, dict)
               for tag in (span.get("tags") or [])
               if isinstance(tag, dict) and is_encrypted_key(tag.get("key")))


def encrypted_key_samples(spans: list[dict], limit: int = 8) -> list[str]:
    keys = sorted({str(t.get("key")) for s in spans if isinstance(s, dict)
                   for t in (s.get("tags") or [])
                   if isinstance(t, dict) and is_encrypted_key(t.get("key"))})
    return keys[:limit]


_LZ4_WARNED = False


def warn_if_lz4_needed(spans: list[dict]) -> None:
    """test 环境可能用 lz4 `.z` 压缩（不是加密）；没装 lz4 时要明说，别让人拿到压缩串。"""
    global _LZ4_WARNED
    if _lz4 is not None or _LZ4_WARNED:
        return
    for span in spans:
        for tag in (span.get("tags") or []):
            key = str(tag.get("key", "")) if isinstance(tag, dict) else ""
            if key.endswith(".z") and not key.endswith(".z.s"):
                print("Warning: 存在 lz4 压缩 tag（.z），但没装 lz4 —— 这些 tag 会保持压缩状态。"
                      "装一下: pip install lz4", file=sys.stderr)
                _LZ4_WARNED = True
                return


# ---------------- 取证 / 落盘 ----------------
def normalize_trace_id(value: str) -> str:
    cleaned = value.strip().strip('"').strip("'")
    if not re.fullmatch(r"[0-9a-fA-F]{16,128}", cleaned):
        raise TraceFetchError(f"Invalid trace_id: {value!r}")
    return cleaned.lower()


def trace_id_for_result(raw_id: str) -> str:
    try:
        return normalize_trace_id(raw_id)
    except TraceFetchError:
        return raw_id.strip()


def output_path(output_dir: Path, trace_id: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", trace_id)
    return output_dir / f"{safe}.txt"


def spans_to_export_text(spans: list[dict], pretty: bool) -> str:
    if pretty:
        return json.dumps(spans, indent=2, ensure_ascii=False)
    return json.dumps(spans, ensure_ascii=False)


def read_spans(path: Path) -> list[dict] | None:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, list) or not data:
        return None
    if not any(_is_span_like(item) for item in data):
        return None
    return data


def write_json(path: Path, obj, indent: int | None = 2) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=indent,
                  separators=(",", ":") if indent is None else None)


def link_or_copy(src: Path, dst: Path) -> None:
    try:
        if dst.exists():
            dst.unlink()
        os.link(src, dst)
    except OSError:
        shutil.copyfile(src, dst)


# ---------------- ES 拉取 ----------------
def fetch_hits(env: str, trace_ids: list[str], size: int = 10000) -> list[dict]:
    hits = common.es_msearch(env, trace_ids, size=size, must_not=AIGW_MUST_NOT)
    if len(hits) >= size and len(trace_ids) > 1:
        mid = len(trace_ids) // 2
        merged: list[dict] = []
        merged.extend(fetch_hits(env, trace_ids[:mid], size))
        merged.extend(fetch_hits(env, trace_ids[mid:], size))
        return merged
    return hits


def fetch_spans(env: str, trace_ids: list[str], size: int = 10000) -> dict[str, list[dict]]:
    """按 traceID 分组返回 span 列表（.z 已解压，.s/.z.s 仍是密文）。"""
    grouped: dict[str, list[dict]] = {}
    for hit in fetch_hits(env, trace_ids, size=size):
        if not isinstance(hit, dict):
            continue
        source = hit.get("_source")
        if not _is_span_like(source):
            continue
        span = decompress_span_source(source)
        grouped.setdefault(_span_trace_id(span), []).append(span)
    for tid, spans in grouped.items():
        spans.sort(key=lambda s: (s.get("startTime") or 0, s.get("spanID") or ""))
        grouped[tid] = _normalize_span_list(spans, tid)
    return grouped


# ---------------- 外部进程（node / python）----------------
def node_exe() -> str | None:
    env_exe = (os.environ.get("NODE_EXE") or "").strip()
    if env_exe and Path(env_exe).is_file():
        return env_exe
    found = shutil.which("node") or shutil.which("node.exe")
    if found:
        return found
    home = Path.home()
    for cand in (
        home / ".dsh" / "dsh-runtimes" / "dsh-primary-runtime" / "dependencies" / "node" / "bin" / "node.exe",
        home / ".dsh" / "dsh-runtimes" / "dsh-primary-runtime" / "dependencies" / "node" / "node.exe",
    ):
        if cand.is_file():
            return str(cand)
    return None


def run_logged(cmd: list[str], log_path: Path, timeout: int = 3600,
               extra_env: dict | None = None) -> tuple[int, str]:
    """跑外部命令，stdout/stderr 写文件（不用管道：受限沙箱下管道会被拒）。"""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    env = None
    if extra_env:
        env = dict(os.environ)
        env.update({k: v for k, v in extra_env.items() if v})
    with open(log_path, "wb") as fh:
        try:
            proc = subprocess.run(cmd, stdout=fh, stderr=subprocess.STDOUT,
                                  stdin=subprocess.DEVNULL, timeout=timeout, env=env)
            rc = proc.returncode
        except subprocess.TimeoutExpired:
            fh.write(b"\n[TIMEOUT]\n")
            rc = 124
        except OSError as exc:
            fh.write(f"\n[OSError] {exc}\n".encode("utf-8", "replace"))
            rc = 127
    text = log_path.read_text(encoding="utf-8", errors="replace")
    return rc, text


def ensure_session(mfa_code: str | None) -> str:
    try:
        return common.load_session()["token"]
    except common.SessionError as exc:
        if not mfa_code:
            raise MfaRequiredError(str(exc)) from exc
    try:
        token, _exp = common.mfa_verify(mfa_code)
    except (common.SessionError, common.JwtError) as exc:
        raise MfaRequiredError(f"MFA 校验失败：{exc}") from exc
    return token


def _best_effort_jwt() -> str | None:
    """decrypt 子命令没有 --jwt，尽力从状态里取一份给 node（取不到就让 node 自己找）。"""
    try:
        return common.cookie()
    except common.JwtError:
        return None


def js_decrypt(in_dir: Path, out_dir: Path, log_path: Path,
               include: list[str] | None = None, fix: bool = False,
               jwt: str | None = None, shards: int = 1) -> tuple[int, str]:
    node = node_exe()
    if not node:
        return 127, "找不到 node（解密引擎跑在 node + wasm 上）：装 Node.js 或设 NODE_EXE 指向 node.exe"
    script = SCRIPT_DIR / "decrypt_traces.js"
    if not script.is_file():
        return 127, f"缺少解密脚本: {script}"
    # 明确把本次用的 JWT 传给 node：node 的解析顺序与环境变量一致，优先取它
    extra_env = {"KSO_JWT_TOKEN": jwt} if jwt else None
    if fix:
        return run_logged([node, str(script), "--fix", "--dir", str(in_dir)], log_path, extra_env=extra_env)

    shards = max(1, int(shards or 1))
    # 清单太长会撞 Windows 32K 命令行限制：>300 条就写文件传给 node
    include_file: Path | None = None
    if include and len(include) > 300:
        include_file = log_path.with_name("_decrypt_include.txt")
        include_file.write_text("\n".join(include), encoding="utf-8")
    cmds: list[list[str]] = []
    for k in range(shards):
        cmd = [node, str(script), "--in", str(in_dir), "--out", str(out_dir)]
        if include_file is not None:
            cmd += ["--include-file", str(include_file)]
        elif include:
            cmd += ["--include", ",".join(include)]
        if shards > 1:
            cmd += ["--shard", f"{k}/{shards}"]
        cmds.append(cmd)

    if shards == 1:
        return run_logged(cmds[0], log_path, extra_env=extra_env)

    # 分片并行：每个进程独立 wasm 实例，配合 node 内部的串行 probe/record-key 才安全
    from concurrent.futures import ThreadPoolExecutor

    logs = [log_path.with_name(f"{log_path.stem}.s{k}{log_path.suffix}") for k in range(shards)]
    with ThreadPoolExecutor(max_workers=shards) as ex:
        futures = [ex.submit(run_logged, c, lg, 7200, extra_env) for c, lg in zip(cmds, logs)]
        outs = [f.result() for f in futures]
    rc = max(o[0] for o in outs)
    text = "\n".join(f"--- shard {k}/{shards} ---\n{o[1]}" for k, o in enumerate(outs))
    return rc, text


def resolve_shards(args: argparse.Namespace, n: int) -> int:
    """--shards 0 = 按条数自动；解密是 IO+HTTP 密集，分片能线性加速（各自独立 wasm 实例）。"""
    explicit = int(getattr(args, "shards", 0) or 0)
    if explicit > 0:
        return explicit
    if n >= 2000:
        return 6
    if n >= 500:
        return 4
    if n >= 100:
        return 2
    return 1


def run_verify(raw_dir: Path, dec_dir: Path, log_path: Path) -> tuple[int, str]:
    cmd = [sys.executable, "-X", "utf8", str(SCRIPT_DIR / "verify.py"),
           "--raw", str(raw_dir), "--dec", str(dec_dir)]
    return run_logged(cmd, log_path)


def run_hydrate(in_dir: Path, out_dir: Path, log_path: Path) -> tuple[int, str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, "-X", "utf8", str(SCRIPT_DIR / "hydrate.py"),
           "--in", str(in_dir), "--out", str(out_dir)]
    return run_logged(cmd, log_path)


def hydrate_results(args: argparse.Namespace, out: Path, results: list[FetchResult], extra: dict) -> None:
    """对成品 .txt 做 seq_v1 回填，另存 <out>_hydrated/<trace_id>.txt（明文/解密后都能用）。"""
    targets = [r for r in results
               if r.success and r.output_file and Path(r.output_file).suffix == ".txt"
               and Path(r.output_file).is_file()]
    if not targets:
        print("[hydrate] 没有可回填的成品（拉取/解密失败？）", file=sys.stderr)
        return
    hyd = Path(args.hydrate_out).expanduser().resolve() if args.hydrate_out else Path(str(out) + "_hydrated")
    hyd.mkdir(parents=True, exist_ok=True)
    hyd_in = out / ".hydrate_in"
    tmp_out = out / ".hydrate_out"
    for d in (hyd_in, tmp_out):
        if d.exists():
            shutil.rmtree(d)
    hyd_in.mkdir(parents=True)
    for res in targets:
        link_or_copy(Path(res.output_file), hyd_in / f"{res.trace_id}.json")
    hrc, htext = run_hydrate(hyd_in, tmp_out, out / "_hydrate.log")
    if hrc == 0:
        for f in sorted(tmp_out.glob("*.json")):
            os.replace(f, hyd / f"{f.stem}.txt")
        for res in targets:
            if (hyd / f"{res.trace_id}.txt").is_file():
                res.hydrated_file = str(hyd / f"{res.trace_id}.txt")
        extra["hydrated_dir"] = str(hyd)
        print(f"[hydrate] 已回填 → {hyd}", file=sys.stderr)
    else:
        extra["hydrate_error"] = htext.strip()[-800:]
        print(f"[hydrate] 失败（退出码 {hrc}），见 {out / '_hydrate.log'}", file=sys.stderr)
    shutil.rmtree(hyd_in, ignore_errors=True)
    shutil.rmtree(tmp_out, ignore_errors=True)


# ---------------- 报告目录扫描 ----------------
def scan_report_dir(report_dir: Path) -> tuple[list[str], list[str]]:
    if not report_dir.is_dir():
        raise TraceFetchError(f"Report directory not found: {report_dir}")
    trace_ids: list[str] = []
    files_without: list[str] = []
    for txt in sorted(report_dir.rglob("*.txt")):
        text = txt.read_text(encoding="utf-8", errors="replace")
        found = TRACE_ID_PATTERN.findall(text)
        if found:
            for tid in found:
                try:
                    trace_ids.append(normalize_trace_id(tid))
                except TraceFetchError as exc:
                    files_without.append(f"{txt}: {exc}")
        else:
            files_without.append(str(txt))
    seen: set[str] = set()
    unique: list[str] = []
    for tid in trace_ids:
        if tid not in seen:
            seen.add(tid)
            unique.append(tid)
    return unique, files_without


# ---------------- 浏览器兜底（wasm 不可用时） ----------------
def fetch_plaintext_via_browser(trace_id: str, env: str, *, cdp_url: str,
                                mfa_code: str | None, browser_timeout_s: int) -> list[dict]:
    from browser_decrypt import BrowserDecryptError, fetch_plaintext_spans_via_browser

    detail_url = DETAIL_URL.format(tid=trace_id, eds=ENVS[env]["eds"])
    try:
        return fetch_plaintext_spans_via_browser(
            trace_id, detail_url, cdp_url=cdp_url, mfa_code=mfa_code, timeout_s=browser_timeout_s)
    except BrowserDecryptError:
        raise
    except Exception as exc:
        raise TraceFetchError(f"Browser plaintext export failed for {trace_id}: {exc}") from exc


# ---------------- 主流程 ----------------
def resolve_jwt(args: argparse.Namespace) -> str:
    """优先级：--jwt（本次运行） > KSO_JWT_TOKEN / <state>/jwt.txt / ~/.cursor/kso-tracing.env。

    只有「从文件/环境读到」或「用户当场输入」或显式 --save-jwt 时才落盘；
    一次性 --jwt 不会覆盖已保存的凭据（写过一次坏 token 就会把好 token 冲掉）。
    """
    cli_jwt = (getattr(args, "jwt", None) or "").strip().strip('"').strip("'")
    if cli_jwt.lower().startswith("kso_jwt_token="):
        cli_jwt = cli_jwt.split("=", 1)[1].strip()

    jwt = cli_jwt
    persist = bool(cli_jwt and getattr(args, "save_jwt", False))
    if not jwt:
        try:
            jwt = common.cookie()
            persist = True
        except common.JwtError:
            jwt = ""
    if not jwt:
        if not getattr(args, "no_interactive", False) and sys.stdin.isatty():
            print(JWT_PROMPT, file=sys.stderr)
            try:
                print("请粘贴 kso_jwt_token（输入后回车）: ", end="", file=sys.stderr, flush=True)
                jwt = input().strip()
            except EOFError:
                jwt = ""
            persist = bool(jwt)
        if not jwt:
            raise JwtRequiredError("JWT required. See stderr prompt or reference/jwt-refresh.md")
    if persist:
        path = common.save_cookie(jwt)
        print(f"JWT 已同步到 {path}", file=sys.stderr)
    # 本次进程内所有 HTTP（ES / license / MFA）都用这一份，和 --jwt 保持一致
    common.set_override(jwt)
    return jwt


def emit_result_payload(results: list[FetchResult], extra: dict | None = None,
                        out: Path | None = None) -> None:
    payload: dict = {
        "success": all(r.success for r in results),
        "results": [r.__dict__ for r in results],
    }
    if any(r.needs_jwt for r in results):
        payload["needs_jwt"] = True
    if any(r.needs_mfa for r in results):
        payload["needs_mfa"] = True
    if extra:
        payload.update(extra)
    # 大批量时别把几千条结果刷进终端：落 _results.json，stdout 只给汇总 + 前 20 条失败
    if out is not None and len(results) > 50:
        p = out / "_results.json"
        write_json(p, payload)
        fails = [r for r in results if not r.success]
        brief: dict = {
            "success": payload["success"],
            "total": len(results),
            "ok": len(results) - len(fails),
            "failed": len(fails),
            "results_file": str(p),
        }
        for k in ("needs_jwt", "needs_mfa", "env", "out", "raw_dir", "dec_dir", "verify", "hydrated_dir"):
            if k in payload:
                brief[k] = payload[k]
        brief["failures"] = [r.__dict__ for r in fails[:20]]
        print(json.dumps(brief, ensure_ascii=False, indent=2))
        return
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _chunks(seq: list, n: int):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def load_ids_file(path: str) -> list[str]:
    """id 清单文件：每行一个/多个 id，容忍逗号、制表符、序号前缀和空行。"""
    text = Path(path).expanduser().read_text(encoding="utf-8-sig", errors="replace")
    ids: list[str] = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        for token in re.split(r"[,\t; ]+", line):
            if re.fullmatch(r"[0-9a-fA-F]{16,128}", token):
                ids.append(token.lower())
    return list(dict.fromkeys(ids))


SESSION_ID_RE = re.compile(r"\d{10,64}")


def load_sessions_file(path: str) -> list[str]:
    """session_id 清单文件：格式同 --ids-file，token 须为 ≥10 位数字。"""
    text = Path(path).expanduser().read_text(encoding="utf-8-sig", errors="replace")
    sessions: list[str] = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        for token in re.split(r"[,\t; ]+", line):
            if SESSION_ID_RE.fullmatch(token):
                sessions.append(token)
    return list(dict.fromkeys(sessions))


def resolve_session_traces(env: str, session_ids: list[str],
                           window: int = 10000) -> tuple[dict[str, list[str]], list[str]]:
    """session_id → trace_id 列表。

    Cowork 会话的 trace 不带 traceID 索引入口，只能按 nested tags 反查
    gen_ai.conversation.id / session_id；一个会话多次请求会有多条 trace。
    返回 (sid→trace_id 列表, 该环境查不到的 sid 列表)。
    """
    mapping: dict[str, list[str]] = {}
    missing: list[str] = []
    for chunk in _chunks(list(session_ids), 10):
        body = {
            "size": window,
            "query": {"bool": {"filter": [{"nested": {"path": "tags", "query": {"bool": {"filter": [
                {"terms": {"tags.key": ["gen_ai.conversation.id", "session_id"]}},
                {"terms": {"tags.value": chunk}},
            ]}}}}]}},
            "_source": ["traceID", "tags"],
            "sort": [{"startTime": {"unmapped_type": "long"}}],
        }
        hits = common.es_msearch_query(env, body)
        found: dict[str, set[str]] = {}
        for hit in hits:
            src = hit.get("_source") or {}
            tid = src.get("traceID")
            tags = {t.get("key"): t.get("value") for t in src.get("tags") or [] if isinstance(t, dict)}
            conv = str(tags.get("gen_ai.conversation.id") or tags.get("session_id") or "")
            if tid and conv:
                found.setdefault(conv, set()).add(tid)
        for sid in chunk:
            tids = sorted(found.get(sid, ()))
            if tids:
                mapping[sid] = tids
            else:
                missing.append(sid)
    return mapping, missing


def _collect(args: argparse.Namespace, jwt: str, out: Path, raw_dir: Path) -> tuple[list[FetchResult], list[str], dict[str, Path]]:
    """第一阶段：拉 ES、落 _raw、判断是否需要解密。

    大批量（几千条）时按 --chunk 批量查 ES；**每批查完立刻落盘**，
    不在内存里攒全部 span（1.4 万条约 7 GB，会直接 OOM）。
    """
    results_by_tid: dict[str, FetchResult] = {}
    invalid: dict[str, FetchResult] = {}
    cached_spans: dict[str, list[dict]] = {}
    need_decrypt: list[str] = []
    raw_paths: dict[str, Path] = {}

    # 0) 规范 id + 复用已有产物
    pending: list[str] = []
    for raw_id in args.trace_ids:
        try:
            tid = normalize_trace_id(raw_id)
        except TraceFetchError as exc:
            invalid[raw_id.strip()] = FetchResult(trace_id=raw_id.strip(), success=False, error=str(exc))
            continue

        final = output_path(out, tid)
        raw_file = raw_dir / f"{tid}.json"

        if args.skip_existing and final.is_file():
            spans = read_spans(final)
            if spans and _span_list_matches_trace(spans, tid):
                enc = count_encrypted(spans)
                if enc == 0 or args.decrypt == "never":
                    results_by_tid[tid] = FetchResult(
                        trace_id=tid, success=True, output_file=str(final), span_count=len(spans),
                        plaintext_ok=enc == 0, decrypted=False, encrypted=enc > 0, residual=enc)
                    continue

        if args.skip_existing and raw_file.is_file():
            cached = read_spans(raw_file)
            if cached and _span_list_matches_trace(cached, tid):
                cached_spans[tid] = cached
                continue

        if tid not in pending:
            pending.append(tid)

    # 1) 分批拉 + 立刻落盘（内存里只留几批；网络并发，写盘串行）
    step = max(1, int(getattr(args, "chunk", 50) or 50))
    if pending:
        if cached_spans:
            print(f"复用 _raw {len(cached_spans)} 条，需新拉 {len(pending)} 条", file=sys.stderr)
        done = 0
        t0 = time.time()
        workers = max(1, int(getattr(args, "workers", 4) or 4))

        def _land(chunk_ids: list[str], grouped: dict, chunk_err: str) -> None:
            """把一批的 span 落盘，并按输入顺序登记结果。"""
            nonlocal done
            for tid in chunk_ids:
                spans = grouped.get(tid)
                if not spans or not _span_list_matches_trace(spans, tid):
                    results_by_tid[tid] = FetchResult(
                        trace_id=tid, success=False,
                        error=chunk_err or f"No spans in env '{args.env}'. Try the other --env or verify trace_id.")
                    continue
                raw_file = raw_dir / f"{tid}.json"
                write_json(raw_file, spans, indent=None)
                raw_paths[tid] = raw_file
                warn_if_lz4_needed(spans)
                enc = count_encrypted(spans)
                res = FetchResult(trace_id=tid, success=True, span_count=len(spans),
                                  raw_file=str(raw_file), encrypted=enc > 0, residual=enc)
                results_by_tid[tid] = res
                if enc > 0 and args.decrypt != "never":
                    need_decrypt.append(tid)
                else:
                    final = output_path(out, tid)
                    final.write_text(spans_to_export_text(spans, args.pretty_json), encoding="utf-8")
                    res.output_file = str(final)
                    res.plaintext_ok = enc == 0
            done += len(chunk_ids)
            if len(pending) > step and (done % (step * 10) == 0 or done == len(pending)):
                rate = done / max(1e-6, time.time() - t0) * 60
                left = (len(pending) - done) / max(1e-6, rate)
                print(f"  已拉 {done}/{len(pending)} 条（{rate:.0f} 条/分，剩约 {left:.0f} 分钟）", file=sys.stderr)

        if args.format == "raw-es":
            for chunk_ids in _chunks(pending, step):
                for tid in chunk_ids:
                    try:
                        hits = fetch_hits(args.env, [tid], size=args.window)
                    except common.JwtError:
                        raise
                    except (TraceFetchError, RuntimeError) as exc:
                        results_by_tid[tid] = FetchResult(trace_id=tid, success=False, error=str(exc))
                        continue
                    raw_es = out / args.env / f"{tid}.es.json"
                    write_json(raw_es, hits)
                    results_by_tid[tid] = FetchResult(trace_id=tid, success=True, output_file=str(raw_es),
                                                      span_count=len(hits), plaintext_ok=True)
                done += len(chunk_ids)
        else:
            chunks = list(_chunks(pending, step))
            if workers > 1 and len(chunks) > 1:
                from concurrent.futures import ThreadPoolExecutor

                with ThreadPoolExecutor(max_workers=workers) as ex:
                    futures = [ex.submit(fetch_spans, args.env, c, args.window) for c in chunks]
                    for chunk_ids, fut in zip(chunks, futures):
                        try:
                            grouped = fut.result()
                            chunk_err = ""
                        except common.JwtError:
                            raise
                        except (TraceFetchError, RuntimeError) as exc:
                            grouped, chunk_err = {}, str(exc)
                        _land(chunk_ids, grouped, chunk_err)
                        del grouped
            else:
                for chunk_ids in chunks:
                    try:
                        grouped = fetch_spans(args.env, chunk_ids, size=args.window)
                        chunk_err = ""
                    except common.JwtError:
                        raise
                    except (TraceFetchError, RuntimeError) as exc:
                        grouped, chunk_err = {}, str(exc)
                    _land(chunk_ids, grouped, chunk_err)
                    del grouped

    # 2) 复用 _raw 的那些：按同样的规则处理（密文就排队解密）
    verbose = len(cached_spans) <= 50
    for tid, spans in cached_spans.items():
        if verbose:
            print(f"[{tid}] 复用已有 _raw", file=sys.stderr)
        raw_file = raw_dir / f"{tid}.json"
        raw_paths[tid] = raw_file
        enc = count_encrypted(spans)
        res = FetchResult(trace_id=tid, success=True, span_count=len(spans),
                          raw_file=str(raw_file), encrypted=enc > 0, residual=enc)
        results_by_tid[tid] = res
        if enc > 0 and args.decrypt != "never":
            need_decrypt.append(tid)
        else:
            final = output_path(out, tid)
            final.write_text(spans_to_export_text(spans, args.pretty_json), encoding="utf-8")
            res.output_file = str(final)
            res.plaintext_ok = enc == 0

    # 3) 按输入顺序重排（顺便去重）
    ordered: list[FetchResult] = []
    seen: set[str] = set()
    for raw_id in args.trace_ids:
        try:
            tid = normalize_trace_id(raw_id)
        except TraceFetchError:
            item = invalid.get(raw_id.strip())
            if item is not None:
                ordered.append(item)
            continue
        if tid in seen:
            continue
        seen.add(tid)
        res = results_by_tid.get(tid)
        if res is None:
            res = FetchResult(trace_id=tid, success=False, error=f"未处理（env {args.env}）")
        ordered.append(res)

    return ordered, need_decrypt, raw_paths


def run_fetch(args: argparse.Namespace) -> int:
    if getattr(args, "ids_file", None):
        file_ids = load_ids_file(args.ids_file)
        if not file_ids:
            print(json.dumps({"error": f"ids 文件里没有合法 trace_id: {args.ids_file}"}, ensure_ascii=False))
            return 2
        ids = list(dict.fromkeys(list(getattr(args, "trace_ids", []) or []) + file_ids))
        args.trace_ids = ids
        print(f"从 {args.ids_file} 读到 {len(file_ids)} 个 trace_id（合并后 {len(ids)} 个）", file=sys.stderr)

    sessions_raw = [str(s).strip() for s in (getattr(args, "sessions", None) or [])]
    if getattr(args, "sessions_file", None):
        sessions_raw += load_sessions_file(args.sessions_file)
        print(f"从 {args.sessions_file} 读到 {len(sessions_raw)} 个 session_id", file=sys.stderr)
    sessions: list[str] = []
    bad_sessions: list[str] = []
    for s in dict.fromkeys(sessions_raw):
        if SESSION_ID_RE.fullmatch(s):
            sessions.append(s)
        elif s:
            bad_sessions.append(s)
    if bad_sessions:
        print(json.dumps({"error": "session_id 必须是 ≥10 位数字: " + ", ".join(bad_sessions[:5])},
                         ensure_ascii=False))
        return 2
    if not (getattr(args, "trace_ids", None) or []) and not sessions:
        print(json.dumps({"error": "没有输入：用位置参数 / --ids-file 给 trace_id，或 --sessions / --sessions-file 给 session_id"},
                         ensure_ascii=False))
        return 2

    try:
        jwt = resolve_jwt(args)
    except JwtRequiredError as exc:
        print(JWT_PROMPT, file=sys.stderr)
        print(json.dumps({"needs_jwt": True, "error": str(exc)}, ensure_ascii=False))
        return 3

    out = Path(args.out).expanduser().resolve()
    raw_dir = out / "_raw"
    dec_dir = out / "_dec"
    out.mkdir(parents=True, exist_ok=True)

    session_file: Path | None = None
    if sessions:
        try:
            session_map, session_missing = resolve_session_traces(args.env, sessions, window=args.window)
        except common.JwtError as exc:
            print(JWT_PROMPT, file=sys.stderr)
            print(json.dumps({"needs_jwt": True, "error": str(exc)}, ensure_ascii=False))
            return 3
        except (TraceFetchError, RuntimeError) as exc:
            print(json.dumps({"error": str(exc), "success": False}, ensure_ascii=False))
            return 1
        session_file = out / "_sessions.json"
        write_json(session_file, {
            "env": args.env,
            "resolved_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "sessions": sessions,
            "map": session_map,
            "missing": session_missing,
        }, indent=2)
        resolved_tids = [t for s in sessions for t in session_map.get(s, [])]
        args.trace_ids = list(dict.fromkeys(list(getattr(args, "trace_ids", []) or []) + resolved_tids))
        print(f"session 反查：{len(sessions)} 个 → {len(set(resolved_tids))} 条 trace"
              f"（该环境查不到 {len(session_missing)} 个），映射见 {session_file}", file=sys.stderr)
        for sid in session_missing:
            print(f"  session {sid}: 此环境无 trace（换 --env 或确认 id）", file=sys.stderr)

    if not (getattr(args, "trace_ids", None) or []):
        print(json.dumps({"error": "session 反查后没有任何 trace：换 --env 或确认 session_id",
                          "sessions_file": str(session_file) if session_file else None},
                         ensure_ascii=False))
        return 1

    try:
        results, need_decrypt, raw_paths = _collect(args, jwt, out, raw_dir)
    except common.JwtError as exc:
        print(JWT_PROMPT, file=sys.stderr)
        print(json.dumps({"needs_jwt": True, "error": str(exc)}, ensure_ascii=False))
        return 3
    except (TraceFetchError, RuntimeError) as exc:
        print(json.dumps({"error": str(exc), "success": False}, ensure_ascii=False))
        return 1

    by_tid = {r.trace_id: r for r in results}
    extra: dict = {"env": args.env, "out": str(out)}
    if session_file is not None:
        extra["sessions_file"] = str(session_file)

    if need_decrypt:
        if dec_dir.exists():
            shutil.rmtree(dec_dir)
        dec_dir.mkdir(parents=True, exist_ok=True)
        log = out / "_decrypt.log"
        include = [f"{tid}.json" for tid in need_decrypt]
        shards = resolve_shards(args, len(need_decrypt))
        try:
            ensure_session(args.mfa_code)
        except MfaRequiredError as exc:
            for tid in need_decrypt:
                res = by_tid[tid]
                res.success = False
                res.needs_mfa = True
                res.error = str(exc)
            extra["raw_dir"] = str(raw_dir)
            emit_result_payload(results, extra, out=out)
            print(MFA_PROMPT.format(env=args.env, raw_dir=raw_dir), file=sys.stderr)
            return 3

        print(f"[decrypt] {len(need_decrypt)} 条，分 {shards} 片", file=sys.stderr)
        rc, text = js_decrypt(raw_dir, dec_dir, log, include=include, jwt=jwt, shards=shards)
        print(f"[decrypt] node 退出码 {rc}，日志 {log}", file=sys.stderr)

        # decrypt session 失效：node 汇总里会写 "MFA 错误 N"（N>0）
        if re.search(r"MFA 错误\s*[1-9]", text) or "缺少 decrypt session" in text:
            shutil.rmtree(dec_dir, ignore_errors=True)
            for tid in need_decrypt:
                res = by_tid[tid]
                res.success = False
                res.needs_mfa = True
                res.error = "decrypt session 失效或被拒（mfa_required），重新 auth mfa-verify 后重跑本命令"
            extra["raw_dir"] = str(raw_dir)
            emit_result_payload(results, extra, out=out)
            print(MFA_PROMPT.format(env=args.env, raw_dir=raw_dir), file=sys.stderr)
            return 3

        verify_text = ""
        if rc == 0 and not args.no_verify:
            vrc, verify_text = run_verify(raw_dir, dec_dir, out / "_verify.log")
            extra["verify"] = verify_text.strip()
            if vrc != 0:
                print(f"[verify] 未通过（退出码 {vrc}），见 {out / '_verify.log'}", file=sys.stderr)

        published: list[str] = []
        residual_any = False
        for tid in need_decrypt:
            res = by_tid[tid]
            dec_file = dec_dir / f"{tid}.json"
            if not dec_file.is_file():
                if args.cdp_url:
                    try:
                        spans = fetch_plaintext_via_browser(
                            tid, args.env, cdp_url=args.cdp_url, mfa_code=args.mfa_code,
                            browser_timeout_s=args.browser_timeout)
                        raw_file = raw_dir / f"{tid}.json"
                        write_json(raw_file, spans)
                        dec_file = raw_file
                        res.browser_decrypt = True
                        res.method = "browser_cdp"
                    except TraceFetchError as exc:
                        res.success = False
                        res.error = f"wasm 解密失败且浏览器兜底失败：{exc}"
                        continue
                else:
                    res.success = False
                    res.error = ("wasm 解密没有产出这条 trace；日志："
                                 + " / ".join(text.strip().splitlines()[-4:]))
                    continue

            spans = read_spans(dec_file)
            residual = count_encrypted(spans or [])
            final = output_path(out, tid)
            if spans is None:
                res.success = False
                res.error = f"解密产物无法解析（{dec_file}），见日志 {log}"
                residual_any = True
                continue
            if residual:
                # 残留密文一律不落成品 .txt，避免下游把密文当明文用
                res.success = False
                res.residual = residual
                residual_any = True
                res.error = (f"解密后仍有 {residual} 个密文 tag；补解："
                             f"trace_fetch.py decrypt --in \"{dec_dir}\" --fix"
                             f"（日志 {log}）")
                continue
            os.replace(dec_file, final)
            res.output_file = str(final)
            res.plaintext_ok = True
            res.decrypted = True
            res.residual = 0
            published.append(tid)
            print(f"[{tid}] Saved {final} ({len(spans)} spans, 已解密)", file=sys.stderr)

        if residual_any:
            # 留 _dec，方便 decrypt --fix 原地补解
            extra["dec_dir"] = str(dec_dir)
        else:
            shutil.rmtree(dec_dir, ignore_errors=True)

    if args.hydrate:
        hydrate_results(args, out, results, extra)

    if args.no_keep_raw:
        shutil.rmtree(raw_dir, ignore_errors=True)

    if raw_dir.is_dir():
        extra.setdefault("raw_dir", str(raw_dir))
    emit_result_payload(results, extra, out=out)
    if any(r.needs_jwt for r in results):
        return 3
    if any(r.needs_mfa for r in results):
        return 3
    if any(not r.success for r in results):
        return 1
    return 0


def run_batch(args: argparse.Namespace) -> int:
    report_dir = Path(args.report_dir).expanduser().resolve()
    try:
        trace_ids, files_without = scan_report_dir(report_dir)
    except TraceFetchError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    if not trace_ids:
        print(json.dumps({"error": f"No trace_id found under {report_dir}"}, ensure_ascii=False), file=sys.stderr)
        return 2
    args.trace_ids = trace_ids
    if files_without:
        print(f"Files without usable trace_id: {len(files_without)}", file=sys.stderr)
        for item in files_without[:5]:
            print(f"  {item}", file=sys.stderr)
    return run_fetch(args)


def run_decrypt_cmd(args: argparse.Namespace) -> int:
    in_dir = Path(args.in_dir).expanduser().resolve()
    if not in_dir.is_dir():
        print(json.dumps({"error": f"目录不存在: {in_dir}"}, ensure_ascii=False))
        return 2
    out_dir = Path(args.out).expanduser().resolve() if args.out else Path(str(in_dir) + "_plain")
    log = in_dir.parent / ("_fix.log" if args.fix else "_decrypt.log")
    payload: dict = {"in": str(in_dir), "out": str(out_dir)}
    try:
        ensure_session(args.mfa_code)
    except MfaRequiredError as exc:
        print(json.dumps({"needs_mfa": True, "error": str(exc)}, ensure_ascii=False))
        print(MFA_PROMPT.format(env="(decrypt)", raw_dir=in_dir), file=sys.stderr)
        return 3
    except (common.SessionError, common.JwtError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 1

    rc, text = js_decrypt(in_dir, out_dir, log, fix=args.fix, jwt=_best_effort_jwt())
    payload["exit_code"] = rc
    payload["log"] = text.strip()[-1500:]
    if rc != 0:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 1

    if args.verify_raw:
        vrc, vtext = run_verify(Path(args.verify_raw).expanduser().resolve(), out_dir if not args.fix else in_dir,
                                log.with_name("_verify.log"))
        payload["verify"] = vtext.strip()
        payload["verify_ok"] = vrc == 0
    if args.hydrate:
        hyd = Path(args.hydrate_out).expanduser().resolve() if args.hydrate_out else Path(str(out_dir) + "_hydrated")
        hrc, htext = run_hydrate(out_dir if not args.fix else in_dir, hyd, log.with_name("_hydrate.log"))
        payload["hydrate_ok"] = hrc == 0
        payload["hydrate_dir"] = str(hyd)
        if hrc != 0:
            payload["hydrate_log"] = htext.strip()[-800:]
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def run_auth(args: argparse.Namespace) -> int:
    def _status() -> int:
        payload: dict = {"jwt_source": common.jwt_source()}
        try:
            j = common.whoami()
            payload["login"] = j.get("login") or j.get("name")
            payload["org_id"] = j.get("orgId")
        except common.JwtError as exc:
            payload["login"] = None
            payload["login_error"] = str(exc)
        left = common.session_remaining()
        payload["decrypt_session"] = "ok" if left else "missing"
        payload["decrypt_session_hours_left"] = round(left / 3600, 1)
        payload["state_dir"] = common.state_dir()
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0 if payload.get("login") and left else 1

    if args.auth_cmd == "set-cookie":
        if not args.value:
            print("用法: trace_fetch.py auth set-cookie <jwt>", file=sys.stderr)
            return 2
        p = common.save_cookie(args.value)
        print(f"已保存 JWT -> {p}", file=sys.stderr)
        try:
            j = common.whoami()
            print(json.dumps({"saved": p, "login": j.get("login") or j.get("name"),
                              "org_id": j.get("orgId")}, ensure_ascii=False))
            return 0
        except common.JwtError as exc:
            print(json.dumps({"saved": p, "error": f"JWT 校验失败：{exc}"}, ensure_ascii=False))
            return 1
    if args.auth_cmd == "status":
        return _status()
    if args.auth_cmd == "mfa-send":
        try:
            print(common.mfa_send())
            print("→ 验证码已下发到手机，收到后执行: trace_fetch.py auth mfa-verify <验证码>", file=sys.stderr)
            return 0
        except (common.JwtError, RuntimeError) as exc:
            print(json.dumps({"error": str(exc)}, ensure_ascii=False))
            return 1
    if args.auth_cmd == "mfa-verify":
        if not args.value:
            print("用法: trace_fetch.py auth mfa-verify <验证码>", file=sys.stderr)
            return 2
        try:
            _token, exp = common.mfa_verify(args.value)
        except (common.SessionError, common.JwtError) as exc:
            print(json.dumps({"error": str(exc)}, ensure_ascii=False))
            return 1
        print(json.dumps({"ok": True, "state_dir": common.state_dir(),
                          "expires_at": exp,
                          "expires_local": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(exp))},
                         ensure_ascii=False, indent=2))
        return 0
    print(f"未知子命令 {args.auth_cmd}", file=sys.stderr)
    return 2


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--env", required=True, choices=sorted(ENVS))
    shared.add_argument("--out", default=DEFAULT_OUT, help=f"Output directory (default: {DEFAULT_OUT})")
    shared.add_argument("--jwt", help="kso_jwt_token value (overrides env file)")
    shared.add_argument("--save-jwt", action="store_true", help="兼容老参数：JWT 现在总会同步到状态目录")
    shared.add_argument("--no-interactive", action="store_true", help="Do not prompt on stdin for JWT")
    shared.add_argument("--format", choices=("span-list", "raw-es"), default="span-list",
                        help="span-list = 明文 span JSON；raw-es = 只存 ES 原始 hit")
    shared.add_argument("--pretty-json", action="store_true")
    shared.add_argument("--skip-existing", action="store_true", default=True)
    shared.add_argument("--force", action="store_true", help="Refetch even if output exists")
    shared.add_argument("--window", type=int, default=10000, help="ES 结果窗口（默认 10000）")
    shared.add_argument("--chunk", type=int, default=50,
                        help="每批 msearch 的 trace 数（默认 50；几千条时批量查比一条一查快得多）")
    shared.add_argument("--workers", type=int, default=4,
                        help="并发查询的批数（默认 4；拉取受 ES 响应时间限制，4 路基本打满）")
    shared.add_argument("--shards", type=int, default=0,
                        help="解密并行进程数（默认 0=按条数自动：100/500/2000 条对应 2/4/6 片）")
    shared.add_argument("--decrypt", choices=("auto", "never"), default="auto",
                        help="auto=密文就本地解密（默认）；never=只存密文骨架")
    shared.add_argument("--mfa-code", help="6 位安全码：需要解密时自动过 MFA")
    shared.add_argument("--hydrate", action="store_true",
                        help="解密后回填 seq_v1 引用的完整 input.messages（另存 <out>_hydrated）")
    shared.add_argument("--hydrate-out", help="回填输出目录（默认 <out>_hydrated）")
    shared.add_argument("--no-verify", action="store_true", help="跳过解密后体检")
    shared.add_argument("--no-keep-raw", action="store_true", help="解密完成后删除 <out>/_raw")
    shared.add_argument("--cdp-url",
                        help="wasm 不可用时的兜底：Chrome CDP 地址（如 http://127.0.0.1:9222）")
    shared.add_argument("--browser-timeout", type=int, default=120, help="浏览器兜底等待秒数（默认 120）")

    f = sub.add_parser("fetch", parents=[shared], help="Fetch one or more trace IDs")
    f.add_argument("trace_ids", nargs="*", help="trace_id 列表（也可以用 --ids-file）")
    f.add_argument("--ids-file", help="id 清单文件：每行一个或空格/逗号分隔，空行与 # 注释忽略")
    f.add_argument("--sessions", nargs="*", default=[],
                   help="session_id 列表（≥10 位数字）：先按会话反查 trace 再拉取，映射落 <out>/_sessions.json")
    f.add_argument("--sessions-file", help="session_id 清单文件（格式同 --ids-file，token 须为 ≥10 位数字）")

    b = sub.add_parser("batch", parents=[shared], help="Scan report dir for trace_id lines")
    b.add_argument("--report-dir", required=True)

    d = sub.add_parser("decrypt", help="解密一个已有目录里的密文 tag（不重新拉）")
    d.add_argument("--in", dest="in_dir", required=True, help="含 <trace_id>.json 的目录（通常是 <out>/_raw）")
    d.add_argument("--out", help="输出目录（默认 <in>_plain）")
    d.add_argument("--fix", action="store_true", help="原地补解残留密文（node --fix）")
    d.add_argument("--mfa-code", help="6 位安全码")
    d.add_argument("--verify-raw", help="与原始目录对照体检")
    d.add_argument("--hydrate", action="store_true")
    d.add_argument("--hydrate-out")

    a = sub.add_parser("auth", help="凭据 / MFA 管理")
    a.add_argument("auth_cmd", choices=("set-cookie", "status", "mfa-send", "mfa-verify"))
    a.add_argument("value", nargs="?", help="set-cookie 的 JWT，或 mfa-verify 的验证码")

    return ap


def main() -> int:
    ap = build_parser()
    args = ap.parse_args()
    if getattr(args, "force", False):
        args.skip_existing = False
    if args.cmd == "fetch":
        return run_fetch(args)
    if args.cmd == "batch":
        return run_batch(args)
    if args.cmd == "decrypt":
        return run_decrypt_cmd(args)
    if args.cmd == "auth":
        return run_auth(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
