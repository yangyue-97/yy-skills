import json
import urllib.request

API_KEY = "ak_$9sqrN0wO7zcKDozMxPh1IFX3!UV5qim"
COOKIE = (
    "wps_sid=V02SwBkKjKufTF_3CBoTmu-IswjqHAo00a1a139a00529bced6; "
    "kso_sid=TKS-f0fpeN_8Kx9aFsfQ0poTTKS7fKoAKQKSwqryDwfSR7oUTN_bi5Q6SIEFxpR70ebuYCppbfoyIeopTp2K8QqRq5jRXV1I8pO_iD7zTOo1TpIJRf0pRWSxRzupO7UIKMIpKBV3BfSg3A3WCttPKsc6Y6QR7TAii1f6Fy8vecM6OHK7QNgyV3QJ-KN-K6oTTKU.iESOlH-HFwUiInDtINIMEKyOhfk6xrXe7PMfwqc1ESwHi7wC0ekdJD8MAo_5mojh_rm_fYU9H-wYpfqIhcUNar; "
    "uid=1385942742; csrf=jkc6JZEMsKrEryTk4ji5eB2wDyYGBFr8"
)
URL = "http://delper-api.wps.cn/service/ams/mcp"
IPS = "'27.18.155.154', '27.18.155.155', '27.18.155.156', '27.18.155.157', '27.18.155.158', '34.96.206.70', '36.112.24.5', '43.129.229.115', '43.154.32.186', '43.154.190.16', '58.48.170.242', '61.183.69.254', '65.255.35.205', '94.74.125.61', '113.106.106.3', '113.106.106.226', '113.106.106.227', '113.106.106.228', '113.106.106.229', '113.106.106.230', '113.106.106.231', '117.71.59.200', '119.8.96.165', '119.28.182.221', '120.238.68.121', '124.14.224.5', '124.65.96.102', '124.156.108.193', '124.156.155.95', '124.193.142.2', '124.200.186.61', '124.200.186.62', '129.227.134.55', '172.81.120.156', '172.81.126.173', '180.87.170.72', '180.87.170.75', '182.160.5.196', '192.169.96.216', '183.63.124.162', '183.63.124.163', '183.63.124.164', '183.63.124.165', '183.63.124.166', '183.94.56.163', '183.94.56.164', '183.94.56.165', '183.94.56.166', '183.94.56.167', '183.94.56.168', '183.94.56.169', '183.94.56.170', '183.94.56.171', '183.94.56.172', '183.94.56.173', '183.94.56.174', '183.94.56.175', '183.94.56.176', '183.94.56.177', '183.94.56.178', '119.96.72.193', '119.96.72.194', '119.96.72.195', '119.96.72.196', '119.96.72.198', '119.96.72.199', '119.96.72.200', '119.96.72.201', '119.96.72.202', '119.96.72.203', '119.96.72.204', '119.96.72.205', '119.96.72.206', '119.96.72.210', '119.96.72.214'"


def post(payload, sid=None):
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream", "X-Api-Key": API_KEY, "Cookie": COOKIE}
    if sid:
        headers["mcp-session-id"] = sid
    req = urllib.request.Request(URL, data=json.dumps(payload).encode(), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=180) as resp:
        return dict(resp.headers), resp.read().decode("utf-8", errors="replace")


def parse_sse(text: str) -> dict:
    for line in text.splitlines():
        if line.startswith("data:"):
            payload = line[5:].strip()
            if payload:
                return json.loads(payload)
    return json.loads(text)


headers, _ = post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "b", "version": "1"}}})
sid = headers.get("mcp-session-id")
post({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}, sid)

sql = f"""
SELECT dt, call_kind, COUNT(*) pv, COUNT(DISTINCT _account_id) uv,
SUM(CASE WHEN has_apiex='1' THEN 1 ELSE 0 END) api_count, variant
FROM (
  SELECT dt, call_kind, _account_id, has_apiex, 'no_ip_filter' variant
  FROM hive.dw_wps_pc_wpsoffice.wps_advancedapi_coverage
  WHERE dt IN ('2026-09-13','2026-09-14') AND app_type='WPS'
  UNION ALL
  SELECT dt, call_kind, _account_id, has_apiex, 'full_ip_filter' variant
  FROM hive.dw_wps_pc_wpsoffice.wps_advancedapi_coverage
  WHERE dt IN ('2026-09-13','2026-09-14') AND app_type='WPS' AND _ip NOT IN ({IPS})
  UNION ALL
  SELECT dt, 'cpp_plugin', _account_id, '1', 'union_part2' variant
  FROM hive.dw_wps_pc_wpsoffice.wps_advancedapi_coverage
  WHERE dt IN ('2026-09-13','2026-09-14') AND call_kind='cpp_plugin'
    AND command IN ('kwpsjsrunner','knewdoc','everythingsearchcli','browsercli','wpsheadlessjscli')
    AND _ip NOT IN ({IPS})
) x
GROUP BY dt, call_kind, variant
ORDER BY dt, call_kind, variant
"""

_, body = post({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "execute_raw_sql", "arguments": {"datasource": "ks_starrocks_k8s", "sql": sql}}}, sid)
rows = json.loads(parse_sse(body)["result"]["content"][0]["text"])["tableResult"]["rows"]
for r in rows:
    print(r)
