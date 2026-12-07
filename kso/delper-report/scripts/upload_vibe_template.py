#!/usr/bin/env python3
"""Upload a delper vibe-template via MCP HTTP (tools/call upload_template)."""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_MCP_URL = "http://delper-api.wps.cn/service/vibe-template/api/v1/mcp"


def mcp_call(
    url: str,
    tool_name: str,
    arguments: dict,
    api_key: str,
    cookie: str,
) -> dict:
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": tool_name, "arguments": arguments},
    }
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "X-Api-Key": api_key,
        "Cookie": cookie,
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            body = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        raise SystemExit(f"MCP HTTP {e.code}: {body}") from e

    try:
        return json.loads(body)
    except json.JSONDecodeError:
        raise SystemExit(f"Non-JSON MCP response: {body[:500]}") from None


def main() -> int:
    parser = argparse.ArgumentParser(description="Upload delper vibe template")
    parser.add_argument(
        "--template",
        default=str(
            Path(__file__).resolve().parents[1]
            / "templates"
            / "wps_advancedapi_coverage_report.html"
        ),
        help="Path to template .html file",
    )
    parser.add_argument("--mcp-url", default=os.getenv("DELPER_VIBE_MCP_URL", DEFAULT_MCP_URL))
    parser.add_argument("--api-key", default=os.getenv("DELPER_API_KEY", ""))
    parser.add_argument("--cookie", default=os.getenv("DELPER_COOKIE", ""))
    parser.add_argument(
        "--env-values-json",
        default=os.getenv(
            "DELPER_ENV_VALUES_JSON",
            "",
        ),
        help='JSON string for template env, e.g. {"DASHBOARD_API_KEY":"...","DASHBOARD_COOKIE":"uid=..."}',
    )
    args = parser.parse_args()

    if not args.api_key:
        print("Missing --api-key or DELPER_API_KEY", file=sys.stderr)
        return 2
    if not args.cookie:
        print(
            "Missing --cookie or DELPER_COOKIE (full browser Cookie from https://delper.wps.cn)",
            file=sys.stderr,
        )
        return 2

    template_path = Path(args.template)
    if not template_path.is_file():
        print(f"Template not found: {template_path}", file=sys.stderr)
        return 2

    content = template_path.read_text(encoding="utf-8-sig")
    if not args.env_values_json:
        args.env_values_json = json.dumps(
            {
                "DASHBOARD_API_KEY": args.api_key,
                "DASHBOARD_COOKIE": args.cookie if "uid=" in args.cookie else f"uid={args.cookie}",
            },
            ensure_ascii=False,
        )

    print(f"Uploading {template_path} ...")
    result = mcp_call(
        args.mcp_url,
        "upload_template",
        {
            "content": content,
            "env_values_json": args.env_values_json,
        },
        args.api_key,
        args.cookie,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
