"""
WPS Code Wiki Tool - 查询 WPS 内部代码 Wiki 的命令行工具

用法:
  python wiki_tool.py list [--bundle BUNDLE] [--domain DOMAIN] [--query QUERY]
  python wiki_tool.py info MODULE_NAME
  python wiki_tool.py read MODULE_NAME [DOC_NAME]
  python wiki_tool.py search KEYWORD [--module MODULE] [--limit N]
  python wiki_tool.py classes MODULE_NAME
  python wiki_tool.py deps MODULE_NAME
  python wiki_tool.py arch MODULE_NAME
  python wiki_tool.py diagrams MODULE_NAME

环境变量:
  WPS_WIKI_BASE  Wiki 基础 URL（默认 http://10.160.21.87:28765/）
"""
from __future__ import annotations

import sys
import os
import json
import re
import base64
import urllib.request
import urllib.error
from collections import Counter

sys.stdout.reconfigure(encoding='utf-8')
sys.stderr.reconfigure(encoding='utf-8')

BASE_URL = os.environ.get("WPS_WIKI_BASE", "http://10.160.21.87:28765/")
if not BASE_URL.endswith("/"):
    BASE_URL += "/"

TIMEOUT = 15


def fetch_url(url: str, timeout: int = TIMEOUT) -> str | None:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.read().decode('utf-8')
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise
    except Exception as e:
        print(f"[ERROR] 请求失败: {url} ({e})", file=sys.stderr)
        return None


def get_modules() -> list[dict]:
    html = fetch_url(BASE_URL)
    if not html:
        print("[ERROR] 无法访问 Wiki 主页", file=sys.stderr)
        sys.exit(1)
    match = re.search(r'var\s+MODULES\s*=\s*(\[.*?\]);', html, re.DOTALL)
    if not match:
        print("[ERROR] 无法解析模块列表", file=sys.stderr)
        sys.exit(1)
    return json.loads(match.group(1))


def get_viewer_docs(module_name: str) -> dict[str, str] | None:
    url = f"{BASE_URL}modules/{module_name}/full-docs-viewer.html"
    html = fetch_url(url)
    if not html:
        return None
    scripts = re.findall(r'<script[^>]*>([\s\S]*?)</script>', html)
    for s in scripts:
        s = s.strip()
        if s.startswith('{'):
            end = s.rfind('}')
            try:
                raw_data = json.loads(s[:end + 1])
            except json.JSONDecodeError:
                continue
            docs = {}
            for k, v in raw_data.items():
                try:
                    docs[k] = base64.b64decode(v).decode('utf-8')
                except Exception:
                    docs[k] = v
            return docs
    return None


def cmd_list(args: list[str]):
    """列出模块，支持按 bundle/domain/关键字过滤"""
    bundle_filter = None
    domain_filter = None
    query = None

    i = 0
    while i < len(args):
        if args[i] == "--bundle" and i + 1 < len(args):
            bundle_filter = args[i + 1]; i += 2
        elif args[i] == "--domain" and i + 1 < len(args):
            domain_filter = args[i + 1]; i += 2
        elif args[i] == "--query" and i + 1 < len(args):
            query = args[i + 1].lower(); i += 2
        else:
            query = args[i].lower(); i += 1

    modules = get_modules()
    filtered = modules

    if bundle_filter:
        filtered = [m for m in filtered if m['bundle'] == bundle_filter]
    if domain_filter:
        filtered = [m for m in filtered if domain_filter in m.get('domains', [])]
    if query:
        filtered = [m for m in filtered if query in (m['name'] + '|' + m['path'] + '|' + m['bundle']).lower()]

    filtered.sort(key=lambda m: (-m.get('dependents', 0), m['name']))

    print(f"共 {len(filtered)} 个模块 (总计 {len(modules)} 个)")
    print(f"{'模块名':<30} {'Bundle':<25} {'被依赖':<6} {'域'}")
    print("-" * 100)
    for m in filtered[:50]:
        domains = ','.join(m.get('domains', []))
        print(f"{m['name']:<30} {m['bundle']:<25} {m.get('dependents', 0):<6} {domains}")

    if len(filtered) > 50:
        print(f"\n... 还有 {len(filtered) - 50} 个模块未显示，请缩小搜索范围")

    # Print available bundles and domains
    if not bundle_filter and not domain_filter and not query:
        print(f"\n--- Bundles ---")
        for b, c in Counter(m['bundle'] for m in modules).most_common():
            print(f"  {b}: {c}")
        print(f"\n--- Domains ---")
        all_domains = Counter()
        for m in modules:
            for d in m.get('domains', []):
                all_domains[d] += 1
        for d, c in all_domains.most_common():
            print(f"  {d}: {c}")


