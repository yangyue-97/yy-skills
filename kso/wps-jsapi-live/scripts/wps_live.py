#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""wps_live — 通过 wps_driver 命名管道，在本机 WPS 进程内执行原生 JSAPI。

通道：
    \\.\pipe\wpsdriverlocal_<APP>_<pid>
    HTTP/1.1 报文分帧：POST /session → POST /session/<id>/execute/script/evaluate → DELETE /session/<id>

特点：
    - JS 直接跑在 WPS 进程内的 V8 中，与线上 client_execute_wps_jsapi_v8 同一条通道；
    - 端到端异步重叠 I/O（OVERLAPPED）超时控制，避免模态弹窗/死循环永久挂死；
    - 多实例防误伤：存在多个活动文档进程时拒绝盲选，支持 --pid / --doc / --expect-doc；
    - 跨机器共享配置：自动读取 %USERPROFILE%\.config\cowork-skills\env.local.json 的 repos.kwpsapiex_src。

退出码：0 成功；1 执行/参数失败；2 环境/管道不可用。
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import locale
import os
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any

PIPE_TEMPLATE = r"\\.\pipe\wpsdriverlocal_{app}_{index}"
DEFAULT_APP = "WPS"
DEFAULT_TIMEOUT_MS = 20_000
CHUNK = 60_000
LIB_GVAR = "globalThis.__wps_live_lib"
HASH_GVAR = "globalThis.__wps_live_hash"
DEFAULT_SHARED_CONFIG = Path.home() / ".config" / "cowork-skills" / "env.local.json"

ERROR_IO_PENDING = 997
ERROR_BROKEN_PIPE = 109
ERROR_MORE_DATA = 234

APP_IMAGES = {
    "WPS": "wps.exe",
    "ET": "et.exe",
    "WPP": "wpp.exe",
    "PDF": "wpspdf.exe",
}

SKIP_SEARCH_DIRS = {
    ".git",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    "dist",
    "out",
    "wps_build",
}

# 兼容 WPS（文字）/ ET（表格）/ WPP（演示）的统一探针
PROBE_JS = (
    "(function(){try{"
    "var d=Application.ActiveDocument||Application.ActiveWorkbook||Application.ActivePresentation;"
    "var c=Application.Documents||Application.Workbooks||Application.Presentations;"
    "return JSON.stringify({doc:d?String(d.Name):'',count:c?Number(c.Count):0});"
    "}catch(e){return JSON.stringify({doc:'',count:0});}})()"
)


class LiveError(RuntimeError):
    """脚本或业务层面的失败，消息直接给人看。"""


class PipeUnavailableError(OSError):
    """命名管道连接/传输层不可用（退出码 2）。"""


# ---------------------------------------------------------------------------
# 共享配置与安全路径辅助
# ---------------------------------------------------------------------------


def _safe_is_file(path: Path | None) -> bool:
    if not path:
        return False
    try:
        return path.is_file()
    except OSError:
        return False


def _safe_is_dir(path: Path | None) -> bool:
    if not path:
        return False
    try:
        return path.is_dir()
    except OSError:
        return False


def _expand_path(raw: str | None) -> Path | None:
    if not raw or not str(raw).strip():
        return None
    expanded = os.path.expandvars(os.path.expanduser(str(raw).strip()))
    return Path(expanded)


def load_shared_config(config_path: str | None = None) -> dict[str, Any]:
    raw = config_path or os.environ.get("COWORK_SKILLS_CONFIG")
    cfg_path = _expand_path(raw) if raw else DEFAULT_SHARED_CONFIG
    if not _safe_is_file(cfg_path):
        return {}
    try:
        return json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    except Exception:
        return {}


def _bounded_find_wps_js(root: Path, max_depth: int = 5) -> Path | None:
    root_depth = len(root.parts)
    try:
        for dirpath, dirnames, filenames in os.walk(root):
            cur = Path(dirpath)
            depth = len(cur.parts) - root_depth
            dirnames[:] = [
                d
                for d in dirnames
                if d not in SKIP_SEARCH_DIRS and not d.startswith(".bak")
            ]
            if cur.name.lower() == "kwpsapiex" and "wps.js" in filenames:
                return cur / "wps.js"
            if depth >= max_depth:
                dirnames[:] = []
    except OSError:
        return None
    return None


def discover_inject_path(config_path: str | None = None) -> Path | None:
    # 1. Explicit environment variable
    env = os.environ.get("WPS_KWPSAPIEX") or os.environ.get("WPS_LIVE_INJECT")
    if env:
        p = _expand_path(env)
        if _safe_is_file(p):
            return p

    # 2. Shared cowork-skills env.local.json (repos.kwpsapiex_src)
    cfg = load_shared_config(config_path)
    repos = cfg.get("repos") if isinstance(cfg, dict) else None
    if isinstance(repos, dict):
        src_dir = _expand_path(repos.get("kwpsapiex_src"))
        if src_dir:
            cand = src_dir / "wps.js" if _safe_is_dir(src_dir) else src_dir
            if _safe_is_file(cand):
                return cand

    # 3. Bounded search in declared workspace roots
    for key in ("WPS_WORKSPACE_ROOTS", "CURSOR_WORKSPACE_ROOTS"):
        for part in re.split(r"[;|]", os.environ.get(key, "")):
            p = _expand_path(part)
            if not _safe_is_dir(p):
                continue
            hit = _bounded_find_wps_js(p)
            if hit:
                return hit
    return None


