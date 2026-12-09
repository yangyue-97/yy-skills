#!/usr/bin/env python3
"""Cross-machine deterministic CLI for cowork-fix-and-verify:
init-env, deploy, rollback, check-deploy, run-case, diff, and verify-fix.
Zero hardcoded personal paths; never mutates formal evaluation banks.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any

try:
    import winreg
except ImportError:  # pragma: no cover
    winreg = None

DEFAULT_SHARED_CONFIG = Path.home() / ".config" / "cowork-skills" / "env.local.json"
SKILL_ROOT_CANDIDATES = (
    Path.home() / ".agents" / "skills",
    Path.home() / ".cursor" / "skills",
    Path.home() / ".codex" / "skills",
    Path.home() / ".claude" / "skills",
    Path.home() / ".dsh" / "skills",
)

WPS_PROCESS_NAMES = (
    "wps.exe",
    "wpp.exe",
    "et.exe",
    "wpspdf.exe",
    "wpsoffice.exe",
    "promecefpluginhost.exe",
    "wpscloudsvr.exe",
    "wpsdoccenter.exe",
    "kwpsjsrunner.exe",
)
EXCLUDED_DEPLOY_NAMES = {"cmakelists.txt", "license.txt", "__attr.plg", "__attr.plg.bak", "download.7z"}

FATAL_PROCESS_SIGNALS = {
    "HAS_RPC_32071_DEADLOCK",
    "HAS_RPC_32073_TIMEOUT",
    "SAME_ERROR_STREAK>=3",
    "CANCELED_AFTER_COMMIT",
}
FINAL_DOC_ERROR_RE = re.compile(
    r"(!语法错误[^\"'\n\r\\<>]{0,12}|错误[！!]\s*(?:未定义书签|未找到目录项|引用源未找到|未指定书签|未[^\"'\n\r\\<>。]{1,14})[。.]?)"
)
REPORT_ERROR_MARKERS = (
    "===== 错误 =====",
    "===== 执行异常 =====",
    "===== 输入文件失败 =====",
    "===== 评测提交失败 =====",
)
SECRET_RE = re.compile(r"(eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{10,}|kso_jwt_token=[A-Za-z0-9._-]+)")
TID_RE = re.compile(r"\b[0-9a-f]{32}\b")
SID_LINE_RE = re.compile(r"sessionId\s*[:：]\s*(\S+)", re.I)
VALID_APP_TYPES = {"WPS", "ET", "WPP", "PDF"}


class FixkitError(RuntimeError):
    """Expected validation/environment error without Python traceback."""


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_json(path: Path) -> Any:
    if not path.is_file():
        raise FixkitError(f"JSON 文件不存在: {path}")
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise FixkitError(f"JSON 解析失败 ({path}): {exc}") from exc


def write_json(path: Path, data: Any) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        raise FixkitError(f"写入 JSON 失败 ({path}): {exc}") from exc


def expand_path_str(raw: str | None) -> Path | None:
    if not raw or not str(raw).strip():
        return None
    s = os.path.expandvars(os.path.expanduser(str(raw).strip()))
    if "%" in s:
        return None
    return Path(s)


def default_config_template() -> dict[str, Any]:
    return {
        "kos_repo_root": "",
        "wps": {
            "target_mode": "installed",
            "install_root": "auto",
            "build_office6": "",
            "addon_pool_root": "%APPDATA%/kingsoft/wps/addons/pool",
            "runtime_skills_dir": "%APPDATA%/kingsoft/office6/sandbox/kcoworkagent/target_skills",
        },
        "repos": {
            "skills_src": "",
            "kwpsapiex_src": "",
            "cpp_branch_root": "",
        },
        "tools": {
            "runner_python": "auto",
            "trace_env": "prod",
            "cowork_runner_dir": "",
            "score_engine_dir": "",
            "data_json_dir": "",
            "attr_plg_unlocker": "",
            "tracekit_path": "",
            "fetch_trace_path": "",
        },
    }


def resolve_config_path(cli_config: str | None = None) -> Path:
    return (
        expand_path_str(cli_config)
        or expand_path_str(os.environ.get("COWORK_SKILLS_CONFIG"))
        or DEFAULT_SHARED_CONFIG
    )


def _safe_is_file(path: Path | None) -> bool:
    if path is None:
        return False
    try:
        return path.is_file()
    except OSError:
        return False


def load_env_config(cli_config: str | None = None) -> tuple[Path, dict[str, Any]]:
    cfg_path = resolve_config_path(cli_config)
    base = default_config_template()
    if _safe_is_file(cfg_path):
        raw = load_json(cfg_path)
        if not isinstance(raw, dict):
            raise FixkitError(f"配置文件顶层必须是 JSON 对象: {cfg_path}")
        if "kos_repo_root" in raw:
            base["kos_repo_root"] = raw["kos_repo_root"]
        for sec in ("wps", "repos", "tools"):
            if isinstance(raw.get(sec), dict):
                base[sec].update(raw[sec])
    return cfg_path, base


def detect_wps_install_root() -> Path | None:
    """Probe HKLM -> WOW6432Node -> HKCU -> %LOCALAPPDATA%\\Kingsoft\\WPS Office."""
    if winreg is not None:
        reg_candidates = [
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\kingsoft\Office\6.0\Common"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\kingsoft\Office\6.0\Common"),
            (winreg.HKEY_CURRENT_USER, r"SOFTWARE\kingsoft\Office\6.0\Common"),
        ]
        for hive, subkey in reg_candidates:
            try:
                with winreg.OpenKey(hive, subkey) as key:
                    val, _ = winreg.QueryValueEx(key, "InstallRoot")
                    if val:
                        p = Path(str(val))
                        # InstallRoot may point to office6 or its parent version dir
                        if (p / "wps.exe").is_file():
                            return p.parent.resolve()
                        if (p / "office6" / "wps.exe").is_file():
                            return p.resolve()
            except OSError:
                continue

    local_app = expand_path_str("%LOCALAPPDATA%/Kingsoft/WPS Office")
    if local_app and local_app.is_dir():
        versions: list[tuple[tuple[int, ...], Path]] = []
        for child in local_app.iterdir():
            if child.is_dir() and re.fullmatch(r"\d+(?:\.\d+)+", child.name):
                if (child / "office6" / "wps.exe").is_file():
                    ver_tuple = tuple(int(x) for x in child.name.split("."))
                    versions.append((ver_tuple, child.resolve()))
        if versions:
            versions.sort(key=lambda x: x[0])
            return versions[-1][1]
    return None


def resolve_sibling_script(skill_name: str, rel_script: str, explicit: str | None = None) -> Path | None:
    if explicit:
        p = expand_path_str(explicit)
        if _safe_is_file(p):
            return p.resolve()
    sibling = Path(__file__).resolve().parents[2] / skill_name / rel_script
    if _safe_is_file(sibling):
        return sibling.resolve()
    for root in SKILL_ROOT_CANDIDATES:
        cand = root / skill_name / rel_script
        if _safe_is_file(cand):
            return cand.resolve()
    return None


def resolve_effective_paths(cfg: dict[str, Any]) -> dict[str, Any]:
    wps_cfg = cfg["wps"]
    repos_cfg = cfg["repos"]
    tools_cfg = cfg["tools"]

    target_mode = str(wps_cfg.get("target_mode") or "installed").strip().lower()
    if target_mode not in ("installed", "build"):
        raise FixkitError(f"wps.target_mode 无效: {target_mode!r} (允许: installed|build)")

    raw_install = str(wps_cfg.get("install_root") or "auto").strip()
    install_root = detect_wps_install_root() if raw_install.lower() == "auto" else expand_path_str(raw_install)
    build_office6 = expand_path_str(wps_cfg.get("build_office6"))

    if target_mode == "build":
        target_office6 = build_office6
    else:
        target_office6 = (install_root / "office6") if install_root else None

    addon_pool_root = expand_path_str(wps_cfg.get("addon_pool_root"))
    runtime_skills_dir = expand_path_str(wps_cfg.get("runtime_skills_dir"))

    kos_root = expand_path_str(cfg.get("kos_repo_root"))
    cowork_runner_dir = expand_path_str(tools_cfg.get("cowork_runner_dir"))
    if not cowork_runner_dir and kos_root:
        cowork_runner_dir = kos_root / "cowork_tools_separation" / "cowork_runner"

    score_engine_dir = expand_path_str(tools_cfg.get("score_engine_dir"))
    if not score_engine_dir and kos_root:
        score_engine_dir = kos_root / "cowork_tools_separation" / "cowork_scorer" / "score_engine"

    data_json_dir = expand_path_str(tools_cfg.get("data_json_dir"))
    if not data_json_dir and kos_root:
        data_json_dir = kos_root / "exam_questions" / "data-json"

    raw_py = str(tools_cfg.get("runner_python") or "auto").strip()
    runner_python = Path(sys.executable) if raw_py.lower() == "auto" else expand_path_str(raw_py)

    return {
        "target_mode": target_mode,
        "install_root": install_root,
        "target_office6": target_office6,
        "addon_pool_root": addon_pool_root,
        "runtime_skills_dir": runtime_skills_dir,
        "skills_src": expand_path_str(repos_cfg.get("skills_src")),
        "kwpsapiex_src": expand_path_str(repos_cfg.get("kwpsapiex_src")),
        "cpp_branch_root": expand_path_str(repos_cfg.get("cpp_branch_root")),
        "kos_repo_root": kos_root,
        "cowork_runner_dir": cowork_runner_dir,
        "score_engine_dir": score_engine_dir,
        "data_json_dir": data_json_dir,
        "runner_python": runner_python,
        "trace_env": str(tools_cfg.get("trace_env") or "prod").strip(),
        "attr_plg_unlocker": expand_path_str(tools_cfg.get("attr_plg_unlocker")),
        "tracekit_path": resolve_sibling_script("cowork-trace-analysis", "scripts/tracekit.py", tools_cfg.get("tracekit_path")),
        "evalkit_path": resolve_sibling_script("cowork-trace-to-eval", "scripts/evalkit.py"),
        "fetch_trace_path": resolve_sibling_script("fetch-trace-cli", "scripts/trace_fetch.py", tools_cfg.get("fetch_trace_path")),
    }


def load_python_module(path: Path, mod_name: str):
    if not path.is_file():
        raise FixkitError(f"找不到依赖脚本: {path}")
    spec = importlib.util.spec_from_file_location(mod_name, path)
    if spec is None or spec.loader is None:
        raise FixkitError(f"无法加载模块: {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def find_running_wps_processes() -> list[str]:
    if os.name != "nt":
        return []
    try:
        r = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
            timeout=10,
        )
    except Exception:
        return []
    found: set[str] = set()
    wanted = {n.lower() for n in WPS_PROCESS_NAMES}
    for line in r.stdout.splitlines():
        parts = [x.strip().strip('"') for x in line.split(",")]
        if parts and parts[0].lower() in wanted:
            found.add(parts[0])
    return sorted(found)


def stop_wps_processes() -> list[str]:
    running = find_running_wps_processes()
    for proc in running:
        subprocess.run(
            ["taskkill", "/F", "/IM", proc],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
            timeout=15,
        )
    if running:
        time.sleep(1.5)
    return running


def find_pool_plugin_dirs(pool_root: Path | None, plugin_name: str) -> list[Path]:
    """Scan all architecture subdirs (win-i386, win-x64, etc.) under addon_pool_root."""
    if not pool_root or not pool_root.is_dir():
        return []
    prefix = f"{plugin_name.lower()}_"
    results: list[Path] = []
    for arch_dir in sorted(pool_root.iterdir()):
        if not arch_dir.is_dir():
            continue
        for child in sorted(arch_dir.iterdir()):
            if child.is_dir() and child.name.lower().startswith(prefix):
                results.append(child.resolve())
    return results


def iter_deployable_files(src_dir: Path, top_level_only: bool = False) -> list[tuple[Path, str]]:
    files: list[tuple[Path, str]] = []
    iterator = src_dir.iterdir() if top_level_only else src_dir.rglob("*")
    for p in sorted(iterator):
        if not p.is_file():
            continue
        if p.name.lower() in EXCLUDED_DEPLOY_NAMES:
            continue
        if p.name.startswith("~$") or "__pycache__" in p.parts:
            continue
        rel = p.relative_to(src_dir).as_posix()
        files.append((p, rel))
    return files


def build_layer_mappings(
    layer: int,
    eff: dict[str, Any],
    plugin_name: str | None = None,
    artifact_dir: Path | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Build list of {kind, src_dir, dst_dir, files: [(src, rel)]} mappings for layer 1|2|3."""
    notes: list[str] = []
    mappings: list[dict[str, Any]] = []

    if layer == 1:
        src = eff["skills_src"]
        dst = eff["runtime_skills_dir"]
        if not src or not src.is_dir():
            raise FixkitError(f"Layer 1 需要配置有效的 repos.skills_src (当前: {src})")
        if not dst:
            raise FixkitError("Layer 1 需要配置 wps.runtime_skills_dir")
        all_files = iter_deployable_files(src.resolve())
        mappings.append(
            {
                "label": "runtime_skills",
                "is_pool": False,
                "src_dir": src.resolve(),
                "dst_dir": dst,
                "files": all_files,
            }
        )
        # When kcoworkdockskills plugin is distributed in addon_pool_root, WPS loads skills
        # from <pool>/<arch>/kcoworkdockskills_*/skills (protected by __attr.plg).
        pool_dirs = find_pool_plugin_dirs(eff["addon_pool_root"], "kcoworkdockskills")
        if not pool_dirs:
            notes.append("addon_pool_root 下未发现 kcoworkdockskills_* 目录（仅同步 runtime_skills_dir）")
        else:
            for pd in pool_dirs:
                mappings.append(
                    {
                        "label": f"pool:{pd.parent.name}/{pd.name}/skills",
                        "is_pool": True,
                        "pool_dir": pd,
                        "src_dir": src.resolve(),
                        "dst_dir": pd / "skills",
                        "files": all_files,
                    }
                )
    elif layer == 2:
        src = eff["kwpsapiex_src"]
        office6 = eff["target_office6"]
        if not src or not src.is_dir():
            raise FixkitError(f"Layer 2 需要配置有效的 repos.kwpsapiex_src (当前: {src})")
        if not office6 or not office6.is_dir():
            raise FixkitError(f"Layer 2 未找到目标 WPS office6 目录 (当前: {office6})，请检查 init-env")

        all_files = iter_deployable_files(src.resolve())
        mappings.append(
            {
                "label": "installed_kwpsapiex",
                "is_pool": False,
                "src_dir": src.resolve(),
                "dst_dir": office6 / "addons" / "kwpsapiex",
                "files": all_files,
            }
        )

        pool_dirs = find_pool_plugin_dirs(eff["addon_pool_root"], "kwpsapiex")
        if not pool_dirs:
            notes.append("addon_pool_root 下未发现 kwpsapiex_* 目录（WPS 12.9+ installed-only 正常现象）")
        else:
            # Pool receives top-level *.js plus wps_agent/** (keeps help/routes/tools aligned with wps.js)
            pool_files: list[tuple[Path, str]] = [
                (p, rel)
                for p, rel in all_files
                if ("/" not in rel and p.suffix.lower() == ".js") or rel.startswith("wps_agent/")
            ]
            for pd in pool_dirs:
                mappings.append(
                    {
                        "label": f"pool:{pd.parent.name}/{pd.name}",
                        "is_pool": True,
                        "src_dir": src.resolve(),
                        "dst_dir": pd,
                        "files": pool_files,
                    }
                )
    elif layer == 3:
        if not plugin_name or not artifact_dir:
            raise FixkitError("Layer 3 必须显式指定 --plugin <插件名> 与 --artifact-dir <产物目录>")
        if not artifact_dir.is_dir():
            raise FixkitError(f"Layer 3 --artifact-dir 不存在: {artifact_dir}")
        office6 = eff["target_office6"]
        if not office6 or not office6.is_dir():
            raise FixkitError(f"Layer 3 未找到目标 WPS office6 目录 (当前: {office6})")
        art_files = iter_deployable_files(artifact_dir.resolve())
        mappings.append(
            {
                "label": f"installed_{plugin_name}",
                "is_pool": False,
                "src_dir": artifact_dir.resolve(),
                "dst_dir": office6 / "addons" / plugin_name,
                "files": art_files,
            }
        )
        pool_dirs = find_pool_plugin_dirs(eff["addon_pool_root"], plugin_name)
        if not pool_dirs:
            notes.append(f"addon_pool_root 下未发现 {plugin_name}_* 目录（仅同步跟包目录）")
        for pd in pool_dirs:
            mappings.append(
                {
                    "label": f"pool:{pd.parent.name}/{pd.name}",
                    "is_pool": True,
                    "src_dir": artifact_dir.resolve(),
                    "dst_dir": pd,
                    "files": art_files,
                }
            )
    else:
        raise FixkitError(f"不支持的 layer: {layer} (允许: 1|2|3)")

    if not mappings or not mappings[0]["files"]:
        src_hint = mappings[0]["src_dir"] if mappings else "unknown"
        raise FixkitError(f"源目录无可部署文件（可能为空或仅含排除项）: {src_hint}")

    return mappings, notes


