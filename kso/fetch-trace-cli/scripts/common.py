# -*- coding: utf-8 -*-
"""fetch-trace-cli 共用层：凭据/状态、kae-gf HTTP、ES 查询。

状态目录（默认 `%USERPROFILE%\\.dsh\\state\\kso-trace`，可用 `KSO_TRACE_STATE` 覆盖）：

    jwt.txt              浏览器 Cookie 里 kso_jwt_token 的值（Grafana 登录态）
    decrypt_session.json {"token": "...", "expiresAt": 1794552944}  ← MFA 换来的解密会话

刻意放在技能目录**之外**：整个技能目录可以安全拷贝/分享，不会连带泄露凭据。

JWT 解析顺序（从高到低），任何一条命中就够：
    1. 环境变量 KSO_JWT_TOKEN
    2. <state>/jwt.txt
    3. ~/.cursor/kso-tracing.env 里的 `KSO_JWT_TOKEN=` 行（兼容老用法）

接口（都要求 JWT；record-key 另要 X-Uto-Decrypt-Token，只有 JS 解密引擎用）：
    GET  /api/user                  身份自检
    GET  /license                   喂给 wasm 的 license token（172 字符）
    GET  /mfa/status                {"mfa_required": true}
    POST /mfa/send-notice           发短信验证码
    POST /mfa/verify                验证码换 decrypt_session_token（约 4 天）
    POST /api/datasources/proxy/uid/<uid>/_msearch   ES 唯一可用的检索入口
"""
from __future__ import annotations

import gzip
import io
import json
import os
import ssl
import sys
import time
import urllib.error
import urllib.request
import zlib

BASE = "https://kae-gf.kso.net"
API = "/kso-unified-tracing-server/api/v1"
ORG_ID = "43"

# --env → Grafana 数据源 / ES 索引 / 详情页 eds 参数
ENVS = {
    "test": {"uid": "afo02miovk740a", "index": "test-jaeger-span-*", "eds": "es-jaeger-test"},
    "gray": {"uid": "afo04687idvr4f", "index": "gray-jaeger-span-*", "eds": "cowork-es-jaeger-gray"},
    "prod": {"uid": "dfo04amsetlhca", "index": "prod-jaeger-span-*", "eds": "cowork-es-jaeger-prod"},
}

_STATE = os.environ.get("KSO_TRACE_STATE") or os.path.join(os.path.expanduser("~"), ".dsh", "state", "kso-trace")
ENV_FILE = os.path.join(os.path.expanduser("~"), ".cursor", "kso-tracing.env")

_CTX = ssl.create_default_context()
_HDRS = {"Accept": "application/json", "User-Agent": "Mozilla/5.0", "x-grafana-org-id": ORG_ID}


class JwtError(RuntimeError):
    """JWT 缺失 / 过期 / 被换成登录跳转。"""


class SessionError(RuntimeError):
    """decrypt session 缺失或过期（需要重新过 MFA）。"""


def ensure_utf8_stdout() -> None:
    try:
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
        sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")
    except Exception:
        pass


def state_dir() -> str:
    os.makedirs(_STATE, exist_ok=True)
    return _STATE


def state_path(name: str) -> str:
    return os.path.join(state_dir(), name)