def cmd_info(args: list[str]):
    """显示模块概要信息（README.md 内容）"""
    if not args:
        print("用法: wiki_tool.py info MODULE_NAME"); return

    module_name = args[0]
    content = fetch_url(f"{BASE_URL}modules/{module_name}/README.md")
    if not content:
        print(f"[ERROR] 模块 '{module_name}' 不存在或无 README.md")
        return
    print(content)


def cmd_read(args: list[str]):
    """读取模块指定文档

    可用文档名:
      - readme / overview / core-classes / deps-analysis / diagrams (直接可访问)
      - architecture-overview / module-details/Pxx-*.md (需从 viewer 提取)
      - 不带参数时列出该模块的所有可用文档
    """
    if not args:
        print("用法: wiki_tool.py read MODULE_NAME [DOC_NAME]"); return

    module_name = args[0]
    doc_name = args[1] if len(args) > 1 else None

    if not doc_name:
        # List available docs
        docs = get_viewer_docs(module_name)
        if docs:
            print(f"模块 '{module_name}' 可用文档 ({len(docs)} 个):")
            for k in sorted(docs.keys()):
                size = len(docs[k])
                first_line = docs[k].split('\n')[0]
                print(f"  {k:<50} ({size:>6} 字符) {first_line}")
        else:
            print(f"[WARN] 无法获取 viewer 数据，尝试直接文件...")

        # Also check direct files
        direct_files = ['README.md', 'overview.md', 'core-classes.md', 'deps-analysis.md', 'diagrams.md']
        print(f"\n直接可访问的文件:")
        for f in direct_files:
            url = f"{BASE_URL}modules/{module_name}/{f}"
            try:
                req = urllib.request.Request(url, method='HEAD')
                with urllib.request.urlopen(req, timeout=5) as resp:
                    print(f"  [OK] {f}")
            except:
                print(f"  [--] {f}")
        return

    # Map shorthand names
    direct_map = {
        'readme': 'README.md',
        'overview': 'overview.md',
        'core-classes': 'core-classes.md',
        'deps-analysis': 'deps-analysis.md',
        'deps': 'deps-analysis.md',
        'diagrams': 'diagrams.md',
    }

    if doc_name.lower() in direct_map:
        actual = direct_map[doc_name.lower()]
        content = fetch_url(f"{BASE_URL}modules/{module_name}/{actual}")
        if content:
            print(content)
        else:
            print(f"[ERROR] 文件不存在: modules/{module_name}/{actual}")
        return

    # Try from viewer
    docs = get_viewer_docs(module_name)
    if not docs:
        print(f"[ERROR] 无法获取模块 '{module_name}' 的 viewer 数据")
        return

    # Exact match
    if doc_name in docs:
        print(docs[doc_name])
        return

    # Fuzzy match
    matches = [k for k in docs if doc_name.lower() in k.lower()]
    if len(matches) == 1:
        print(docs[matches[0]])
    elif len(matches) > 1:
        print(f"匹配到多个文档，请指定更精确的名称:")
        for m in matches:
            print(f"  {m}")
    else:
        print(f"[ERROR] 未找到文档 '{doc_name}'，可用文档:")
        for k in sorted(docs.keys()):
            print(f"  {k}")