def verify_layer_hashes(
    layer: int,
    eff: dict[str, Any],
    plugin_name: str | None = None,
    artifact_dir: Path | None = None,
) -> dict[str, Any]:
    mappings, notes = build_layer_mappings(layer, eff, plugin_name, artifact_dir)
    mismatches: list[dict[str, Any]] = []
    checked_total = 0
    targets_summary: list[dict[str, Any]] = []

    for m in mappings:
        dst_dir: Path = m["dst_dir"]
        target_ok = 0
        target_bad = 0
        for src_file, rel in m["files"]:
            checked_total += 1
            dst_file = dst_dir / Path(rel)
            if not dst_file.is_file():
                target_bad += 1
                mismatches.append({"target": m["label"], "rel": rel, "reason": "missing", "dst": str(dst_file)})
                continue
            s_hash = sha256_file(src_file)
            d_hash = sha256_file(dst_file)
            if s_hash != d_hash:
                target_bad += 1
                mismatches.append(
                    {
                        "target": m["label"],
                        "rel": rel,
                        "reason": "hash_mismatch",
                        "src_sha256": s_hash[:12],
                        "dst_sha256": d_hash[:12],
                        "dst": str(dst_file),
                    }
                )
            else:
                target_ok += 1
        targets_summary.append(
            {
                "label": m["label"],
                "dst_dir": str(dst_dir),
                "matched": target_ok,
                "mismatched": target_bad,
            }
        )

    return {
        "layer": layer,
        "passed": len(mismatches) == 0 and checked_total > 0,
        "checked_files": checked_total,
        "mismatch_count": len(mismatches),
        "targets": targets_summary,
        "notes": notes,
        "mismatches": mismatches[:50],
    }