def _sha256_short(path: Path) -> str | None:
    if not _safe_is_file(path):
        return None
    try:
        text = path.read_text(encoding="utf-8-sig")
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
    except OSError:
        return None


def inspect_deployed_wps_js(config_path: str | None = None) -> list[dict[str, Any]]:
    """可选对比：读取 env.local.json 中的跟包与下发池 kwpsapiex/wps.js 哈希。"""
    cfg = load_shared_config(config_path)
    if not cfg:
        return []
    wps_cfg = cfg.get("wps") or {}
    results: list[dict[str, Any]] = []

    # Check addon_pool_root/*/kwpsapiex_*/wps.js
    pool_root = _expand_path(wps_cfg.get("addon_pool_root"))
    if _safe_is_dir(pool_root):
        try:
            for arch_dir in sorted(pool_root.iterdir()):
                if not _safe_is_dir(arch_dir):
                    continue
                for child in sorted(arch_dir.iterdir()):
                    if _safe_is_dir(child) and child.name.lower().startswith("kwpsapiex_"):
                        wj = child / "wps.js"
                        if _safe_is_file(wj):
                            results.append(
                                {
                                    "kind": f"pool:{arch_dir.name}/{child.name}",
                                    "path": str(wj),
                                    "hash": _sha256_short(wj),
                                }
                            )
        except OSError:
            pass
    return results


# ---------------------------------------------------------------------------
# 进程发现（tasklist 优先，失败退回 EnumProcesses）
# ---------------------------------------------------------------------------


def _pids_via_tasklist(image: str) -> list[int]:
    enc = locale.getpreferredencoding(False) or "utf-8"
    out = subprocess.run(
        ["tasklist", "/FI", f"IMAGENAME eq {image}", "/FO", "CSV", "/NH"],
        capture_output=True,
        text=True,
        encoding=enc,
        errors="ignore",
        timeout=10,
    )
    if out.returncode != 0:
        raise OSError(out.stderr.strip() or "tasklist failed")
    pids: list[int] = []
    for row in csv.reader(io.StringIO(out.stdout)):
        if len(row) >= 2 and row[0].strip().lower() == image.lower():
            try:
                pids.append(int(row[1].strip()))
            except ValueError:
                continue
    return pids


def _pids_via_win32(image: str) -> list[int]:
    import win32api
    import win32con
    import win32process

    pids: list[int] = []
    for pid in win32process.EnumProcesses():
        try:
            handle = win32api.OpenProcess(
                win32con.PROCESS_QUERY_INFORMATION | win32con.PROCESS_VM_READ,
                False,
                pid,
            )
            try:
                exe = win32process.GetModuleFileNameEx(handle, 0)
            finally:
                win32api.CloseHandle(handle)
        except Exception:
            continue
        if Path(exe).name.lower() == image.lower():
            pids.append(int(pid))
    return pids


def app_pids(app: str = DEFAULT_APP) -> list[int]:
    image = APP_IMAGES.get(app.upper(), "wps.exe")
    try:
        return _pids_via_tasklist(image)
    except Exception:
        try:
            return _pids_via_win32(image)
        except Exception as exc:
            raise LiveError(f"无法枚举 {image} 进程：{exc}") from exc


# ---------------------------------------------------------------------------
# 管道传输（HTTP/1.1 + Content-Length + OVERLAPPED 端到端超时）
# ---------------------------------------------------------------------------


def pipe_name(app: str, pid: int) -> str:
    return PIPE_TEMPLATE.format(app=app.upper(), index=pid)


def build_request(method: str, path: str, body: Any = None) -> bytes:
    raw = json.dumps(body if body is not None else {}, ensure_ascii=False)
    data = raw.encode("utf-8")
    head = (
        f"{method} {path} HTTP/1.1\r\n"
        f"Content-Type: application/json\r\n"
        f"Content-Length: {len(data)}\r\n"
        f"Connection: close\r\n\r\n"
    )
    return head.encode("utf-8") + data


def _remaining_ms(deadline: float) -> int:
    rem = int((deadline - time.monotonic()) * 1000)
    if rem <= 0:
        raise LiveError("管道读写超时（WPS 可能弹出模态对话框或脚本执行时间超出 --timeout-ms）")
    return rem


