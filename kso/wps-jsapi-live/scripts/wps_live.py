#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""wps_live — 通过 wps_driver 命名管道，在**本机 WPS 进程内**执行 JSAPI。

通道：
    \\\\.\\pipe\\wpsdriverlocal_<APP>_<pid>
    HTTP/1.1 报文分帧：POST /session → POST /session/<id>/execute/script/evaluate

为什么用管道而不是 CDP：
    - 不需要 --remote-debugging-port，不需要加载项页；
    - JS 直接跑在 WPS 进程内的 V8 里，和线上 client_execute_wps_jsapi_v8 同一条通道；
    - 每块请求都有回执，失败能定位到「连接 / session / 脚本」哪一层。

前置：
    - 带 wps_driver 的 WPS 构建（内部包/考试包），普通发行版没有该管道；
    - pywin32（管道 + 可选 COM 打开文档）。

用法见 SKILL.md。退出码：0 成功；1 执行失败；2 环境不可用。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

PIPE_TEMPLATE = r"\\.\pipe\wpsdriverlocal_{app}_{index}"
DEFAULT_APP = "WPS"
DEFAULT_TIMEOUT_MS = 20_000
CHUNK = 60_000
LIB_GVAR = "globalThis.__wps_live_lib"
HASH_GVAR = "globalThis.__wps_live_hash"

# 探测「这个 pid 的管道能不能用、管的是哪篇文档」
PROBE_JS = (
    "String((function(){try{"
    "var d=Application.ActiveDocument;"
    "return d?d.Name:'';"
    "}catch(e){return ''}})())"
)


class LiveError(RuntimeError):
    """脚本或环境层面的失败，消息直接给人看。"""


# ---------------------------------------------------------------------------
# 进程发现（tasklist 优先，失败退回 EnumProcesses）
# ---------------------------------------------------------------------------


def _pids_via_tasklist(image: str) -> list[int]:
    out = subprocess.run(
        ["tasklist", "/FI", f"IMAGENAME eq {image}", "/FO", "CSV", "/NH"],
        capture_output=True, text=True, encoding="gbk", errors="ignore",
    )
    if out.returncode != 0:
        raise OSError(out.stderr.strip() or "tasklist failed")
    pids: list[int] = []
    for line in out.stdout.strip().splitlines():
        parts = [p.strip().strip('"') for p in line.split('","')]
        if len(parts) >= 2 and parts[0].lower() == image.lower():
            try:
                pids.append(int(parts[1]))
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
                False, pid,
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
    image = {"WPS": "wps.exe", "ET": "et.exe", "WPP": "wpp.exe", "PDF": "wpspdf.exe"}.get(
        app.upper(), "wps.exe"
    )
    try:
        return _pids_via_tasklist(image)
    except Exception:
        try:
            return _pids_via_win32(image)
        except Exception as exc:  # 两条路都断，只能报环境不可用
            raise LiveError(f"无法枚举 {image} 进程：{exc}") from exc


# ---------------------------------------------------------------------------
# 管道传输（HTTP/1.1 + Content-Length 分帧）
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


def _read_response(handle) -> str:
    import pywintypes
    import win32file

    header = b""
    while not header.endswith(b"\r\n\r\n"):
        try:
            _, ch = win32file.ReadFile(handle, 1)
        except pywintypes.error:
            break
        if not ch:
            break
        header += ch

    length = None
    for line in header.decode("utf-8", "replace").splitlines():
        if line.lower().startswith("content-length:"):
            length = int(line.split(":", 1)[1].strip())
            break

    body = b""
    if length is not None:
        while len(body) < length:
            try:
                _, chunk = win32file.ReadFile(handle, length - len(body))
            except pywintypes.error:
                break
            if not chunk:
                break
            body += chunk
    else:
        while True:
            try:
                _, chunk = win32file.ReadFile(handle, 65536)
            except pywintypes.error:
                break
            if not chunk:
                break
            body += chunk
    return body.decode("utf-8", "replace")


def send(pipe: str, request: bytes, timeout_ms: int = DEFAULT_TIMEOUT_MS) -> dict[str, Any]:
    import pywintypes
    import win32file
    import win32pipe

    try:
        win32pipe.WaitNamedPipe(pipe, timeout_ms)
        handle = win32file.CreateFile(
            pipe,
            win32file.GENERIC_READ | win32file.GENERIC_WRITE,
            0, None, win32file.OPEN_EXISTING, 0, None,
        )
    except pywintypes.error as exc:
        raise OSError(exc.args[0], exc.args[2] or str(exc)) from exc

    try:
        win32file.WriteFile(handle, request)
        raw = _read_response(handle)
    except pywintypes.error as exc:
        raise OSError(exc.args[0], exc.args[2] or str(exc)) from exc
    finally:
        win32file.CloseHandle(handle)

    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise LiveError(f"回执不是 JSON（驱动版本不匹配？）：{raw[:300]}") from exc


