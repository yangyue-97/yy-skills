# -*- coding: utf-8 -*-
"""通过 CDP 附着已登录 Chrome，点击 Copy Plaintext 导出解密后的 span list。"""

from __future__ import annotations

import json
import time
from typing import Any

TRACE_HINT = "kso-unified-tracing/trace/detail"
DEFAULT_CDP_URL = "http://127.0.0.1:9222"

CLICK_DECRYPT_SCRIPT = """
() => {
  const norm = (t) => (t || "").replace(/\\s+/g, " ").trim();
  const buttons = Array.from(document.querySelectorAll("button"));
  const decryptBtn = buttons.find((b) => /^(decrypt|retry decrypt|解密|重试解密)$/i.test(norm(b.innerText)));
  if (!decryptBtn) return { ok: false, reason: "decrypt button not found" };
  decryptBtn.click();
  return { ok: true, text: norm(decryptBtn.innerText) };
}
"""

CLICK_COPY_PLAINTEXT_SCRIPT = """
() => {
  const norm = (t) => (t || "").replace(/\\s+/g, " ").trim();
  const buttons = Array.from(document.querySelectorAll("button"));
  const copyBtn = buttons.find((b) => /copy trace json.*plaintext/i.test(norm(b.innerText)));
  if (!copyBtn) return { ok: false, reason: "copy plaintext button not found" };
  copyBtn.click();
  return { ok: true, text: norm(copyBtn.innerText) };
}
"""

READ_CLIPBOARD_SCRIPT = """
async () => {
  const viaApi = async () => {
    if (!navigator.clipboard?.readText) return "";
    try { return await navigator.clipboard.readText(); } catch { return ""; }
  };
  const viaExec = () => {
    const ta = document.createElement("textarea");
    ta.style.position = "fixed";
    ta.style.left = "-9999px";
    document.body.appendChild(ta);
    ta.focus();
    let ok = false;
    try { ok = document.execCommand("paste"); } catch {}
    const text = ta.value || "";
    document.body.removeChild(ta);
    return ok ? text : "";
  };
  for (let i = 0; i < 24; i++) {
    const text = (await viaApi()) || viaExec();
    if (text && text.length > 100) return text;
    await new Promise((r) => setTimeout(r, 250));
  }
  return "";
}
"""

DECRYPT_STATUS_SCRIPT = """
() => {
  const text = document.body ? document.body.innerText || "" : "";
  const decrypting = /decrypting|解密中/i.test(text);
  const err = /decryption failed|decrypt forbidden|mfa verification required|无权限/i.test(text);
  const raw = localStorage.getItem("unified-tracing.decryptSession");
  let tokenValid = false;
  try {
    const parsed = JSON.parse(raw || "null");
    tokenValid = Boolean(parsed?.token && parsed?.expiresAt > Date.now() / 1000);
  } catch {}
  const authVisible = /身份验证|安全码|验证码|发送安全码/i.test(text);
  return { decrypting, err, tokenValid, authVisible };
}
"""


class BrowserDecryptError(RuntimeError):
    pass


def _require_playwright():
    try:
        from playwright.sync_api import Error as PlaywrightError
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise BrowserDecryptError(
            "需要安装 playwright：pip install playwright && playwright install chromium"
        ) from exc
    return PlaywrightError, sync_playwright


def _maybe_submit_mfa(page, code: str | None) -> None:
    if not code:
        return
    page.evaluate(
        """
        (code) => {
          const input = document.querySelector('input[placeholder*="6"], input[placeholder*="安全码"]');
          const btn = Array.from(document.querySelectorAll('button')).find((b) => /验证|verify/i.test(b.innerText || ''));
          if (input) {
            input.value = code;
            input.dispatchEvent(new Event('input', { bubbles: true }));
          }
          if (btn) btn.click();
        }
        """,
        code,
    )


def _pick_page(browser, trace_id: str):
    candidates = []
    for ctx in browser.contexts:
        for page in ctx.pages:
            url = page.url or ""
            if TRACE_HINT in url:
                candidates.append(page)
    for page in candidates:
        if trace_id in (page.url or ""):
            return page
    return candidates[0] if candidates else None


def fetch_plaintext_spans_via_browser(
    trace_id: str,
    detail_url: str,
    *,
    cdp_url: str = DEFAULT_CDP_URL,
    mfa_code: str | None = None,
    timeout_s: int = 120,
) -> list[dict[str, Any]]:
    """连接 CDP Chrome，打开 trace 详情，复制 Plaintext JSON，返回 span list。"""
    PlaywrightError, sync_playwright = _require_playwright()

    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.connect_over_cdp(cdp_url)
        except PlaywrightError as exc:
            raise BrowserDecryptError(
                f"无法连接 CDP {cdp_url}。请先启动 Chrome："
                f'chrome.exe --remote-debugging-port=9222'
            ) from exc

        page = _pick_page(browser, trace_id)
        if page is None:
            if not browser.contexts:
                raise BrowserDecryptError("CDP 浏览器没有可用 context。")
            page = browser.contexts[0].new_page()

        if trace_id not in (page.url or ""):
            print(f"[{trace_id}] 打开 trace 详情页…", flush=True)
            try:
                page.goto(detail_url, wait_until="domcontentloaded", timeout=120_000)
            except PlaywrightError as exc:
                raise BrowserDecryptError(f"打开详情页失败: {exc}") from exc

        page.evaluate(CLICK_DECRYPT_SCRIPT)
        _maybe_submit_mfa(page, mfa_code)

        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            try:
                status = page.evaluate(DECRYPT_STATUS_SCRIPT)
            except PlaywrightError:
                status = {}
            if status.get("err"):
                hint = "可加 --mfa-code 123456" if status.get("authVisible") and not mfa_code else ""
                raise BrowserDecryptError(f"浏览器解密失败。{hint}".strip())
            if status.get("tokenValid") and not status.get("decrypting"):
                break
            page.wait_for_timeout(500)
        else:
            raise BrowserDecryptError(f"等待解密超时（{timeout_s}s）。")

        copy = page.evaluate(CLICK_COPY_PLAINTEXT_SCRIPT)
        if not copy.get("ok"):
            raise BrowserDecryptError(
                f"未找到 Copy Plaintext 按钮: {copy.get('reason', 'unknown')}"
            )

        text = page.evaluate(READ_CLIPBOARD_SCRIPT)
        if not text or trace_id not in text:
            raise BrowserDecryptError(
                "剪贴板里没有 Plaintext trace JSON。请在浏览器里手动点一次 Copy Plaintext 后重试。"
            )

        try:
            spans = json.loads(text)
        except json.JSONDecodeError as exc:
            raise BrowserDecryptError("剪贴板内容不是合法 JSON。") from exc

        if not isinstance(spans, list):
            raise BrowserDecryptError("Plaintext 内容不是 span 数组。")

        return spans