# ---------------- 凭据 ----------------
def _read_env_file_token() -> str | None:
    if not os.path.isfile(ENV_FILE):
        return None
    try:
        with open(ENV_FILE, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line.startswith("KSO_JWT_TOKEN="):
                    token = line.split("=", 1)[1].strip().strip('"').strip("'")
                    return token or None
    except OSError:
        return None
    return None


_OVERRIDE: str | None = None


def set_override(token: str | None) -> None:
    """本次进程内强制使用该 JWT（对应 CLI --jwt），优先级最高且不落盘由调用方决定。"""
    global _OVERRIDE
    token = (token or "").strip()
    _OVERRIDE = token or None


def cookie() -> str:
    """取 JWT；三处都找不到就抛 JwtError。"""
    if _OVERRIDE:
        return _OVERRIDE
    token = (os.environ.get("KSO_JWT_TOKEN") or "").strip()
    if token:
        return token
    p = os.path.join(_STATE, "jwt.txt")
    if os.path.isfile(p):
        try:
            with open(p, encoding="ascii", errors="replace") as f:
                token = f.read().strip()
        except OSError:
            token = ""
        if token:
            return token
    token = _read_env_file_token()
    if token:
        return token
    raise JwtError("JWT missing")


def save_cookie(jwt: str) -> str:
    """JWT 同时写 <state>/jwt.txt（python 与 node 解密引擎共用）和 ~/.cursor/kso-tracing.env（兼容老用法）。"""
    jwt = (jwt or "").strip().strip('"').strip("'")
    if jwt.lower().startswith("kso_jwt_token="):
        jwt = jwt.split("=", 1)[1].strip()
    os.makedirs(_STATE, exist_ok=True)
    p = os.path.join(_STATE, "jwt.txt")
    with open(p, "w", encoding="ascii") as f:
        f.write(jwt)
    try:
        os.makedirs(os.path.dirname(ENV_FILE), exist_ok=True)
        with open(ENV_FILE, "w", encoding="utf-8") as f:
            f.write(f"KSO_JWT_TOKEN={jwt}\n")
    except OSError:
        pass
    return p


def jwt_source() -> str:
    """给 auth status 用：当前 JWT 从哪来。"""
    if (os.environ.get("KSO_JWT_TOKEN") or "").strip():
        return "env KSO_JWT_TOKEN"
    p = os.path.join(_STATE, "jwt.txt")
    if os.path.isfile(p):
        return p
    if _read_env_file_token():
        return ENV_FILE
    return "(none)"


# ---------------- HTTP ----------------
def _decode(body: bytes, enc: str | None) -> bytes:
    enc = (enc or "").lower()
    if "gzip" in enc:
        return gzip.decompress(body)
    if "deflate" in enc:
        try:
            return zlib.decompress(body)
        except Exception:
            return zlib.decompress(body, -15)
    return body


def _req(path: str, data: bytes | None = None, method: str = "GET", headers: dict | None = None,
         timeout: int = 180, auth: bool = True):
    r = urllib.request.Request(BASE + path, data=data, method=method)
    if auth:
        # 服务端即使不要求压缩也会回 gzip，必须按 Content-Encoding 手动解
        r.add_header("Cookie", "kso_jwt_token=" + cookie())
    for k, v in _HDRS.items():
        r.add_header(k, v)
    for k, v in (headers or {}).items():
        r.add_header(k, v)
    try:
        with urllib.request.urlopen(r, timeout=timeout, context=_CTX) as resp:
            return resp.status, _decode(resp.read(), resp.headers.get("Content-Encoding")), dict(resp.headers)
    except urllib.error.HTTPError as e:
        return e.code, _decode(e.read(), e.headers.get("Content-Encoding")), dict(e.headers)


def api_json(method: str, path: str, obj=None, headers: dict | None = None, timeout: int = 120):
    data = None if obj is None else json.dumps(obj).encode()
    h = {"Content-Type": "application/json"} if data else {}
    h.update(headers or {})
    st, body, _ = _req(API + path, data=data, method=method, headers=h, timeout=timeout)
    try:
        j = json.loads(body)
    except Exception:
        j = None
    return st, j, body.decode("utf-8", "replace")


def get_license() -> str:
    st, j, txt = api_json("GET", "/license")
    if st in (401, 403):
        raise JwtError(f"license HTTP {st}")
    if st != 200 or not isinstance(j, dict) or not j.get("token"):
        raise RuntimeError(f"获取 license 失败 HTTP {st}: {txt[:300]}")
    return j["token"]


def whoami():
    # 注意：身份接口在根路径 /api/user，不带 /kso-unified-tracing-server/api/v1 前缀
    st, body, _ = _req("/api/user")
    try:
        j = json.loads(body)
    except Exception:
        raise JwtError(f"HTTP {st}: {body[:200].decode('utf-8', 'replace')}")
    if st != 200 or not isinstance(j, dict):
        raise JwtError(f"HTTP {st}: {body[:200].decode('utf-8', 'replace')}")
    return j


# ---------------- ES ----------------
def es_msearch_query(env: str, body: dict, timeout: int = 180) -> list[dict]:
    """用完整 ES body 走 _msearch（session_id 反查等非 traceID 查询共用）。返回 hits 数组。"""
    cfg = ENVS[env]
    nd = json.dumps({"index": cfg["index"], "ignore_unavailable": True}) + "\n" + json.dumps(body) + "\n"
    st, raw, _ = _req(f"/api/datasources/proxy/uid/{cfg['uid']}/_msearch", data=nd.encode(), method="POST",
                      headers={"Content-Type": "application/x-ndjson"}, timeout=timeout)
    if st in (401, 403):
        raise JwtError(f"_msearch HTTP {st}: {raw[:200].decode('utf-8', 'replace')}")
    if st != 200:
        raise RuntimeError(f"_msearch HTTP {st}: {raw[:300].decode('utf-8', 'replace')}")
    head = raw[:400].lstrip().lower()
    if head.startswith(b"<!doctype") or head.startswith(b"<html") or not head:
        # 登录态失效时 Grafana 会直接回登录页 HTML（200），不能当检索结果用
        raise JwtError("_msearch 返回的是登录页而不是检索结果（JWT 失效或不是本人 org）")
    try:
        payload = json.loads(raw)
    except Exception as exc:
        raise RuntimeError(f"_msearch 返回非 JSON: {raw[:200]!r}") from exc
    if "responses" not in payload:
        # 登录态失效时 Grafana 会 302 到 portal，返回体不是 ES 结构
        raise JwtError("ES 返回的不是检索结果（登录态失效？）: " + json.dumps(payload, ensure_ascii=False)[:200])
    resp = payload["responses"][0]
    if isinstance(resp, dict) and resp.get("error"):
        raise RuntimeError("ES error: " + json.dumps(resp["error"], ensure_ascii=False)[:400])
    return ((resp.get("hits") or {}).get("hits") or [])


def es_msearch(env: str, trace_ids: list[str], size: int = 10000,
               must_not: list | None = None, timeout: int = 180) -> list[dict]:
    """ES 只允许 POST /_msearch（/_search 对 gf_viewer 是 403）。按 traceID 检索，返回 hits 数组。"""
    query: dict = {"bool": {"filter": [{"terms": {"traceID": list(trace_ids)}}]}}
    if must_not:
        query["bool"]["must_not"] = must_not
    body = {"size": size, "query": query, "sort": [{"startTime": {"unmapped_type": "long"}}]}
    return es_msearch_query(env, body, timeout=timeout)


# ---------------- decrypt session（MFA） ----------------
def session_remaining() -> int:
    """返回剩余秒数；没有会话返回 0。"""
    p = os.path.join(_STATE, "decrypt_session.json")
    if not os.path.isfile(p):
        return 0
    try:
        with open(p, encoding="utf-8") as f:
            j = json.load(f)
        return max(0, int(j.get("expiresAt") or 0) - int(time.time()))
    except Exception:
        return 0


def load_session() -> dict:
    p = os.path.join(_STATE, "decrypt_session.json")
    if not os.path.isfile(p):
        raise SessionError(
            "缺少 decrypt session（MFA 未验证）。先运行：\n"
            "  python scripts/trace_fetch.py auth mfa-send\n"
            "  python scripts/trace_fetch.py auth mfa-verify <验证码>\n"
            "（或在 fetch 时直接加 --mfa-code <验证码>，脚本会自己走这两步）")
    with open(p, encoding="utf-8") as f:
        j = json.load(f)
    if int(j.get("expiresAt") or 0) < time.time():
        raise SessionError(
            "decrypt session 已过期（%s），重新走 mfa-send / mfa-verify"
            % time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(int(j.get("expiresAt") or 0))))
    return j


def save_session(token: str, expires_at: int) -> str:
    os.makedirs(_STATE, exist_ok=True)
    p = os.path.join(_STATE, "decrypt_session.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"token": token, "expiresAt": int(expires_at)}, f)
    return p


def mfa_send() -> str:
    st, j, txt = api_json("POST", "/mfa/send-notice", {})
    if st == 401:
        raise JwtError(f"MFA 发码失败 HTTP {st}（JWT 过期？）: {txt[:200]}")
    return f"HTTP {st} {json.dumps(j, ensure_ascii=False) if j else txt[:300]}"


def mfa_verify(code: str) -> tuple[str, int]:
    st, j, txt = api_json("POST", "/mfa/verify", {"code": str(code).strip()})
    if st in (401, 403):
        raise JwtError(f"MFA 校验 HTTP {st}: {txt[:200]}")
    if st != 200 or not isinstance(j, dict) or not j.get("decrypt_session_token"):
        raise SessionError(f"MFA 校验失败 HTTP {st}: {txt[:300]}")
    token = j["decrypt_session_token"]
    exp = int(j.get("expires_at") or (time.time() + 3 * 86400))
    save_session(token, exp)
    return token, exp