def _overlapped_write(handle: Any, data: bytes, deadline: float) -> None:
    import pywintypes
    import win32event
    import win32file

    ov = pywintypes.OVERLAPPED()
    ov.hEvent = win32event.CreateEvent(None, True, False, None)
    try:
        try:
            hr, _ = win32file.WriteFile(handle, data, ov)
        except pywintypes.error as exc:
            if exc.winerror != ERROR_IO_PENDING:
                raise
            hr = ERROR_IO_PENDING
        if hr == ERROR_IO_PENDING:
            wait = win32event.WaitForSingleObject(ov.hEvent, _remaining_ms(deadline))
            if wait == win32event.WAIT_TIMEOUT:
                win32file.CancelIo(handle)
                raise LiveError("管道写入超时（WPS 进程无响应或正被模态弹窗阻塞）")
            win32file.GetOverlappedResult(handle, ov, True)
    finally:
        win32file.CloseHandle(ov.hEvent)


def _overlapped_read(handle: Any, nbytes: int, deadline: float) -> bytes:
    import pywintypes
    import win32event
    import win32file

    ov = pywintypes.OVERLAPPED()
    ov.hEvent = win32event.CreateEvent(None, True, False, None)
    buf = win32file.AllocateReadBuffer(nbytes)
    try:
        try:
            hr, _ = win32file.ReadFile(handle, buf, ov)
        except pywintypes.error as exc:
            if exc.winerror == ERROR_BROKEN_PIPE:
                return b""
            if exc.winerror != ERROR_IO_PENDING:
                raise
            hr = ERROR_IO_PENDING

        if hr == ERROR_IO_PENDING:
            wait = win32event.WaitForSingleObject(ov.hEvent, _remaining_ms(deadline))
            if wait == win32event.WAIT_TIMEOUT:
                win32file.CancelIo(handle)
                raise LiveError("管道读取超时（脚本执行超时或 WPS 弹出模态对话框，可增大 --timeout-ms）")
            try:
                nread = win32file.GetOverlappedResult(handle, ov, True)
            except pywintypes.error as exc:
                if exc.winerror == ERROR_BROKEN_PIPE:
                    return b""
                raise
        else:
            nread = win32file.GetOverlappedResult(handle, ov, False)
        return bytes(buf[:nread])
    finally:
        win32file.CloseHandle(ov.hEvent)


def _read_response(handle: Any, deadline: float) -> str:
    buf = b""
    sep_idx = -1
    while sep_idx < 0:
        chunk = _overlapped_read(handle, 4096, deadline)
        if not chunk:
            break
        buf += chunk
        sep_idx = buf.find(b"\r\n\r\n")

    if sep_idx < 0:
        raise LiveError(f"管道响应缺少 HTTP 头分隔符（已收 {len(buf)} 字节）")

    header_bytes = buf[:sep_idx]
    body = buf[sep_idx + 4 :]

    length: int | None = None
    for line in header_bytes.decode("utf-8", "replace").splitlines():
        if line.lower().startswith("content-length:"):
            try:
                length = int(line.split(":", 1)[1].strip())
            except ValueError:
                length = None
            break

    if length is not None:
        while len(body) < length:
            need = min(65536, length - len(body))
            chunk = _overlapped_read(handle, need, deadline)
            if not chunk:
                break
            body += chunk
        if len(body) < length:
            raise LiveError(f"管道响应截断（期望 {length} 字节，实收 {len(body)} 字节）")
        body = body[:length]
    else:
        while True:
            chunk = _overlapped_read(handle, 65536, deadline)
            if not chunk:
                break
            body += chunk

    return body.decode("utf-8", "replace")


def send(pipe: str, request: bytes, timeout_ms: int = DEFAULT_TIMEOUT_MS) -> dict[str, Any]:
    import pywintypes
    import win32file
    import win32pipe

    deadline = time.monotonic() + max(timeout_ms, 500) / 1000.0
    try:
        win32pipe.WaitNamedPipe(pipe, max(timeout_ms, 500))
        handle = win32file.CreateFile(
            pipe,
            win32file.GENERIC_READ | win32file.GENERIC_WRITE,
            0,
            None,
            win32file.OPEN_EXISTING,
            win32file.FILE_FLAG_OVERLAPPED,
            None,
        )
    except pywintypes.error as exc:
        raise PipeUnavailableError(exc.args[0], exc.args[2] or str(exc)) from exc

    try:
        _overlapped_write(handle, request, deadline)
        raw = _read_response(handle, deadline)
    except pywintypes.error as exc:
        raise PipeUnavailableError(exc.args[0], exc.args[2] or str(exc)) from exc
    finally:
        win32file.CloseHandle(handle)

    if not raw.strip():
        return {"isSuccess": True, "value": None}
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise LiveError(f"回执不是 JSON（驱动版本不匹配？）：{raw[:300]}") from exc