def scan_final_docx_errors(docx_path: Path) -> list[dict[str, str]]:
    """Inspect final saved .docx word/document.xml for Word field error texts."""
    hits: list[dict[str, str]] = []
    if not docx_path.is_file():
        return hits
    try:
        with zipfile.ZipFile(docx_path, "r") as zf:
            xml_bytes = zf.read("word/document.xml")
    except Exception:
        return hits
    text = re.sub(r"<[^>]+>", "", xml_bytes.decode("utf-8", errors="ignore"))
    seen: set[str] = set()
    for m in FINAL_DOC_ERROR_RE.finditer(text):
        marker = re.sub(r"\s+", " ", m.group(0)).strip()
        start = max(0, m.start() - 30)
        end = min(len(text), m.end() + 50)
        excerpt = re.sub(r"\s+", " ", text[start:end]).strip()[:120]
        key = f"{marker}|{excerpt}"
        if key not in seen:
            seen.add(key)
            hits.append({"marker": marker, "excerpt": excerpt})
    return hits


def parse_runner_traces_json(traces_json_path: Path) -> tuple[str | None, list[str]]:
    if not traces_json_path.is_file():
        return None, []
    data = load_json(traces_json_path)
    sid: str | None = None
    tids: list[str] = []
    rounds = data.get("rounds") if isinstance(data, dict) else []
    for rnd in rounds or []:
        if not isinstance(rnd, dict):
            continue
        raw = str(rnd.get("trace_info_raw") or "")
        if not sid:
            ms = SID_LINE_RE.search(raw)
            if ms:
                sid = ms.group(1).strip()
        for tid in TID_RE.findall(raw):
            if tid not in tids:
                tids.append(tid)
    return sid, tids