def cmd_search(args: list[str]):
    """在模块文档中搜索关键字"""
    if not args:
        print("用法: wiki_tool.py search KEYWORD [--module MODULE] [--limit N]"); return

    keyword = None
    module_filter = None
    limit = 10

    i = 0
    while i < len(args):
        if args[i] == "--module" and i + 1 < len(args):
            module_filter = args[i + 1]; i += 2
        elif args[i] == "--limit" and i + 1 < len(args):
            limit = int(args[i + 1]); i += 2
        else:
            keyword = args[i]; i += 1

    if not keyword:
        print("[ERROR] 请提供搜索关键字"); return

    keyword_lower = keyword.lower()

    if module_filter:
        # Search within a single module
        docs = get_viewer_docs(module_filter)
        if not docs:
            print(f"[ERROR] 无法获取模块 '{module_filter}' 的文档")
            return

        results = []
        for doc_name, content in docs.items():
            lines = content.split('\n')
            for i_line, line in enumerate(lines, 1):
                if keyword_lower in line.lower():
                    results.append((doc_name, i_line, line.strip()))

        print(f"在模块 '{module_filter}' 中搜索 '{keyword}'，找到 {len(results)} 处匹配:")
        print("-" * 100)
        for doc_name, line_no, line_text in results[:limit * 3]:
            print(f"  [{doc_name}:{line_no}] {line_text[:150]}")
    else:
        # Search across modules - first by module name/path, then by content in top modules
        modules = get_modules()
        name_matches = [m for m in modules if keyword_lower in (m['name'] + '|' + m['path']).lower()]

        if name_matches:
            print(f"=== 模块名/路径匹配 '{keyword}' ({len(name_matches)} 个) ===")
            for m in name_matches[:20]:
                print(f"  {m['name']:<30} {m['bundle']:<20} {m['path']}")

        # Search in README of related modules
        print(f"\n=== 在 README 中搜索 '{keyword}' (前 {limit} 个模块) ===")
        found = 0
        # Prioritize by dependents
        modules_sorted = sorted(modules, key=lambda m: -m.get('dependents', 0))
        for m in modules_sorted:
            if found >= limit:
                break
            content = fetch_url(f"{BASE_URL}modules/{m['name']}/README.md")
            if content and keyword_lower in content.lower():
                # Find matching lines
                lines = content.split('\n')
                matches = [(i, l.strip()) for i, l in enumerate(lines, 1) if keyword_lower in l.lower()]
                print(f"\n  [{m['name']}] ({len(matches)} 处匹配)")
                for line_no, line_text in matches[:3]:
                    print(f"    L{line_no}: {line_text[:120]}")
                found += 1


def cmd_classes(args: list[str]):
    """显示模块核心类速查卡"""
    if not args:
        print("用法: wiki_tool.py classes MODULE_NAME"); return

    module_name = args[0]
    content = fetch_url(f"{BASE_URL}modules/{module_name}/core-classes.md")
    if content:
        print(content)
    else:
        # Try from viewer
        docs = get_viewer_docs(module_name)
        if docs and 'core-classes.md' in docs:
            print(docs['core-classes.md'])
        else:
            print(f"[ERROR] 模块 '{module_name}' 无 core-classes 文档")


def cmd_deps(args: list[str]):
    """显示模块依赖分析"""
    if not args:
        print("用法: wiki_tool.py deps MODULE_NAME"); return

    module_name = args[0]
    content = fetch_url(f"{BASE_URL}modules/{module_name}/deps-analysis.md")
    if content:
        print(content)
    else:
        docs = get_viewer_docs(module_name)
        if docs and 'deps-analysis.md' in docs:
            print(docs['deps-analysis.md'])
        else:
            print(f"[ERROR] 模块 '{module_name}' 无 deps-analysis 文档")


def cmd_arch(args: list[str]):
    """显示模块架构总览"""
    if not args:
        print("用法: wiki_tool.py arch MODULE_NAME"); return

    module_name = args[0]
    # architecture-overview.md is only in viewer
    docs = get_viewer_docs(module_name)
    if docs and 'architecture-overview.md' in docs:
        print(docs['architecture-overview.md'])
    else:
        # Fall back to overview.md
        content = fetch_url(f"{BASE_URL}modules/{module_name}/overview.md")
        if content:
            print(content)
        else:
            print(f"[ERROR] 模块 '{module_name}' 无架构总览文档")


def cmd_diagrams(args: list[str]):
    """显示模块架构图（Mermaid 格式）"""
    if not args:
        print("用法: wiki_tool.py diagrams MODULE_NAME"); return

    module_name = args[0]
    content = fetch_url(f"{BASE_URL}modules/{module_name}/diagrams.md")
    if content:
        print(content)
    else:
        docs = get_viewer_docs(module_name)
        if docs and 'diagrams.md' in docs:
            print(docs['diagrams.md'])
        else:
            print(f"[ERROR] 模块 '{module_name}' 无 diagrams 文档")


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        print("\n可用命令:")
        print("  list    列出/搜索模块")
        print("  info    模块概要 (README)")
        print("  read    读取指定文档")
        print("  search  全文搜索")
        print("  classes 核心类速查")
        print("  deps    依赖分析")
        print("  arch    架构总览")
        print("  diagrams 架构图")
        return

    cmd = sys.argv[1]
    args = sys.argv[2:]

    commands = {
        'list': cmd_list,
        'info': cmd_info,
        'read': cmd_read,
        'search': cmd_search,
        'classes': cmd_classes,
        'deps': cmd_deps,
        'arch': cmd_arch,
        'diagrams': cmd_diagrams,
    }

    if cmd in commands:
        commands[cmd](args)
    else:
        print(f"[ERROR] 未知命令: {cmd}")
        print(f"可用命令: {', '.join(commands.keys())}")


if __name__ == '__main__':
    main()