class DriverSession:
    """复用单个 wps_driver session，退出时尽力清理。"""

    def __init__(self, pid: int, app: str = DEFAULT_APP, timeout_ms: int = DEFAULT_TIMEOUT_MS):
        self.pid = pid
        self.app = app
        self.timeout_ms = timeout_ms
        self.pipe = pipe_name(app, pid)
        self.sid: str | None = None

    def __enter__(self) -> "DriverSession":
        sess = send(self.pipe, build_request("POST", "/session", {}), self.timeout_ms)
        if not sess.get("isSuccess"):
            raise LiveError(f"创建 session 失败：{json.dumps(sess, ensure_ascii=False)[:300]}")
        sid = (sess.get("value") or {}).get("sessionId")
        if not sid:
            raise LiveError(f"sessionId 缺失：{json.dumps(sess, ensure_ascii=False)[:300]}")
        self.sid = str(sid)
        return self

    def execute(
        self,
        suffix: str,
        body: Any = None,
        *,
        method: str = "POST",
        timeout_ms: int | None = None,
    ) -> dict[str, Any]:
        if not self.sid:
            raise LiveError("DriverSession 未初始化")
        return send(
            self.pipe,
            build_request(method, f"/session/{self.sid}{suffix}", body),
            timeout_ms if timeout_ms is not None else self.timeout_ms,
        )

    def eval_raw(self, script: str, timeout_ms: int | None = None) -> dict[str, Any]:
        return self.execute("/execute/script/evaluate", {"script": script}, timeout_ms=timeout_ms)

    def __exit__(self, exc_type, exc, tb) -> None:
        if not self.sid:
            return
        try:
            send(self.pipe, build_request("DELETE", f"/session/{self.sid}", {}), 2_000)
        except Exception:
            pass
        self.sid = None


def call(
    pid: int,
    suffix: str,
    body: Any = None,
    *,
    app: str = DEFAULT_APP,
    method: str = "POST",
    timeout_ms: int = DEFAULT_TIMEOUT_MS,
) -> dict[str, Any]:
    with DriverSession(pid, app=app, timeout_ms=timeout_ms) as sess:
        return sess.execute(suffix, body, method=method, timeout_ms=timeout_ms)


# ---------------------------------------------------------------------------
# 目标定位（含多实例防误伤）
# ---------------------------------------------------------------------------


def _parse_probe_value(raw: Any) -> tuple[str, int]:
    if isinstance(raw, str):
        try:
            obj = json.loads(raw)
            if isinstance(obj, dict):
                return str(obj.get("doc") or "").strip(), int(obj.get("count") or 0)
        except (json.JSONDecodeError, ValueError):
            pass
        return raw.strip().strip('"'), 0
    return "", 0


def probe_detail(pid: int, app: str = DEFAULT_APP, timeout_ms: int = 3_000) -> dict[str, Any]:
    """探查单个 pid，永不因单个异常进程抛错打断全局扫描。"""
    try:
        r = call(pid, "/execute/script/evaluate", {"script": PROBE_JS}, app=app, timeout_ms=timeout_ms)
    except (OSError, LiveError) as exc:
        return {"pid": pid, "pipe": False, "doc": "", "doc_count": 0, "error": str(exc)}
    if not r.get("isSuccess"):
        return {
            "pid": pid,
            "pipe": False,
            "doc": "",
            "doc_count": 0,
            "error": json.dumps(r, ensure_ascii=False)[:200],
        }
    doc, count = _parse_probe_value(r.get("value"))
    return {"pid": pid, "pipe": True, "doc": doc, "doc_count": count}


def discover(app: str = DEFAULT_APP, timeout_ms: int = 3_000) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for pid in app_pids(app):
        info = probe_detail(pid, app, timeout_ms)
        if info["pipe"]:
            found.append({"pid": info["pid"], "doc": info["doc"], "doc_count": info["doc_count"]})
    return found


def pick_pid(
    explicit: int | None,
    app: str,
    doc_filter: str | None = None,
) -> tuple[int, str]:
    """定位目标 (pid, active_document)；多活动文档进程时拒绝盲选。"""
    if explicit:
        info = probe_detail(explicit, app)
        if not info["pipe"]:
            raise PipeUnavailableError(f"指定 pid={explicit} 管道不可达：{info.get('error', '')}")
        return explicit, info["doc"]

    env_pid = os.environ.get("WPS_LIVE_PID")
    if env_pid and env_pid.strip().isdigit():
        pid = int(env_pid.strip())
        info = probe_detail(pid, app)
        if not info["pipe"]:
            raise PipeUnavailableError(f"环境变量 WPS_LIVE_PID={pid} 管道不可达：{info.get('error', '')}")
        return pid, info["doc"]

    found = discover(app)
    if not found:
        raise LiveError(
            f"没有可用目标：{app} 进程不存在，或管道不可达。\n"
            f"  ① 确认 WPS 已启动（需要带 wps_driver 的内部/考试构建）\n"
            f"  ② 若在沙箱内运行报 WinError 5，需放行管道访问（BypassSandbox）\n"
            f"  ③ 运行 ps 查看现状，多实例时用 --pid 或 --doc 指定"
        )

    if doc_filter:
        key = doc_filter.lower()
        matched = [f for f in found if key in f["doc"].lower()]
        if len(matched) == 1:
            return matched[0]["pid"], matched[0]["doc"]
        if not matched:
            cands = ", ".join(f"pid={f['pid']}({f['doc'] or '无文档'})" for f in found)
            raise LiveError(f"未找到文档名包含 {doc_filter!r} 的进程；当前可达：{cands}")
        cands = ", ".join(f"pid={f['pid']}({f['doc']})" for f in matched)
        raise LiveError(f"多个进程匹配 --doc {doc_filter!r}：{cands}；请用 --pid 精确指定")

    with_doc = [f for f in found if f["doc"]]
    if len(with_doc) == 1:
        return with_doc[0]["pid"], with_doc[0]["doc"]
    if len(with_doc) > 1:
        cands = "; ".join(f"pid={f['pid']} doc={f['doc']!r}" for f in with_doc)
        raise LiveError(
            f"检测到 {len(with_doc)} 个打开文档的 {app} 进程（为防误改用户真实文档，拒绝盲选）：{cands}\n"
            "请显式传入 --pid <pid> 或 --doc <文档名子串>"
        )
    if len(found) == 1:
        return found[0]["pid"], found[0]["doc"]
    cands = ", ".join(str(f["pid"]) for f in found)
    raise LiveError(f"检测到多个无活动文档的 {app} 进程（pids={cands}），请用 --pid 显式指定")