# ---------------------------------------------------------------------------
# Subcommand 1: init-env
# ---------------------------------------------------------------------------
def cmd_init_env(args: argparse.Namespace) -> int:
    cfg_path, cfg = load_env_config(args.config)

    # Apply explicit CLI updates if supplied
    updated = False
    if args.kos_repo:
        cfg["kos_repo_root"] = str(Path(args.kos_repo).resolve())
        updated = True
    if args.skills_src:
        cfg["repos"]["skills_src"] = str(Path(args.skills_src).resolve())
        updated = True
    if args.kwpsapiex_src:
        cfg["repos"]["kwpsapiex_src"] = str(Path(args.kwpsapiex_src).resolve())
        updated = True
    if args.cpp_branch:
        cfg["repos"]["cpp_branch_root"] = str(Path(args.cpp_branch).resolve())
        updated = True
    if args.target_mode:
        cfg["wps"]["target_mode"] = args.target_mode
        updated = True
    if args.build_office6:
        cfg["wps"]["build_office6"] = str(Path(args.build_office6).resolve())
        updated = True
    if args.runner_python:
        cfg["tools"]["runner_python"] = args.runner_python
        updated = True
    if args.trace_env:
        cfg["tools"]["trace_env"] = args.trace_env
        updated = True
    if args.attr_plg_unlocker:
        cfg["tools"]["attr_plg_unlocker"] = str(Path(args.attr_plg_unlocker).resolve())
        updated = True

    if args.write or updated or not _safe_is_file(cfg_path):
        write_json(cfg_path, cfg)
        print(f"Config updated: {cfg_path}" if updated else f"Config written: {cfg_path}")
    else:
        print(f"Config loaded : {cfg_path}")

    eff = resolve_effective_paths(cfg)
    issues: list[str] = []
    warnings: list[str] = []

    print("\n== Resolved Environment ==")
    print(f"  target_mode        : {eff['target_mode']}")
    print(f"  target_office6     : {eff['target_office6']}")
    print(f"  addon_pool_root    : {eff['addon_pool_root']}")
    print(f"  runtime_skills_dir : {eff['runtime_skills_dir']}")
    dock_pools = find_pool_plugin_dirs(eff["addon_pool_root"], "kcoworkdockskills")
    apiex_pools = find_pool_plugin_dirs(eff["addon_pool_root"], "kwpsapiex")
    print(f"  pool_dock_skills   : {[str(p / 'skills') for p in dock_pools] if dock_pools else '(none)'}")
    print(f"  pool_kwpsapiex     : {[str(p) for p in apiex_pools] if apiex_pools else '(none)'}")
    print(f"  kos_repo_root      : {eff['kos_repo_root']}")
    print(f"  cowork_runner_dir  : {eff['cowork_runner_dir']}")
    print(f"  score_engine_dir   : {eff['score_engine_dir']}")
    print(f"  data_json_dir      : {eff['data_json_dir']}")
    print(f"  skills_src         : {eff['skills_src']}")
    print(f"  kwpsapiex_src      : {eff['kwpsapiex_src']}")
    print(f"  tracekit_path      : {eff['tracekit_path']}")
    print(f"  evalkit_path       : {eff['evalkit_path']}")
    print(f"  fetch_trace_path   : {eff['fetch_trace_path']}")
    print(f"  runner_python      : {eff['runner_python']}")

    if not eff["target_office6"] or not eff["target_office6"].is_dir():
        issues.append("未找到有效的 WPS office6 目录（检查 wps.install_root / wps.build_office6）")
    if not eff["cowork_runner_dir"] or not (eff["cowork_runner_dir"] / "run.py").is_file():
        issues.append("未找到 cowork_runner/run.py（请配置 kos_repo_root 或 tools.cowork_runner_dir）")
    if not eff["score_engine_dir"] or not (eff["score_engine_dir"] / "word_score").is_dir():
        issues.append("未找到 score_engine/word_score（请配置 kos_repo_root 或 tools.score_engine_dir）")
    if not eff["data_json_dir"] or not (eff["data_json_dir"] / "roots.json").is_file():
        issues.append("未找到 data-json/roots.json（请配置 kos_repo_root 或 tools.data_json_dir）")
    if not eff["tracekit_path"]:
        warnings.append("未发现兄弟技能 cowork-trace-analysis/scripts/tracekit.py（run-case 将无法解析 trace 指标）")
    if not eff["evalkit_path"]:
        warnings.append("未发现兄弟技能 cowork-trace-to-eval/scripts/evalkit.py")

    # Runner Python version and core runner dependency probe
    py_exe = eff["runner_python"]
    if _safe_is_file(py_exe):
        probe = subprocess.run(
            [
                str(py_exe),
                "-c",
                (
                    "import importlib.util, json, sys; "
                    "mods=['playwright','win32file','docx','lxml']; "
                    "miss=[m for m in mods if importlib.util.find_spec(m) is None]; "
                    "print(json.dumps({'ver': list(sys.version_info[:2]), 'missing': miss}))"
                ),
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
        try:
            pinfo = json.loads(probe.stdout.strip())
            ver = pinfo.get("ver") or []
            if len(ver) == 2 and (ver[0] != 3 or not 9 <= ver[1] <= 12):
                warnings.append(f"runner_python 版本为 {ver[0]}.{ver[1]}，cowork_runner 推荐 Python 3.9–3.12")
            miss = pinfo.get("missing") or []
            if miss:
                warnings.append(f"runner_python 缺少部分跑测/文档依赖: {miss}")
        except Exception:
            warnings.append("无法解析 runner_python 探针输出")
    else:
        issues.append(f"runner_python 无效: {py_exe}")

    for w in warnings:
        print(f"WARN: {w}")
    for e in issues:
        print(f"ERROR: {e}")

    print(f"\nInit check: warnings={len(warnings)} | errors={len(issues)}")
    return 1 if issues else 0


# ---------------------------------------------------------------------------
# Subcommand 2: deploy
# ---------------------------------------------------------------------------
def cmd_deploy(args: argparse.Namespace) -> int:
    _, cfg = load_env_config(args.config)
    eff = resolve_effective_paths(cfg)
    art_dir = Path(args.artifact_dir).resolve() if args.artifact_dir else None
    mappings, notes = build_layer_mappings(args.layer, eff, args.plugin, art_dir)

    # 1. Check running WPS processes before touching files
    running = find_running_wps_processes()
    if running and not args.dry_run:
        if not args.stop_wps:
            raise FixkitError(
                f"检测到 WPS 进程正在运行 ({', '.join(running)})；为防误杀未保存文档，"
                "请先保存关闭 WPS，或显式传 --stop-wps 确认终止后再部署"
            )
        stopped = stop_wps_processes()
        print(f"Stopped WPS processes: {stopped}")

    # 2. Check __attr.plg unlock requirement on pool targets
    unlocker = eff["attr_plg_unlocker"]
    unlocked_attr_plgs: set[Path] = set()
    for m in mappings:
        if m["is_pool"]:
            pool_dir: Path = m.get("pool_dir") or m["dst_dir"]
            attr_plg = pool_dir / "__attr.plg"
            if attr_plg in unlocked_attr_plgs:
                continue
            if attr_plg.is_file() and not args.skip_unlock:
                if args.dry_run:
                    print(f"[DRY-RUN] Pool dir contains __attr.plg (will unlock): {attr_plg}")
                    unlocked_attr_plgs.add(attr_plg)
                else:
                    if not unlocker or not unlocker.is_file():
                        raise FixkitError(
                            f"下发插件池存在 {attr_plg}，未解锁会导致 WPS 启动后还原覆盖；"
                            "请在 env.local.json 配置 tools.attr_plg_unlocker（如 WPSAttrPlgUnlocker.exe），"
                            "或先手工解锁后传 --skip-unlock"
                        )
                    r_u = subprocess.run([str(unlocker), str(attr_plg)], capture_output=True, text=True, timeout=30)
                    if r_u.returncode != 0:
                        raise FixkitError(f"解锁 __attr.plg 失败 ({attr_plg}): {r_u.stderr or r_u.stdout}")
                    print(f"Unlocked: {attr_plg}")
                    unlocked_attr_plgs.add(attr_plg)

    if args.dry_run:
        for m in mappings:
            print(f"[DRY-RUN] {m['label']}: {len(m['files'])} files -> {m['dst_dir']}")
        for n in notes:
            print(f"NOTE: {n}")
        return 0

    backup_root = Path(args.backup_dir).resolve() if args.backup_dir else Path(tempfile.mkdtemp(prefix="fixkit_backup_")).resolve()
    backup_root.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, Any] = {
        "layer": args.layer,
        "plugin": args.plugin,
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "backup_root": str(backup_root),
        "replaced": [],
        "added": [],
    }

    manifest_path = backup_root / "deploy_manifest.json"
    try:
        for idx_m, m in enumerate(mappings, 1):
            dst_dir: Path = m["dst_dir"]
            dst_dir.mkdir(parents=True, exist_ok=True)
            for src_file, rel in m["files"]:
                dst_file = dst_dir / Path(rel)
                dst_file.parent.mkdir(parents=True, exist_ok=True)
                if dst_file.is_file():
                    bak_file = backup_root / f"t{idx_m}" / Path(rel)
                    bak_file.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(dst_file, bak_file)
                    manifest["replaced"].append(
                        {
                            "target": m["label"],
                            "dst": str(dst_file),
                            "backup": str(bak_file),
                            "orig_sha256": sha256_file(bak_file),
                        }
                    )
                else:
                    manifest["added"].append({"target": m["label"], "dst": str(dst_file)})
                shutil.copy2(src_file, dst_file)
    except OSError as exc:
        manifest["partial_failure"] = True
        manifest["error"] = f"{type(exc).__name__}: {exc}"
        write_json(manifest_path, manifest)
        raise FixkitError(
            f"部署中途发生文件写入异常（可能被占用或只读）: {exc}\n"
            f"已落盘部分回滚清单，请立即运行: fixkit.py rollback --manifest \"{manifest_path}\""
        ) from exc

    write_json(manifest_path, manifest)

    check = verify_layer_hashes(args.layer, eff, args.plugin, art_dir)
    print(
        f"Deploy finished: layer={args.layer} | replaced={len(manifest['replaced'])} | "
        f"added={len(manifest['added'])} | verify_passed={check['passed']} | manifest={manifest_path}"
    )
    for n in notes:
        print(f"NOTE: {n}")
    if not check["passed"]:
        print("ERROR: 部署后 SHA256 校验未通过，可用 fixkit.py rollback 回滚:", check["mismatches"][:5])
        return 1
    return 0


# ---------------------------------------------------------------------------
# Subcommand 3: rollback
# ---------------------------------------------------------------------------
def cmd_rollback(args: argparse.Namespace) -> int:
    manifest_path = Path(args.manifest).resolve()
    manifest = load_json(manifest_path)

    running = find_running_wps_processes()
    if running:
        if not args.stop_wps:
            raise FixkitError(f"回滚前检测到 WPS 正在运行 ({', '.join(running)})，请先关闭或传 --stop-wps")
        stop_wps_processes()

    restored = 0
    removed = 0
    errors: list[str] = []

    for item in manifest.get("replaced", []):
        dst = Path(item["dst"])
        bak = Path(item["backup"])
        if not bak.is_file():
            errors.append(f"备份文件缺失: {bak}")
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(bak, dst)
        if item.get("orig_sha256") and sha256_file(dst) != item["orig_sha256"]:
            errors.append(f"回滚后哈希不匹配: {dst}")
        else:
            restored += 1

    for item in manifest.get("added", []):
        dst = Path(item["dst"])
        if dst.is_file():
            dst.unlink()
            removed += 1

    print(f"Rollback finished: restored={restored} | removed_added={removed} | errors={len(errors)}")
    for e in errors:
        print(f"ERROR: {e}")
    return 1 if errors else 0


# ---------------------------------------------------------------------------
# Subcommand 4: check-deploy
# ---------------------------------------------------------------------------
def cmd_check_deploy(args: argparse.Namespace) -> int:
    _, cfg = load_env_config(args.config)
    eff = resolve_effective_paths(cfg)
    art_dir = Path(args.artifact_dir).resolve() if args.artifact_dir else None
    result = verify_layer_hashes(args.layer, eff, args.plugin, art_dir)

    if args.out:
        write_json(Path(args.out), result)
    print(
        f"Deploy check: layer={result['layer']} | checked={result['checked_files']} | "
        f"mismatches={result['mismatch_count']} | passed={result['passed']}"
    )
    for t in result["targets"]:
        print(f"  - {t['label']}: matched={t['matched']} mismatched={t['mismatched']} ({t['dst_dir']})")
    for n in result["notes"]:
        print(f"NOTE: {n}")
    for mm in result["mismatches"][:10]:
        print(f"ERROR: [{mm['target']}] {mm['rel']} -> {mm['reason']}")
    return 0 if result["passed"] else 1


# ---------------------------------------------------------------------------
# Subcommand 5: run-case
# ---------------------------------------------------------------------------
def build_isolated_temp_bank(bundle: Path, tag: str) -> tuple[Path, dict[str, Any], str]:
    """Build a standalone cowork_runner-compliant single-question bank in resolved %TEMP%."""
    meta = load_json(bundle / "case_meta.json")
    for req_k in ("kind", "app_type", "scenario", "file_to_open", "expected_files"):
        if not meta.get(req_k):
            raise FixkitError(f"bundle case_meta.json 缺少必填字段: {req_k}")
    if str(meta["app_type"]).upper() not in VALID_APP_TYPES:
        raise FixkitError(f"bundle app_type 无效: {meta['app_type']!r}")

    runner_files = bundle / "runner_files"
    if not runner_files.is_dir():
        raise FixkitError(f"bundle 缺少 runner_files/: {runner_files}")

    # Resolve eliminates Windows 8.3 short paths (which run_workspace.py rejects!)
    tmp_root = Path(tempfile.mkdtemp(prefix=f"fixkit_bank_{tag}_")).resolve()
    q_dir = tmp_root / "exam_questions" / "Q901"
    q_dir.mkdir(parents=True, exist_ok=True)

    # Real file copy (never symlinks)
    for p in runner_files.iterdir():
        if p.is_file():
            if p.name.lower().startswith("scoring"):
                raise FixkitError(f"runner_files/ 包含非法评分文件: {p.name}")
            shutil.copy2(p, q_dir / p.name)

    paper_id = f"local_fix_{re.sub(r'[^A-Za-z0-9_-]', '_', tag)}"
    q_entry: dict[str, Any] = {
        "id": "Q901",
        "kind": meta["kind"],
        "app_type": meta["app_type"],
        "scenario": meta["scenario"],
        "expected_files": meta["expected_files"],
        "file_to_open": meta["file_to_open"],
    }
    if meta.get("output_files"):
        q_entry["output_files"] = meta["output_files"]

    write_json(tmp_root / "exam_questions.json", {"paperId": paper_id, "questions": [q_entry]})
    # Do NOT set runPlan.end (conflicts with --count 1 in exam.py)
    write_json(
        tmp_root / "exam_config.json",
        {
            "paperIdList": [paper_id],
            "runPlan": {"start": "Q901", "count": 1, "scene": "all"},
            "caseSource": "local",
        },
    )
    # input_attachments.json MUST contain "Q901" even when empty
    att_list = meta.get("input_attachments") if isinstance(meta.get("input_attachments"), list) else []
    write_json(tmp_root / "input_attachments.json", {"questions": {"Q901": att_list}})
    return tmp_root, meta, paper_id


def preflight_scoring_xml(xml_path: Path) -> None:
    """Validate Scoring.xml syntax & supported engine before launching WPS."""
    if not xml_path.is_file():
        raise FixkitError(f"复现包缺少 scorer_files/Scoring.xml: {xml_path}")
    import xml.etree.ElementTree as ET

    try:
        root = ET.parse(xml_path).getroot()
    except ET.ParseError as exc:
        raise FixkitError(f"Scoring.xml XML 语法错误 ({xml_path}): {exc}") from exc
    local_engine = root.get("LocalEngine")
    if local_engine:
        raise FixkitError(
            f"Scoring.xml 使用 LocalEngine={local_engine!r}，run-case 原生 word_score 引擎暂不支持此规则类型"
        )
    if not root.findall(".//ScorePointGroup"):
        raise FixkitError(f"Scoring.xml 缺少 <ScorePointGroup>: {xml_path}")


def cmd_run_case(args: argparse.Namespace) -> int:
    bundle = Path(args.bundle).resolve()
    if not bundle.is_dir():
        raise FixkitError(f"复现包目录不存在: {bundle}")

    xml_path = bundle / "scorer_files" / "Scoring.xml"
    preflight_scoring_xml(xml_path)

    _, cfg = load_env_config(args.config)
    eff = resolve_effective_paths(cfg)
    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    tmp_bank, meta, paper_id = build_isolated_temp_bank(bundle, args.tag)
    try:
        if args.dry_run:
            dry_info = {
                "dry_run": True,
                "tag": args.tag,
                "paper_id": paper_id,
                "tmp_bank": str(tmp_bank),
                "question_files": sorted(p.name for p in (tmp_bank / "exam_questions" / "Q901").iterdir()),
                "exam_config": load_json(tmp_bank / "exam_config.json"),
                "input_attachments": load_json(tmp_bank / "input_attachments.json"),
                "target_office6": str(eff["target_office6"]),
            }
            write_json(out_dir / "dry_run_check.json", dry_info)
            print(f"DRY-RUN OK: isolated bank valid ({len(dry_info['question_files'])} files) -> {out_dir / 'dry_run_check.json'}")
            return 0

        runner_dir = eff["cowork_runner_dir"]
        score_engine_dir = eff["score_engine_dir"]
        py_exe = eff["runner_python"]
        if not runner_dir or not (runner_dir / "run.py").is_file():
            raise FixkitError(f"找不到 cowork_runner/run.py ({runner_dir})，请先运行 fixkit.py init-env")
        if not score_engine_dir or not (score_engine_dir / "word_score").is_dir():
            raise FixkitError(f"找不到 score_engine/word_score ({score_engine_dir})")
        if not py_exe or not py_exe.is_file():
            raise FixkitError(f"runner_python 无效: {py_exe}")

        sub_env = dict(os.environ)
        sub_env["PYTHONIOENCODING"] = "utf-8"
        # Prepend runner_python dir so internal `["python", ...]` calls use the exact same interpreter
        sub_env["PATH"] = str(py_exe.parent) + os.pathsep + sub_env.get("PATH", "")
        if eff["target_office6"] and eff["target_office6"].is_dir():
            sub_env["WPS_ROOT"] = str(eff["target_office6"])

        cmd = [
            str(py_exe),
            str(runner_dir / "run.py"),
            "--bank",
            str(tmp_bank),
            "--start",
            "Q901",
            "--count",
            "1",
            "--scene",
            "all",
            "--force",
        ]

        runs_records: list[dict[str, Any]] = []
        repeat = max(1, int(args.repeat))
        for run_idx in range(1, repeat + 1):
            proc = subprocess.run(cmd, cwd=str(runner_dir), env=sub_env, capture_output=True, text=True, encoding="utf-8", errors="replace")
            m_rd = re.search(r"^Run directory:\s*(.+)$", proc.stdout, re.M)
            if not m_rd:
                raise FixkitError(f"第 {run_idx} 次跑测未输出 Run directory (rc={proc.returncode}):\n{proc.stdout[-800:]}\n{proc.stderr[-800:]}")
            run_root = Path(m_rd.group(1).strip()).resolve()
            report_file = run_root / "report" / paper_id / f"{paper_id}_Q901.txt"
            traces_file = run_root / "report" / paper_id / f"{paper_id}_Q901.traces.json"
            answers_dir = run_root / "exam_questions" / "Q901"

            run_out = out_dir if repeat == 1 else (out_dir / f"run_{run_idx}")
            run_out.mkdir(parents=True, exist_ok=True)
            ans_copy = run_out / "answers"

            try:
                if not report_file.is_file():
                    raise FixkitError(f"跑测报告缺失: {report_file}")
                shutil.copy2(report_file, run_out / report_file.name)
                if traces_file.is_file():
                    shutil.copy2(traces_file, run_out / traces_file.name)
                report_txt = report_file.read_text(encoding="utf-8", errors="replace")
                hit_err_markers = [mk for mk in REPORT_ERROR_MARKERS if mk in report_txt]
                if hit_err_markers:
                    raise FixkitError(
                        f"cowork_runner 执行失败（命中 {hit_err_markers}），报告已保存至: {run_out / report_file.name}"
                    )
                if ans_copy.exists():
                    shutil.rmtree(ans_copy)
                shutil.copytree(answers_dir, ans_copy)
            finally:
                if not args.keep_runner_dir and run_root.is_dir():
                    shutil.rmtree(run_root, ignore_errors=True)

            # Score via local word_score with full doc_by_name + exam_dir
            if str(score_engine_dir) not in sys.path:
                sys.path.insert(0, str(score_engine_dir))
            from word_score.doc_assign import assign_docs_to_groups
            from word_score.engine import score_docx
            from word_score.rules import load_scoring_xml

            try:
                spec_xml = load_scoring_xml(xml_path)
                docs = [p for p in sorted(ans_copy.glob("*.docx")) if p.is_file() and not p.name.startswith("~$")]
                if not docs:
                    raise FixkitError(f"答卷目录无 .docx 文件: {ans_copy}")
                mapping = assign_docs_to_groups(spec_xml, docs)
                res = score_docx(next(iter(mapping.values())), xml_path, backend="python", doc_by_name=mapping, exam_dir=ans_copy)
            except FixkitError:
                raise
            except Exception as exc:
                raise FixkitError(f"word_score 评分失败: {type(exc).__name__}: {exc}") from exc
            if res.error_msg:
                raise FixkitError(f"word_score 评分异常: {res.error_msg}")
            if float(res.full_score) <= 0:
                raise FixkitError(f"word_score 返回无效满分 full_score={res.full_score}（请检查 Scoring.xml 规则配置）")

            final_doc_errors: list[dict[str, str]] = []
            for dpath in mapping.values():
                final_doc_errors.extend(scan_final_docx_errors(dpath))

            # Optional trace collection
            trace_status = "skipped_offline"
            trace_metrics: dict[str, Any] = {}
            sid, tids = parse_runner_traces_json(run_out / traces_file.name)
            if not args.skip_trace:
                if not tids:
                    trace_status = "capture_failed"
                elif not eff["fetch_trace_path"] or not eff["tracekit_path"]:
                    trace_status = "skipped_offline"
                else:
                    t_local = run_out / "traces"
                    t_local.mkdir(parents=True, exist_ok=True)
                    fetch_ok = False
                    auth_needed = False
                    for attempt in range(3):
                        all_ok = True
                        for tid in tids:
                            rf = subprocess.run(
                                [
                                    sys.executable,
                                    "-X",
                                    "utf8",
                                    str(eff["fetch_trace_path"]),
                                    "fetch",
                                    tid,
                                    "--env",
                                    eff["trace_env"],
                                    "--out",
                                    str(t_local),
                                ],
                                capture_output=True,
                                text=True,
                                encoding="utf-8",
                                errors="replace",
                                timeout=60,
                            )
                            if rf.returncode == 3:
                                auth_needed = True
                                all_ok = False
                                break
                            if rf.returncode != 0 or not (t_local / f"{tid}.txt").is_file():
                                all_ok = False
                        if auth_needed:
                            break
                        if all_ok:
                            fetch_ok = True
                            break
                        time.sleep(3 * (attempt + 1))

                    if auth_needed:
                        trace_status = "auth_required"
                    elif fetch_ok:
                        tk = load_python_module(eff["tracekit_path"], "cowork_tracekit")
                        sess = tk.analyze_session(t_local, tids)
                        if sess.get("no_trace"):
                            trace_status = "capture_failed"
                        else:
                            trace_status = "ok"
                            trace_metrics = {
                                "session_id": sid,
                                "trace_ids": tids,
                                "chat_turns": sess.get("chat_turns", 0),
                                "tool_calls": sess.get("tool_calls", 0),
                                "error_count": len(sess.get("error_spans", [])),
                                "doc_error_text_count": len(sess.get("doc_error_texts", [])),
                                "active_turn_wall_ms": sess.get("timing", {}).get("active_turn_wall_ms"),
                                "signals": sess.get("signals", []),
                                "channel_counts": sess.get("channel_counts", {}),
                            }
                    else:
                        trace_status = "capture_failed"

            post_deploy_ok: bool | None = None
            if args.verify_layer is not None:
                art_d = Path(args.artifact_dir).resolve() if args.artifact_dir else None
                post_chk = verify_layer_hashes(args.verify_layer, eff, args.plugin, art_d)
                post_deploy_ok = bool(post_chk["passed"])

            runs_records.append(
                {
                    "run_index": run_idx,
                    "tag": args.tag,
                    "bundle": str(bundle),
                    "total_score": round(float(res.total_score), 6),
                    "full_score": round(float(res.full_score), 6),
                    "points": [
                        {
                            "score_id": p.score_id,
                            "desc": p.desc,
                            "actual_score": round(float(p.actual_score), 6),
                            "full_score": round(float(p.full_score), 6),
                            "passed": bool(p.passed),
                        }
                        for p in res.detail
                    ],
                    "final_doc_errors": final_doc_errors,
                    "trace_status": trace_status,
                    "trace_metrics": trace_metrics,
                    "post_run_deploy_ok": post_deploy_ok,
                }
            )

        # Primary snapshot uses worst score across repeats (conservative gate)
        primary = min(runs_records, key=lambda r: r["total_score"])
        snapshot = dict(primary)
        if repeat > 1:
            snapshot["repeat_count"] = repeat
            snapshot["all_runs"] = runs_records

        snap_path = out_dir / "snapshot.json"
        write_json(snap_path, snapshot)
        print(
            f"Run-case ({args.tag}) -> {snap_path} | score={snapshot['total_score']}/{snapshot['full_score']} | "
            f"final_doc_errors={len(snapshot['final_doc_errors'])} | trace_status={snapshot['trace_status']} | "
            f"post_run_deploy_ok={snapshot['post_run_deploy_ok']}"
        )
        if snapshot["post_run_deploy_ok"] is False:
            print("ERROR: 运行后二次哈希复核失败（疑似被 .sandbox-skills-ok 或 download.7z 还原）")
            return 1
        return 0
    finally:
        shutil.rmtree(tmp_bank, ignore_errors=True)


# ---------------------------------------------------------------------------
# Subcommand 6: diff
# ---------------------------------------------------------------------------
def evaluate_before_reproduced(before: dict[str, Any], force_perf_track: bool = False) -> tuple[bool, str]:
    score = float(before.get("total_score", 0))
    doc_errs = before.get("final_doc_errors") or []
    tm = before.get("trace_metrics") or {}
    t_status = before.get("trace_status")
    errs = int(tm.get("error_count", 0))
    sigs = set(tm.get("signals") or []) & FATAL_PROCESS_SIGNALS

    if score < 100.0 or doc_errs:
        return True, f"Before 存在功能缺陷 (score={score}, final_doc_errors={len(doc_errs)})"
    if t_status == "ok" and (errs > 0 or sigs):
        return True, f"Before 满分但存在过程异常 (error_count={errs}, signals={sorted(sigs)})"
    if force_perf_track and t_status == "ok" and (tm.get("active_turn_wall_ms") or tm.get("tool_calls")):
        return True, f"显式性能优化轨 (before wall={tm.get('active_turn_wall_ms')}ms, tools={tm.get('tool_calls')})"
    return False, "Before 已满分、终态无报错且过程完全健康，问题在当前环境未复现"


def cmd_diff(args: argparse.Namespace) -> int:
    before_path = Path(args.before).resolve()
    after_path = Path(args.after).resolve()
    reg_path = Path(args.regression).resolve() if args.regression else None

    before = load_json(before_path)
    after = load_json(after_path)
    reg_list = load_json(reg_path) if reg_path else []
    if not isinstance(reg_list, list):
        raise FixkitError("--regression 文件必须是 JSON 数组")

    errors: list[str] = []
    warnings: list[str] = []

    b_score = float(before.get("total_score", 0))
    a_score = float(after.get("total_score", 0))
    b_tm = before.get("trace_metrics") or {}
    a_tm = after.get("trace_metrics") or {}
    b_doc_errs = before.get("final_doc_errors") or []
    a_doc_errs = after.get("final_doc_errors") or []

    force_perf = args.track == "performance"
    # 0. Before reproduction check
    reproduced, repro_msg = evaluate_before_reproduced(before, force_perf_track=force_perf)
    if not reproduced:
        errors.append(f"Before 门禁未通过: {repro_msg}")

    # 0b. Post-run deploy integrity check
    if after.get("post_run_deploy_ok") is False:
        errors.append("After 运行后二次哈希复核失败（疑似部署文件被 WPS 还原）")

    # 1. Dual-track score gate + final doc error gate
    if args.track == "functional":
        track = "functional"
    elif args.track == "performance":
        track = "performance_stability"
    else:
        track = "functional" if (b_score < 100.0 or len(b_doc_errs) > 0) else "performance_stability"

    if track == "functional":
        if not math.isclose(a_score, 100.0, abs_tol=1e-4):
            errors.append(f"功能修复门禁未通过: before={b_score} -> after={a_score} (需满 100)")
        elif b_score < 100.0 and a_score <= b_score:
            errors.append(f"功能修复门禁未通过: before={b_score} -> after={a_score} (需严格提分)")
    else:
        if not math.isclose(a_score, 100.0, abs_tol=1e-4):
            errors.append(f"性能/稳定性修复不可降分: before={b_score} -> after={a_score}")

    if a_doc_errs:
        errors.append(f"终态答卷 .docx 仍残留 {len(a_doc_errs)} 处域错误文本: {[e.get('marker') for e in a_doc_errs[:5]]}")

    # 2. Process health gate
    a_tstatus = str(after.get("trace_status") or "unknown")
    process_degraded = a_tstatus != "ok"
    if process_degraded:
        msg = f"After trace_status={a_tstatus}（过程健康度未核验）"
        if track == "performance_stability":
            errors.append(msg + "；性能/稳定性修复轨必须提供有效 After trace 证明过程改善，不可用 --allow-no-trace 豁免")
        elif args.allow_no_trace:
            warnings.append(msg + " — 已通过 --allow-no-trace 显式放行")
        else:
            errors.append(msg + "；请补拉 trace，或确认无需过程核验时显式传 --allow-no-trace")
    else:
        a_fatal = sorted(set(a_tm.get("signals") or []) & FATAL_PROCESS_SIGNALS)
        if a_fatal:
            errors.append(f"After 存在致命过程信号: {a_fatal}")

        b_errs = int(b_tm.get("error_count", 0)) if before.get("trace_status") == "ok" else None
        a_errs = int(a_tm.get("error_count", 0))
        b_tools = int(b_tm.get("tool_calls", 0)) if before.get("trace_status") == "ok" else None
        a_tools = int(a_tm.get("tool_calls", 0))
        b_wall = b_tm.get("active_turn_wall_ms") if before.get("trace_status") == "ok" else None
        a_wall = a_tm.get("active_turn_wall_ms")

        if b_errs is not None and (a_errs - b_errs) > args.max_error_increase:
            errors.append(f"After 报错数上升 ({b_errs} -> {a_errs}，允许增量 <= {args.max_error_increase})")
        if b_tools and b_tools > 0 and (a_tools / b_tools) > args.max_tool_ratio:
            errors.append(f"After 工具步数疑似绕路暴涨 ({b_tools} -> {a_tools}，上限倍率 {args.max_tool_ratio}x)")
        if b_wall and b_wall > 0 and a_wall is not None and (float(a_wall) / float(b_wall)) > args.max_wall_ratio:
            errors.append(f"After 有效耗时退化 ({b_wall}ms -> {a_wall}ms，上限倍率 {args.max_wall_ratio}x)")

        if track == "performance_stability":
            b_fatal = set(b_tm.get("signals") or []) & FATAL_PROCESS_SIGNALS
            improved = (
                (len(b_fatal) > 0 and len(a_fatal) == 0)
                or (b_errs is not None and a_errs < b_errs)
                or (b_wall and a_wall is not None and float(a_wall) <= float(b_wall) * 0.8)
                or (b_tools and a_tools <= b_tools * 0.8)
            )
            if not improved:
                errors.append("性能/稳定性修复轨未观察到过程指标显著改善（信号/报错/耗时/步数均无明显下降）")

    # 3. Regression gate
    reg_failures: list[str] = []
    for item in reg_list:
        cid = item.get("case_id", "unknown")
        rb = float(item.get("before_score", 0))
        ra = float(item.get("after_score", 0))
        rf = sorted(set(item.get("after_fatal_signals") or []) & FATAL_PROCESS_SIGNALS)
        if ra < rb:
            reg_failures.append(f"关联题 {cid} 降分: {rb} -> {ra}")
        if rf:
            reg_failures.append(f"关联题 {cid} 出现严重过程信号: {rf}")
    errors.extend(reg_failures)

    passed = len(errors) == 0
    diff_data = {
        "passed": passed,
        "track": track,
        "explicit_track": args.track,
        "before_sha256": sha256_file(before_path),
        "after_sha256": sha256_file(after_path),
        "regression_sha256": sha256_file(reg_path) if reg_path else None,
        "before_reproduced": reproduced,
        "process_degraded": process_degraded,
        "thresholds": {
            "max_error_increase": args.max_error_increase,
            "max_tool_ratio": args.max_tool_ratio,
            "max_wall_ratio": args.max_wall_ratio,
        },
        "before": {
            "total_score": b_score,
            "final_doc_errors": len(before.get("final_doc_errors") or []),
            "trace_status": before.get("trace_status"),
            "error_count": b_tm.get("error_count"),
            "tool_calls": b_tm.get("tool_calls"),
            "active_turn_wall_ms": b_tm.get("active_turn_wall_ms"),
            "signals": b_tm.get("signals", []),
        },
        "after": {
            "total_score": a_score,
            "final_doc_errors": len(a_doc_errs),
            "trace_status": a_tstatus,
            "error_count": a_tm.get("error_count"),
            "tool_calls": a_tm.get("tool_calls"),
            "active_turn_wall_ms": a_tm.get("active_turn_wall_ms"),
            "signals": a_tm.get("signals", []),
        },
        "regression_count": len(reg_list),
        "warnings": warnings,
        "errors": errors,
    }

    report_path = Path(args.out).resolve()
    diff_json_path = report_path.with_name("diff.json")
    write_json(diff_json_path, diff_data)

    md_lines = [
        f"# 修复验收报告（{'PASS' if passed else 'FAIL'}）",
        "",
    ]
    if process_degraded:
        md_lines.extend(["> **注意：本次验收处于 DEGRADED 模式，过程健康度（Trace）未核验。**", ""])
    md_lines.extend(
        [
            f"- **验收轨道**：`{track}`",
            f"- **Before 复现确认**：{repro_msg}",
            f"- **关联防退化题数**：{len(reg_list)}",
            "",
            "## Before vs After 双维对比",
            "",
            "| 维度 | Before | After |",
            "|---|---:|---:|",
            f"| 评分结果 | {b_score} / 100 | {a_score} / 100 |",
            f"| 终态 `.docx` 域错误 | {len(before.get('final_doc_errors') or [])} | {len(a_doc_errs)} |",
            f"| Trace 状态 | `{before.get('trace_status')}` | `{a_tstatus}` |",
            f"| 工具调用次数 | {b_tm.get('tool_calls', 'N/A')} | {a_tm.get('tool_calls', 'N/A')} |",
            f"| 工具报错次数 | {b_tm.get('error_count', 'N/A')} | {a_tm.get('error_count', 'N/A')} |",
            f"| 有效耗时 (ms) | {b_tm.get('active_turn_wall_ms', 'N/A')} | {a_tm.get('active_turn_wall_ms', 'N/A')} |",
            f"| 异常信号 | `{', '.join(b_tm.get('signals', [])) or '无'}` | `{', '.join(a_tm.get('signals', [])) or '无'}` |",
            "",
        ]
    )
    if warnings:
        md_lines.append("## 告警")
        md_lines.extend(f"- {w}" for w in warnings)
        md_lines.append("")
    if errors:
        md_lines.append("## 未通过门禁")
        md_lines.extend(f"- {e}" for e in errors)
        md_lines.append("")

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(md_lines), encoding="utf-8")
    print(f"Diff finished: passed={passed} | track={track} | warnings={len(warnings)} | errors={len(errors)} -> {report_path}")
    for w in warnings:
        print(f"WARN: {w}")
    for e in errors:
        print(f"ERROR: {e}")
    return 0 if passed else 1