def call(
    pid: int,
    suffix: str,
    body: Any = None,
    *,
    app: str = DEFAULT_APP,
    method: str = "POST",
    timeout_ms: int = DEFAULT_TIMEOUT_MS,
) -> dict[str, Any]:
    """建 session → 发一个动作 → 返回回执。"""
    pipe = pipe_name(app, pid)
    sess = send(pipe, build_request("POST", "/session", {}), timeout_ms)
    if not sess.get("isSuccess"):
        raise LiveError(f"创建 session 失败：{json.dumps(sess, ensure_ascii=False)[:300]}")
    sid = (sess.get("value") or {}).get("sessionId")
    if not sid:
        raise LiveError(f"sessionId 缺失：{json.dumps(sess, ensure_ascii=False)[:300]}")
    return send(pipe, build_request(method, f"/session/{sid}{suffix}", body), timeout_ms)


# ---------------------------------------------------------------------------
# 目标定位
# ---------------------------------------------------------------------------


def probe(pid: int, app: str = DEFAULT_APP, timeout_ms: int = 3_000) -> dict[str, Any] | None:
    """探查 pid：管道可达则返回 {pid, doc, docs}，否则 None。"""
    try:
        r = call(pid, "/execute/script/evaluate", {"script": PROBE_JS},
                 app=app, timeout_ms=timeout_ms)
    except OSError:
        return None
    if not r.get("isSuccess"):
        return None
    doc = str(r.get("value") or "").strip().strip('"')
    return {"pid": pid, "doc": doc}


def discover(app: str = DEFAULT_APP, timeout_ms: int = 3_000) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for pid in app_pids(app):
        info = probe(pid, app, timeout_ms)
        if info:
            found.append(info)
    return found


def pick_pid(explicit: int | None, app: str) -> int:
    if explicit:
        return explicit
    env = os.environ.get("WPS_LIVE_PID")
    if env and env.strip().isdigit():
        return int(env.strip())
    found = discover(app)
    if not found:
        raise LiveError(
            f"没有可用目标：{app} 进程不存在，或管道不可达。\n"
            f"  ① 确认 WPS 已启动（需要带 wps_driver 的内部构建）\n"
            f"  ② 运行 ps 查看现状\n"
            f"  ③ 多实例时用 --pid 指定"
        )
    with_doc = [f for f in found if f["doc"]]
    return (with_doc or found)[0]["pid"]


# ---------------------------------------------------------------------------
# JS 执行封装
# ---------------------------------------------------------------------------