# ---------------------------------------------------------------------------
# JS 执行与库注入封装
# ---------------------------------------------------------------------------


def _js_string(text: str) -> str:
    """JSON 字符串 → JS 字面量，转义 U+2028/2029。"""
    s = json.dumps(text, ensure_ascii=False)
    return s.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def _lib_hash(src: str) -> str:
    return hashlib.sha256(src.encode("utf-8")).hexdigest()[:16]


def build_eval_script(user_code: str, use_lib: bool = True) -> str:
    """同步 IIFE 包装：当 use_lib=True 且进程内已注入库时自动拼接库源码。"""
    code = _js_string(user_code)
    lib_flag = "true" if use_lib else "false"
    return (
        "(function(){"
        "  try {"
        f"    var useLib = {lib_flag};"
        f"    var hasLib = useLib && typeof {HASH_GVAR} === 'string' && {HASH_GVAR}.length > 0;"
        f"    var src = hasLib ? String({LIB_GVAR} || '') : '';"
        f"    var body = src + '\\n' + {code};"
        "    var fn = new Function('return (function(){\\n' + body + '\\n})()');"
        "    var v = fn();"
        "    var out;"
        "    try { out = JSON.stringify({ ok: true, result: v === undefined ? null : v }); }"
        "    catch (e) { out = JSON.stringify({ ok: true, result: String(v) }); }"
        "    return out;"
        "  } catch (e) {"
        "    return JSON.stringify({ ok: false, error: String((e && e.message) || e),"
        "                            stack: String((e && e.stack) || '') });"
        "  }"
        "})()"
    )


def ensure_lib_in_session(
    sess: DriverSession,
    lib_path: str | Path,
    *,
    force: bool = False,
    timeout_ms: int = DEFAULT_TIMEOUT_MS,
) -> dict[str, Any]:
    """在已有 session 内原子注入库源码（临时缓冲拼接 + 原子切换，避免并发污染）。"""
    path = Path(lib_path)
    if not _safe_is_file(path):
        raise LiveError(f"注入文件不存在：{path}")
    src = path.read_text(encoding="utf-8-sig")
    digest = _lib_hash(src)

    if not force:
        cur = sess.eval_raw(f"String({HASH_GVAR} || '')", timeout_ms=timeout_ms)
        if cur.get("isSuccess") and str(cur.get("value") or "").strip('"') == digest:
            return {
                "injected": False,
                "cached": True,
                "hash": digest,
                "chars": len(src),
                "path": str(path),
            }

    buf_var = f"globalThis.__wps_live_buf_{uuid.uuid4().hex[:8]}"
    init = sess.eval_raw(f"{buf_var} = ''; String({buf_var}.length)", timeout_ms=timeout_ms)
    if not init.get("isSuccess"):
        raise LiveError(f"初始化注入缓冲失败：{json.dumps(init, ensure_ascii=False)[:300]}")

    try:
        for i in range(0, len(src), CHUNK):
            part = src[i : i + CHUNK]
            script = f"{buf_var} += {_js_string(part)}; String({buf_var}.length)"
            r = sess.eval_raw(script, timeout_ms=timeout_ms)
            if not r.get("isSuccess"):
                raise LiveError(f"分块注入失败（偏移 {i}）：{json.dumps(r, ensure_ascii=False)[:300]}")

        commit_js = (
            f"{LIB_GVAR} = {buf_var}; "
            f"{HASH_GVAR} = {_js_string(digest)}; "
            f"delete {buf_var}; "
            f"String({LIB_GVAR}.length)"
        )
        done = sess.eval_raw(commit_js, timeout_ms=timeout_ms)
        if not done.get("isSuccess"):
            raise LiveError(f"提交注入库失败：{json.dumps(done, ensure_ascii=False)[:300]}")
    except Exception:
        try:
            sess.eval_raw(f"delete {buf_var}; 'cleaned'", timeout_ms=2_000)
        except Exception:
            pass
        raise

    return {
        "injected": True,
        "cached": False,
        "hash": digest,
        "chars": len(src),
        "path": str(path),
        "verified": True,
    }


