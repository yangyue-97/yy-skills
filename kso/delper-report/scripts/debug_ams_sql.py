import json
import pathlib
import urllib.request

API_KEY = "ak_$9sqrN0wO7zcKDozMxPh1IFX3!UV5qim"
COOKIE_FILE = pathlib.Path(__file__).with_name("_delper_cookie.txt")
AMS_URL = "http://delper-api.wps.cn/service/ams/mcp"
VIBE_URL = "http://delper-api.wps.cn/service/vibe-template/mcp"
TEMPLATE_ID = "e43e8137-dfba-4b7c-a013-9047fc6d5e48"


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


def post(url: str, payload: dict, session_id: str | None = None) -> tuple[dict, str]:
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "X-Api-Key": API_KEY,
        "Cookie": build_cookie(),
    }
    if session_id:
        headers["mcp-session-id"] = session_id
    req = urllib.request.Request(
        url,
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
    text = text.strip()
    if not text:
        raise ValueError("empty response")
    return json.loads(text)


def unwrap_tool_result(res: dict) -> dict:
    content = res.get("result", {}).get("content") or []
    if content and content[0].get("type") == "text":
        return json.loads(content[0]["text"])
    return res


class McpClient:
    def __init__(self, url: str):
        self.url = url
        headers, _ = post(
            url,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "debug", "version": "1"},
                },
            },
        )
        self.session_id = headers.get("mcp-session-id") or headers.get("Mcp-Session-Id")
        if not self.session_id:
            raise RuntimeError("no mcp session id")
        post(
            url,
            {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
            self.session_id,
        )

    def call(self, name: str, arguments: dict) -> dict:
        _, body = post(
            self.url,
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            },
            self.session_id,
        )
        try:
            return parse_sse(body)
        except Exception as exc:
            print(f"RAW BODY ({len(body)} bytes): {body[:2000]!r}")
            raise exc


def main() -> None:
    ams = McpClient(AMS_URL)
    sql = """
SELECT a.dt, a.call_kind,
  GROUP_CONCAT(DISTINCT a.source) AS source_list,
  COUNT(*) AS pv,
  COUNT(DISTINCT a._account_id) AS uv,
  SUM(CASE WHEN a.has_apiex = '1' THEN 1 ELSE 0 END) AS api_count
FROM (
  SELECT dt, call_kind, _account_id, has_apiex, source
  FROM hive.dw_wps_pc_wpsoffice.wps_advancedapi_coverage
  WHERE dt >= '2026-09-13' AND dt <= '2026-09-14'
    AND app_type = 'WPS'
    AND _ip NOT IN ('27.18.155.154')
) a
GROUP BY a.dt, a.call_kind
ORDER BY a.dt, a.call_kind
"""
    print("=== AMS SQL result ===")
    res = unwrap_tool_result(ams.call("execute_raw_sql", {"datasource": "ks_starrocks_k8s", "sql": sql}))
    print(json.dumps(res, ensure_ascii=False, indent=2)[:6000])

    vibe = McpClient(VIBE_URL)
    print("\n=== template executions ===")
    execs = unwrap_tool_result(
        vibe.call("list_template_executions", {"template_id": TEMPLATE_ID, "page": 1, "page_size": 5})
    )
    print(json.dumps(execs, ensure_ascii=False, indent=2)[:4000])

    print("\n=== trigger real execution ===")
    trigger = unwrap_tool_result(
        vibe.call(
            "trigger_template",
            {
                "template_id": TEMPLATE_ID,
                "env_values_json": json.dumps(
                    {"DASHBOARD_API_KEY": API_KEY, "DASHBOARD_COOKIE": build_cookie()},
                    ensure_ascii=False,
                ),
            },
        )
    )
    print(json.dumps(trigger, ensure_ascii=False, indent=2)[:2000])


if __name__ == "__main__":
    main()