def _js_string(text: str) -> str:
    """JSON 字符串 → JS 字面量，转义 U+2028/2029（老 V8 会当换行）。"""
    s = json.dumps(text, ensure_ascii=False)
    return s.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def build_eval_script(user_code: str, use_lib: bool) -> str:
    """同步 IIFE 包装：执行用户代码，直接返回 JSON 字符串。

    注意：该通道**同步执行**，Promise 回调不会被调度（无事件循环 tick），
    所以这里不提供 async/await —— 用户代码里的 await 会得到明确的语法报错。
    """
    code = _js_string(user_code)
    lib = "true" if use_lib else "false"
    return (
        "(function(){"
        "  try {"
        f"    var useLib = {lib};"
        f"    var src = useLib ? String({LIB_GVAR} || '') : '';"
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


def evaluate(
    pid: int,
    code: str,
    *,
    app: str = DEFAULT_APP,
    inject: str | None = None,
    force: bool = False,
    timeout_ms: int = DEFAULT_TIMEOUT_MS,
) -> dict[str, Any]:
    """执行用户 JS；inject 非空时先（按需）把库注入进程。"""
    if inject:
        ensure_lib(pid, inject, app=app, force=force, timeout_ms=timeout_ms)

    r = call(pid, "/execute/script/evaluate",
             {"script": build_eval_script(code, bool(inject))},
             app=app, timeout_ms=timeout_ms)
    if not r.get("isSuccess"):
        raise LiveError(f"执行失败（驱动层）：{json.dumps(r, ensure_ascii=False)[:500]}")

    raw = r.get("value")
    out: dict[str, Any]
    if isinstance(raw, str):
        try:
            out = json.loads(raw)
        except json.JSONDecodeError:
            out = {"ok": True, "result": raw}
    else:
        out = {"ok": True, "result": raw}

    err = str(out.get("error", ""))
    if not out.get("ok") and "await" in err:
        out["hint"] = "该通道同步执行，不支持 await/Promise；请改写成同步写法"
    return out


def _lib_hash(src: str) -> str:
    return hashlib.sha256(src.encode("utf-8")).hexdigest()[:16]


def ensure_lib(
    pid: int,
    lib_path: str | Path,
    *,
    app: str = DEFAULT_APP,
    force: bool = False,
    timeout_ms: int = DEFAULT_TIMEOUT_MS,
) -> dict[str, Any]:
    """把库源码分块塞进目标进程的全局变量；内容未变则跳过。"""
    path = Path(lib_path)
    if not path.is_file():
        raise LiveError(f"注入文件不存在：{path}")
    src = path.read_text(encoding="utf-8")
    digest = _lib_hash(src)

    if not force:
        cur = call(pid, "/execute/script/evaluate",
                   {"script": f"String({HASH_GVAR} || '')"}, app=app, timeout_ms=timeout_ms)
        if cur.get("isSuccess") and str(cur.get("value") or "").strip('"') == digest:
            return {"injected": False, "cached": True, "hash": digest,
                    "chars": len(src), "path": str(path)}

    first = call(pid, "/execute/script/evaluate",
                 {"script": f"{LIB_GVAR} = ''; String({LIB_GVAR}.length)"}, app=app)
    if not first.get("isSuccess"):
        raise LiveError(f"初始化注入变量失败：{json.dumps(first, ensure_ascii=False)[:300]}")

    for i in range(0, len(src), CHUNK):
        part = src[i:i + CHUNK]
        script = f"{LIB_GVAR} += {_js_string(part)}; String({LIB_GVAR}.length)"
        r = call(pid, "/execute/script/evaluate", {"script": script}, app=app, timeout_ms=timeout_ms)
        if not r.get("isSuccess"):
            raise LiveError(
                f"分块注入失败（偏移 {i}）：{json.dumps(r, ensure_ascii=False)[:300]}")

    done = call(pid, "/execute/script/evaluate",
                {"script": f"{HASH_GVAR} = {_js_string(digest)}; String({LIB_GVAR}.length)"},
                app=app)
    return {"injected": True, "cached": False, "hash": digest,
            "chars": len(src), "path": str(path),
            "verified": done.get("isSuccess")}


# ---------------------------------------------------------------------------
# 可选：用 COM 打开/关闭文档（COM 只做文档生命周期，不执行 JS）
# ---------------------------------------------------------------------------


def open_document(path: str, app: str = DEFAULT_APP) -> dict[str, Any]:
    try:
        import win32com.client as win32
    except ImportError as exc:
        raise LiveError("需要 pywin32 才能用 COM 打开文档：pip install pywin32") from exc

    target = Path(path)
    if not target.is_file():
        raise LiveError(f"文件不存在：{target}")

    com = win32.Dispatch("kwps.Application")
    com.Visible = True
    doc = com.Documents.Open(str(target))
    doc.Activate()
    time.sleep(2.0)

    found = discover(app)
    match = [f for f in found if f["doc"].lower() == target.name.lower()]
    return {"file": str(target), "pid": (match or found)[0]["pid"] if (match or found) else None,
            "targets": found}


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _emit(obj: Any) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def cmd_ps(args: argparse.Namespace) -> int:
    pids = app_pids(args.app)
    rows = []
    for pid in pids:
        info = probe(pid, args.app)
        rows.append({"pid": pid, "pipe": info is not None,
                     "active_document": (info or {}).get("doc")})
    _emit({"app": args.app, "processes": rows, "count": len(rows)})
    return 0 if any(r["pipe"] for r in rows) else 2


def cmd_check(args: argparse.Namespace) -> int:
    report: dict[str, Any] = {"app": args.app, "pipe_ok": False}
    try:
        found = discover(args.app)
        report["targets"] = found
        if found:
            report["pipe_ok"] = True
            with_doc = [f for f in found if f["doc"]]
            report["selected_pid"] = (with_doc or found)[0]["pid"]
            report["active_document"] = (with_doc or [{"doc": ""}])[0]["doc"]
            loaded = call(report["selected_pid"], "/execute/script/evaluate",
                          {"script": f"String({HASH_GVAR} || '')"}, app=args.app)
            report["injected_lib_hash"] = str(loaded.get("value") or "").strip('"') or None
        else:
            report["error"] = "没有可达的 wps_driver 管道（WPS 未启动，或该构建不带驱动）"
    except Exception as exc:  # noqa: BLE001 - 检查命令要把失败原因原样带出
        report["error"] = str(exc)

    lib = args.inject or discover_inject_path()
    report["inject"] = str(lib) if lib else None
    report["ok"] = bool(report["pipe_ok"])
    _emit(report)
    return 0 if report["ok"] else 2


def cmd_eval(args: argparse.Namespace) -> int:
    code = read_code(args)
    if not code.strip():
        raise LiveError("代码为空")
    pid = pick_pid(args.pid, args.app)
    lib = args.inject or (discover_inject_path() if args.auto_inject else None)
    out: dict[str, Any] = {}
    if lib:
        out["inject"] = ensure_lib(pid, lib, app=args.app, force=args.force_inject,
                                   timeout_ms=args.timeout_ms)
    out.update(evaluate(pid, code, app=args.app, inject=lib,
                        force=args.force_inject, timeout_ms=args.timeout_ms))
    out["pid"] = pid
    _emit(out)
    return 0 if out.get("ok") else 1


def cmd_inject(args: argparse.Namespace) -> int:
    pid = pick_pid(args.pid, args.app)
    lib = args.inject or discover_inject_path()
    if not lib:
        raise LiveError("未指定库文件：用 --inject 或设置 WPS_KWPSAPIEX")
    _emit(ensure_lib(pid, lib, app=args.app, force=args.force_inject,
                     timeout_ms=args.timeout_ms))
    return 0


def cmd_open(args: argparse.Namespace) -> int:
    _emit(open_document(args.file, args.app))
    return 0


def discover_inject_path() -> Path | None:
    env = os.environ.get("WPS_KWPSAPIEX") or os.environ.get("WPS_LIVE_INJECT")
    if env:
        p = Path(env)
        if p.is_file():
            return p
    for key in ("WPS_WORKSPACE_ROOTS", "CURSOR_WORKSPACE_ROOTS"):
        for part in re.split(r"[;|]", os.environ.get(key, "")):
            part = part.strip()
            if not part or not Path(part).is_dir():
                continue
            try:
                for p in Path(part).rglob("kwpsapiex/wps.js"):
                    return p
            except OSError:
                continue
    return None


def read_code(args: argparse.Namespace) -> str:
    if args.code is not None:
        return args.code
    if args.file:
        return Path(args.file).read_text(encoding="utf-8")
    if not sys.stdin.isatty():
        return sys.stdin.read()
    raise LiveError("请用 --code / --file / stdin 提供 JS 代码")


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--app", default=os.environ.get("WPS_LIVE_APP", DEFAULT_APP),
                        help="组件：WPS/ET/WPP（默认 WPS）")
    common.add_argument("--pid", type=int, default=None, help="指定 WPS 进程 pid")
    common.add_argument("--timeout-ms", type=int,
                        default=int(os.environ.get("WPS_LIVE_TIMEOUT_MS", DEFAULT_TIMEOUT_MS)))
    common.add_argument("--inject", default=None, help="执行前注入的库文件（如 kwpsapiex/wps.js）")
    common.add_argument("--force-inject", action="store_true", help="忽略哈希缓存，强制重注入")

    p = argparse.ArgumentParser(
        prog="wps_live",
        description="在本地 WPS 进程内执行 JSAPI（wps_driver 命名管道）",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("ps", parents=[common], help="列出 WPS 进程与管道/文档状态")
    s.set_defaults(func=cmd_ps)

    s = sub.add_parser("check", parents=[common], help="一键探测：管道、活动文档、已注入库")
    s.set_defaults(func=cmd_check)

    s = sub.add_parser("eval", parents=[common], help="执行 JS（可用顶层 return）")
    s.set_defaults(func=cmd_eval)
    s.add_argument("--code", default=None, help="内联 JS")
    s.add_argument("--file", default=None, help="从文件读 JS")
    s.add_argument("--auto-inject", action="store_true",
                   help="自动发现 kwpsapiex/wps.js 并注入")

    s = sub.add_parser("inject", parents=[common], help="只注入库、不执行代码")
    s.set_defaults(func=cmd_inject)

    s = sub.add_parser("open", parents=[common], help="用 COM 打开文档并定位 pid")
    s.set_defaults(func=cmd_open)
    s.add_argument("--file", required=True)
    return p


def main() -> int:
    args = build_parser().parse_args()
    try:
        return int(args.func(args))
    except LiveError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        return 1
    except OSError as exc:
        print(json.dumps({"ok": False, "error": f"管道不可达：{exc}"},
                         ensure_ascii=False, indent=2))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