def ensure_lib(
    pid: int,
    lib_path: str | Path,
    *,
    app: str = DEFAULT_APP,
    force: bool = False,
    timeout_ms: int = DEFAULT_TIMEOUT_MS,
) -> dict[str, Any]:
    with DriverSession(pid, app=app, timeout_ms=timeout_ms) as sess:
        return ensure_lib_in_session(sess, lib_path, force=force, timeout_ms=timeout_ms)


def evaluate(
    pid: int,
    code: str,
    *,
    app: str = DEFAULT_APP,
    inject: str | Path | None = None,
    force: bool = False,
    use_lib: bool = True,
    expect_doc: str | None = None,
    timeout_ms: int = DEFAULT_TIMEOUT_MS,
) -> dict[str, Any]:
    """在单次 DriverSession 内完成文档核对、按需注入与 JS 执行。"""
    with DriverSession(pid, app=app, timeout_ms=timeout_ms) as sess:
        # Probe active document right before running user code
        p_res = sess.eval_raw(PROBE_JS, timeout_ms=min(timeout_ms, 5_000))
        active_doc, doc_count = _parse_probe_value(p_res.get("value")) if p_res.get("isSuccess") else ("", 0)

        if expect_doc and expect_doc.lower() not in active_doc.lower():
            raise LiveError(
                f"文档安全校验失败：期望包含 {expect_doc!r}，但 pid={pid} 当前活动文档为 {active_doc!r}（已中止执行）"
            )

        out: dict[str, Any] = {
            "pid": pid,
            "active_document": active_doc,
            "doc_count": doc_count,
        }

        if inject:
            out["inject"] = ensure_lib_in_session(sess, inject, force=force, timeout_ms=timeout_ms)

        r = sess.eval_raw(build_eval_script(code, use_lib=use_lib), timeout_ms=timeout_ms)
        if not r.get("isSuccess"):
            raise LiveError(f"执行失败（驱动层）：{json.dumps(r, ensure_ascii=False)[:500]}")

        raw = r.get("value")
        parsed: dict[str, Any]
        if isinstance(raw, str):
            try:
                parsed = json.loads(raw)
                if not isinstance(parsed, dict):
                    parsed = {"ok": True, "result": parsed}
            except json.JSONDecodeError:
                parsed = {"ok": True, "result": raw}
        else:
            parsed = {"ok": True, "result": raw}

        err = str(parsed.get("error", ""))
        if not parsed.get("ok") and "await" in err:
            parsed["hint"] = "该通道同步执行，不支持 await/Promise；请改写成同步写法"

        out.update(parsed)
        return out


# ---------------------------------------------------------------------------
# 可选：用 COM 打开/关闭文档（COM 只做文档生命周期，不执行 JS）
# ---------------------------------------------------------------------------


def open_document(
    path: str,
    app: str = DEFAULT_APP,
    *,
    read_only: bool = False,
    timeout_ms: int = DEFAULT_TIMEOUT_MS,
) -> dict[str, Any]:
    try:
        import win32com.client as win32
    except ImportError as exc:
        raise LiveError("需要 pywin32 才能用 COM 打开文档：pip install pywin32") from exc

    target = Path(path).resolve()
    if not _safe_is_file(target):
        raise LiveError(f"文件不存在：{target}")

    app_u = app.upper()
    if app_u == "ET":
        com = win32.Dispatch("ket.Application")
        com.Visible = True
        doc = com.Workbooks.Open(str(target), ReadOnly=read_only)
        doc.Activate()
    elif app_u == "WPP":
        com = win32.Dispatch("kwpp.Application")
        com.Visible = True
        doc = com.Presentations.Open(str(target), ReadOnly=read_only)
        doc.NewWindow() if hasattr(doc, "NewWindow") else None
    else:
        com = win32.Dispatch("kwps.Application")
        com.Visible = True
        doc = com.Documents.Open(str(target), ReadOnly=read_only)
        doc.Activate()

    deadline = time.monotonic() + max(timeout_ms, 3_000) / 1000.0
    found: list[dict[str, Any]] = []
    matched_pid: int | None = None
    while time.monotonic() < deadline:
        found = discover(app_u, timeout_ms=2_000)
        match = [f for f in found if f["doc"].lower() == target.name.lower()]
        if match:
            matched_pid = match[0]["pid"]
            break
        time.sleep(0.5)

    if matched_pid is None and found:
        matched_pid = found[0]["pid"]

    return {
        "ok": matched_pid is not None,
        "file": str(target),
        "read_only": read_only,
        "pid": matched_pid,
        "targets": found,
    }


