# 兜底：用 Chrome CDP 导出明文

**正常不需要这个**。正式环境（prod）和 gray 的密文，脚本会用内置 utosec wasm 本地解开
（见 [prod-decrypt.md](prod-decrypt.md)）。只有下面几种情况才走浏览器：

- 插件升级导致 wasm 解密行为变了，`extract_wasm.py` 还没来得及重抽；
- 本机没有 Node.js，跑不了解密引擎；
- 想把结果和浏览器「Copy trace JSON (Plaintext)」逐字对照。

## 1. 启动带调试端口的 Chrome

先关掉所有 Chrome 窗口，再执行：

```powershell
& "C:\Program Files\Google\Chrome\Application\chrome.exe" --remote-debugging-port=9222
```

用平时账号登录 https://kae-gf.kso.net/a/kso-unified-tracing 即可（不必先打开目标 trace）。

## 2. 拉 trace（只在 wasm 解不开时才真正走浏览器）

```powershell
$TOOL = "$env:USERPROFILE\.cursor\skills\fetch-trace-cli\scripts\trace_fetch.py"
python -X utf8 $TOOL fetch <trace_id> --env prod --cdp-url http://127.0.0.1:9222 --out trace_logs
```

`--cdp-url` 是**兜底**：脚本先尝试本地 wasm，失败或没产出时才连浏览器点「Copy Plaintext」。
若浏览器弹 MFA，加 `--mfa-code 123456`。

## 3. 依赖

```powershell
pip install playwright
playwright install chromium
```

`playwright` 只用于**连接已有 Chrome**（`connect_over_cdp`），不会另起空白 profile。

## 常见问题

| 现象 | 处理 |
|---|---|
| 无法连接 CDP | Chrome 是否用 `--remote-debugging-port=9222` 启动 |
| 剪贴板读不到 | 在浏览器里手动点一次 Copy Plaintext 后重试 |
| MFA 超时 | 加 `--mfa-code`，或在浏览器里先完成一次验证 |
