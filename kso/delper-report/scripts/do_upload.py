import json
import pathlib
import urllib.request

API_KEY = "ak_$9sqrN0wO7zcKDozMxPh1IFX3!UV5qim"
COOKIE_FILE = pathlib.Path(__file__).with_name("_delper_cookie.txt")
TEMPLATE = (
    pathlib.Path(__file__).resolve().parents[1]
    / "templates"
    / "wps_advancedapi_coverage_report.html"
)
MCP_URL = "http://delper-api.wps.cn/service/vibe-template/mcp"


def build_cookie() -> str:
    if COOKIE_FILE.exists():
        parts = {}
        for item in COOKIE_FILE.read_text(encoding="utf-8").strip().split("; "):
            if "=" in item:
                k, v = item.split("=", 1)
                parts[k] = v
        return (
            f"wps_sid={parts['wps_sid']}; "
            f"kso_sid={parts['kso_sid']}; "
            f"uid=1385942742; "
            f"csrf={parts['csrf']}"
        )
    return (
        "wps_sid=V02SwBkKjKufTF_3CBoTmu-IswjqHAo00a1a139a00529bced6; "
        "kso_sid=TKS-f0fpeN_8Kx9aFsfQ0poTTKS7fKoAKQKSwqryDwfSR7oUTN_bi5Q6SIEFxpR70ebuYCppbfoyIeopTp2K8QqRq5jRXV1I8pO_iD7zTOo1TpIJRf0pRWSxRzupO7UIKMIpKBV3BfSg3A3WCttPKsc6Y6QR7TAii1f6Fy8vecM6OHK7QNgyV3QJ-KN-K6oTTKU.iESOlH-HFwUiInDtINIMEKyOhfk6xrXe7PMfwqc1ESwHi7wC0ekdJD8MAo_5mojh_rm_fYU9H-wYpfqIhcUNar; "
        "uid=1385942742; csrf=jkc6JZEMsKrEryTk4ji5eB2wDyYGBFr8"
    )


def post(payload: dict, session_id: str | None = None) -> tuple[dict, str]:
    cookie = build_cookie()
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "X-Api-Key": API_KEY,
        "Cookie": cookie,
    }
    if session_id:
        headers["mcp-session-id"] = session_id
    req = urllib.request.Request(
        MCP_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=180) as resp:
        return dict(resp.headers), resp.read().decode("utf-8", errors="replace")


def parse_sse(text: str) -> dict:
    for line in text.splitlines():
        if line.startswith("data:"):
            payload = line[5:].strip()
            if payload:
                return json.loads(payload)
    return json.loads(text)


def call_tool(session_id: str, name: str, arguments: dict) -> dict:
    _, body = post(
        {
            "jsonrpc": "2.0",
            "id": 10,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        },
        session_id,
    )
    return parse_sse(body)


def main() -> None:
    headers, body = post(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "upload-script", "version": "1.0"},
            },
        }
    )
    session_id = headers.get("mcp-session-id") or headers.get("Mcp-Session-Id")
    if not session_id:
        raise SystemExit(f"No session id. init body={body[:500]}")

    post(
        {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
        session_id,
    )

    content = TEMPLATE.read_text(encoding="utf-8-sig")
    cookie = build_cookie()
    env_values_json = json.dumps(
        {"DASHBOARD_API_KEY": API_KEY, "DASHBOARD_COOKIE": cookie},
        ensure_ascii=False,
    )

    result = call_tool(
        session_id,
        "update_template",
        {
            "template_id": "e43e8137-dfba-4b7c-a013-9047fc6d5e48",
            "content": content,
            "env_values_json": env_values_json,
        },
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