def close_document(
    pid: int,
    app: str = DEFAULT_APP,
    *,
    save: bool = False,
    expect_doc: str | None = None,
    timeout_ms: int = DEFAULT_TIMEOUT_MS,
) -> dict[str, Any]:
    app_u = app.upper()
    if app_u == "ET":
        js = f"var d=Application.ActiveWorkbook; if(!d) return {{closed:false}}; var n=d.Name; d.Close({'true' if save else 'false'}); return {{closed:true, name:n}};"
    elif app_u == "WPP":
        js = "var d=Application.ActivePresentation; if(!d) return {closed:false}; var n=d.Name; d.Close(); return {closed:true, name:n};"
    else:
        save_arg = "-1" if save else "0"
        js = f"var d=Application.ActiveDocument; if(!d) return {{closed:false}}; var n=d.Name; d.Close({save_arg}); return {{closed:true, name:n}};"
    return evaluate(
        pid,
        js,
        app=app_u,
        use_lib=False,
        expect_doc=expect_doc,
        timeout_ms=timeout_ms,
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _emit(obj: Any, out_path: str | None = None) -> None:
    text = json.dumps(obj, ensure_ascii=False, indent=2)
    if out_path:
        p = Path(out_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text + "\n", encoding="utf-8")
    print(text)


def cmd_ps(args: argparse.Namespace) -> int:
    t0 = time.monotonic()
    pids = app_pids(args.app)
    rows = []
    for pid in pids:
        info = probe_detail(pid, args.app)
        row: dict[str, Any] = {
            "pid": pid,
            "pipe": info["pipe"],
            "active_document": info["doc"] or None,
            "doc_count": info["doc_count"],
        }
        if info.get("error"):
            row["error"] = info["error"]
        rows.append(row)
    pipe_ok = any(r["pipe"] for r in rows)
    _emit(
        {
            "ok": pipe_ok,
            "app": args.app,
            "processes": rows,
            "count": len(rows),
            "elapsed_ms": int((time.monotonic() - t0) * 1000),
        }
    )
    return 0 if pipe_ok else 2


def cmd_check(args: argparse.Namespace) -> int:
    t0 = time.monotonic()
    report: dict[str, Any] = {"app": args.app, "pipe_ok": False}
    try:
        found = discover(args.app)
        report["targets"] = found
        if found:
            report["pipe_ok"] = True
            with_doc = [f for f in found if f["doc"]]
            sel = (with_doc or found)[0]
            report["selected_pid"] = sel["pid"]
            report["active_document"] = sel["doc"]
            report["multi_doc_warning"] = len(with_doc) > 1
            loaded = call(
                sel["pid"],
                "/execute/script/evaluate",
                {"script": f"String({HASH_GVAR} || '')"},
                app=args.app,
                timeout_ms=min(args.timeout_ms, 5_000),
            )
            report["injected_lib_hash"] = str(loaded.get("value") or "").strip('"') or None
        else:
            report["error"] = "没有可达的 wps_driver 管道（WPS 未启动、构建不带驱动，或沙箱拦截 WinError 5）"
    except Exception as exc:
        report["error"] = str(exc)

    lib = Path(args.inject) if args.inject else discover_inject_path(args.config)
    report["inject"] = str(lib) if lib else None
    report["inject_hash"] = _sha256_short(lib) if lib else None
    deployed = inspect_deployed_wps_js(args.config)
    if deployed:
        report["deployed_wps_js"] = deployed
    report["ok"] = bool(report["pipe_ok"])
    report["elapsed_ms"] = int((time.monotonic() - t0) * 1000)
    _emit(report)
    return 0 if report["ok"] else 2


def cmd_eval(args: argparse.Namespace) -> int:
    t0 = time.monotonic()
    code = read_code(args)
    if not code.strip():
        raise LiveError("代码为空")
    pid, _ = pick_pid(args.pid, args.app, doc_filter=args.doc)
    lib = Path(args.inject) if args.inject else (discover_inject_path(args.config) if args.auto_inject else None)
    if args.auto_inject and not lib:
        raise LiveError(
            "已指定 --auto-inject 但未发现 kwpsapiex/wps.js；"
            "请配置 env.local.json 的 repos.kwpsapiex_src、设置 WPS_KWPSAPIEX 或显式传 --inject"
        )
    out = evaluate(
        pid,
        code,
        app=args.app,
        inject=lib,
        force=args.force_inject,
        use_lib=not args.no_lib,
        expect_doc=args.expect_doc,
        timeout_ms=args.timeout_ms,
    )
    out["elapsed_ms"] = int((time.monotonic() - t0) * 1000)
    _emit(out, out_path=args.out)
    return 0 if out.get("ok") else 1


def cmd_inject(args: argparse.Namespace) -> int:
    t0 = time.monotonic()
    pid, active_doc = pick_pid(args.pid, args.app, doc_filter=args.doc)
    lib = Path(args.inject) if args.inject else discover_inject_path(args.config)
    if not lib:
        raise LiveError(
            "未指定库文件：请传 --inject、配置 env.local.json 的 repos.kwpsapiex_src，或设置 WPS_KWPSAPIEX"
        )
    res = ensure_lib(pid, lib, app=args.app, force=args.force_inject, timeout_ms=args.timeout_ms)
    res.update(
        {
            "ok": True,
            "pid": pid,
            "active_document": active_doc,
            "elapsed_ms": int((time.monotonic() - t0) * 1000),
        }
    )
    _emit(res)
    return 0


def cmd_open(args: argparse.Namespace) -> int:
    t0 = time.monotonic()
    res = open_document(args.file, args.app, read_only=args.read_only, timeout_ms=args.timeout_ms)
    res["elapsed_ms"] = int((time.monotonic() - t0) * 1000)
    _emit(res)
    return 0 if res.get("ok") else 2


def cmd_close(args: argparse.Namespace) -> int:
    t0 = time.monotonic()
    pid, _ = pick_pid(args.pid, args.app, doc_filter=args.doc)
    res = close_document(
        pid,
        args.app,
        save=args.save,
        expect_doc=args.expect_doc,
        timeout_ms=args.timeout_ms,
    )
    res["elapsed_ms"] = int((time.monotonic() - t0) * 1000)
    _emit(res)
    return 0 if res.get("ok") else 1


def read_code(args: argparse.Namespace) -> str:
    if args.code is not None:
        return args.code
    if args.file:
        return Path(args.file).read_text(encoding="utf-8-sig")
    if not sys.stdin.isatty():
        return sys.stdin.read()
    raise LiveError("请用 --code / --file / stdin 提供 JS 代码")


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--app",
        default=os.environ.get("WPS_LIVE_APP", DEFAULT_APP),
        help="组件：WPS/ET/WPP（默认 WPS）",
    )
    common.add_argument("--pid", type=int, default=None, help="指定 WPS 进程 pid")
    common.add_argument("--doc", default=None, help="按活动文档名子串定位进程（多实例防误选）")
    common.add_argument("--config", default=None, help="共享配置 env.local.json 路径")
    common.add_argument(
        "--timeout-ms",
        type=int,
        default=int(os.environ.get("WPS_LIVE_TIMEOUT_MS", DEFAULT_TIMEOUT_MS)),
        help="端到端管道读写超时（毫秒，默认 20000）",
    )
    common.add_argument("--inject", default=None, help="执行前注入的库文件（如 kwpsapiex/wps.js）")
    common.add_argument("--force-inject", action="store_true", help="忽略哈希缓存，强制重注入")

    p = argparse.ArgumentParser(
        prog="wps_live",
        description="在本地 WPS 进程内执行 JSAPI（wps_driver 命名管道）",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("ps", parents=[common], help="列出 WPS 进程与管道/文档状态")
    s.set_defaults(func=cmd_ps)

    s = sub.add_parser("check", parents=[common], help="一键探测：管道、活动文档、已注入库与部署哈希")
    s.set_defaults(func=cmd_check)

    s = sub.add_parser("eval", parents=[common], help="执行 JS（可用顶层 return）")
    s.set_defaults(func=cmd_eval)
    s.add_argument("--code", default=None, help="内联 JS")
    s.add_argument("--file", default=None, help="从文件读 JS")
    s.add_argument("--auto-inject", action="store_true", help="自动发现 kwpsapiex/wps.js 并注入")
    s.add_argument("--no-lib", action="store_true", help="忽略进程内已注入的库，仅执行裸 JSAPI")
    s.add_argument("--expect-doc", default=None, help="执行前校验活动文档名必须包含该子串（防误改）")
    s.add_argument("--out", default=None, help="将结构化 JSON 结果同时写入指定文件")

    s = sub.add_parser("inject", parents=[common], help="只注入库（后续 eval 自动生效），不执行代码")
    s.set_defaults(func=cmd_inject)

    s = sub.add_parser("open", parents=[common], help="用 COM 打开文档并轮询定位 pid")
    s.set_defaults(func=cmd_open)
    s.add_argument("--file", required=True)
    s.add_argument("--read-only", action="store_true", help="以只读方式打开（防污染原始样张）")

    s = sub.add_parser("close", parents=[common], help="关闭目标进程当前活动文档（默认不保存）")
    s.set_defaults(func=cmd_close)
    s.add_argument("--save", action="store_true", help="关闭前保存文档（默认不保存）")
    s.add_argument("--expect-doc", default=None, help="关闭前校验活动文档名包含该子串")
    return p


def main() -> int:
    for stream in (sys.stdout, sys.stderr, sys.stdin):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass

    args = build_parser().parse_args()
    try:
        return int(args.func(args))
    except LiveError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        return 1
    except OSError as exc:
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": f"管道不可达：{exc}",
                    "hint": "检查 WPS 是否启动、是否为带 wps_driver 构建；若在沙箱中报 WinError 5，需放行管道访问",
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