# ---------------------------------------------------------------------------
# Subcommand 7: verify-fix
# ---------------------------------------------------------------------------
def cmd_verify_fix(args: argparse.Namespace) -> int:
    work = Path(args.work_dir).resolve()
    if not work.is_dir():
        raise FixkitError(f"工作目录不存在: {work}")

    errors: list[str] = []
    warnings: list[str] = []

    before_p = work / "before" / "snapshot.json"
    after_p = work / "after" / "snapshot.json"
    diff_p = work / "diff.json"
    report_p = work / "fix_report.md"

    for label, p in (
        ("before/snapshot.json", before_p),
        ("after/snapshot.json", after_p),
        ("diff.json", diff_p),
        ("fix_report.md", report_p),
    ):
        if not p.is_file():
            errors.append(f"缺少必要验收产物: {label}")

    d_obj: dict[str, Any] = {}
    if diff_p.is_file():
        d_obj = load_json(diff_p)
        for req_f in ("passed", "track", "before", "after", "before_sha256", "after_sha256"):
            if req_f not in d_obj or d_obj.get(req_f) in (None, ""):
                errors.append(f"diff.json 缺少必填字段: {req_f}（请重跑 fixkit.py diff）")
        if d_obj.get("passed") is not True:
            errors.append(f"diff.json 未通过 (errors={d_obj.get('errors')})")
        if d_obj.get("process_degraded"):
            warnings.append("diff.json 为 DEGRADED 模式（过程健康度未核验）")

    force_perf = d_obj.get("explicit_track") == "performance"
    if before_p.is_file():
        b_obj = load_json(before_p)
        repro_ok, repro_msg = evaluate_before_reproduced(b_obj, force_perf_track=force_perf)
        if not repro_ok:
            errors.append(f"Before 未复现: {repro_msg}")
        if d_obj.get("before_sha256") and d_obj["before_sha256"] != sha256_file(before_p):
            errors.append("before/snapshot.json 在 diff 后被修改（before_sha256 不一致），必须重跑 diff")

    if after_p.is_file():
        a_obj = load_json(after_p)
        if a_obj.get("post_run_deploy_ok") is False:
            errors.append("after/snapshot.json 标记运行后二次哈希复核失败")
        if d_obj.get("after_sha256") and d_obj["after_sha256"] != sha256_file(after_p):
            errors.append("after/snapshot.json 在 diff 后被修改（after_sha256 不一致），必须重跑 diff")
        if not math.isclose(float(a_obj.get("total_score", 0)), 100.0, abs_tol=1e-4):
            errors.append(f"after/snapshot.json 得分非满分 100: {a_obj.get('total_score')}")
        if a_obj.get("final_doc_errors"):
            errors.append(f"after/snapshot.json 终态答卷仍残留域错误: {len(a_obj['final_doc_errors'])} 处")

    if report_p.is_file():
        txt = report_p.read_text(encoding="utf-8")
        if not txt.strip():
            errors.append("fix_report.md 为空")
        if SECRET_RE.search(txt):
            errors.append("fix_report.md 疑似包含未脱敏凭据/JWT")

    print(f"Verify-fix ({work.name}): warnings={len(warnings)} | errors={len(errors)}")
    for w in warnings:
        print(f"WARN: {w}")
    for e in errors:
        print(f"ERROR: {e}")
    return 1 if errors else 0


# ---------------------------------------------------------------------------
# CLI entrypoint
# ---------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="cowork-fix-and-verify cross-machine deterministic CLI")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init-env", help="Probe machine environment and write shared env.local.json")
    p_init.add_argument("--config", default=None)
    p_init.add_argument("--write", action="store_true", help="Write/update env.local.json")
    p_init.add_argument("--kos-repo")
    p_init.add_argument("--skills-src")
    p_init.add_argument("--kwpsapiex-src")
    p_init.add_argument("--cpp-branch")
    p_init.add_argument("--target-mode", choices=["installed", "build"])
    p_init.add_argument("--build-office6")
    p_init.add_argument("--runner-python")
    p_init.add_argument("--trace-env", choices=["test", "gray", "prod"])
    p_init.add_argument("--attr-plg-unlocker")

    p_dep = sub.add_parser("deploy", help="Safely backup, unlock, deploy layer artifacts, and verify SHA256")
    p_dep.add_argument("--layer", type=int, choices=[1, 2, 3], required=True)
    p_dep.add_argument("--plugin", help="Plugin name (required for layer 3)")
    p_dep.add_argument("--artifact-dir", help="Built artifact directory (required for layer 3)")
    p_dep.add_argument("--backup-dir", help="Backup & deploy_manifest.json directory")
    p_dep.add_argument("--stop-wps", action="store_true", help="Confirm stopping running WPS processes")
    p_dep.add_argument("--skip-unlock", action="store_true", help="Skip __attr.plg unlock (already unlocked)")
    p_dep.add_argument("--dry-run", action="store_true")
    p_dep.add_argument("--config", default=None)

    p_rb = sub.add_parser("rollback", help="Restore files from deploy_manifest.json")
    p_rb.add_argument("--manifest", required=True)
    p_rb.add_argument("--stop-wps", action="store_true")

    p_cd = sub.add_parser("check-deploy", help="Read-only SHA256 check across all deployed replicas")
    p_cd.add_argument("--layer", type=int, choices=[1, 2, 3], required=True)
    p_cd.add_argument("--plugin")
    p_cd.add_argument("--artifact-dir")
    p_cd.add_argument("--out")
    p_cd.add_argument("--config", default=None)

    p_rc = sub.add_parser("run-case", help="Run standalone bundle in isolated temp bank and collect snapshot")
    p_rc.add_argument("--bundle", required=True)
    p_rc.add_argument("--tag", required=True, help="e.g. before | after")
    p_rc.add_argument("--out", required=True)
    p_rc.add_argument("--repeat", type=int, default=1)
    p_rc.add_argument("--dry-run", action="store_true")
    p_rc.add_argument("--skip-trace", action="store_true")
    p_rc.add_argument("--keep-runner-dir", action="store_true")
    p_rc.add_argument("--verify-layer", type=int, choices=[1, 2, 3], default=None)
    p_rc.add_argument("--plugin")
    p_rc.add_argument("--artifact-dir")
    p_rc.add_argument("--config", default=None)

    p_df = sub.add_parser("diff", help="Dual-track Before/After diff and report generation")
    p_df.add_argument("--before", required=True)
    p_df.add_argument("--after", required=True)
    p_df.add_argument("--regression", default=None)
    p_df.add_argument("--out", required=True)
    p_df.add_argument("--track", choices=["auto", "functional", "performance"], default="auto")
    p_df.add_argument("--allow-no-trace", action="store_true")
    p_df.add_argument("--max-error-increase", type=int, default=0)
    p_df.add_argument("--max-tool-ratio", type=float, default=1.5)
    p_df.add_argument("--max-wall-ratio", type=float, default=1.5)

    p_vf = sub.add_parser("verify-fix", help="Final gate check on fix work directory")
    p_vf.add_argument("work_dir")

    return p


def main() -> int:
    args = build_parser().parse_args()
    dispatch = {
        "init-env": cmd_init_env,
        "deploy": cmd_deploy,
        "rollback": cmd_rollback,
        "check-deploy": cmd_check_deploy,
        "run-case": cmd_run_case,
        "diff": cmd_diff,
        "verify-fix": cmd_verify_fix,
    }
    try:
        return dispatch[args.cmd](args)
    except FixkitError as exc:
        print(f"ERROR: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
