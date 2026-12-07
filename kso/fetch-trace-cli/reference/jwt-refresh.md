# JWT 与 MFA 会话

两个凭据，两件事：

| 凭据 | 用来干什么 | 有效期 | 丢了会怎样 |
|---|---|---|---|
| Cookie `kso_jwt_token`（Grafana 登录态） | 身份、ES `_msearch`、`/license` | 几天 | exit `3` + `needs_jwt` |
| `decrypt_session_token`（MFA 换来） | `POST /keys/record-key` 换解密密钥 | 约 4 天 | exit `3` + `needs_mfa` |

两者都存在 `%USERPROFILE%\.dsh\state\kso-trace\`（`jwt.txt`、`decrypt_session.json`），
可用 `KSO_TRACE_STATE` 改位置；**不在技能目录里**，技能目录可以安全拷贝。

## JWT 怎么拿

1. 浏览器打开 [Unified Tracing](https://kae-gf.kso.net/a/kso-unified-tracing) 并完成 SSO 登录。
2. DevTools → Application → Cookies → `kae-gf.kso.net` → 复制 `kso_jwt_token` 的值
   （或 Network 里任意 `_msearch` 请求的 Cookie 头）。
3. 存起来并自检：

```powershell
$TOOL = "$env:USERPROFILE\.cursor\skills\fetch-trace-cli\scripts\trace_fetch.py"
python -X utf8 $TOOL auth set-cookie "<粘贴的 JWT>"
python -X utf8 $TOOL auth status
```

`auth set-cookie` 会同时写状态目录和老的 `~/.cursor/kso-tracing.env`，
原来的 `--jwt` / `KSO_JWT_TOKEN` / `KSO_TRACE_STATE` 用法都还能用。

## MFA 怎么过（只有解密要）

解密密钥由前端 wasm 用 MFA 会话换来，**验证码发到用户手机，Agent 拿不到**：

```powershell
python -X utf8 $TOOL auth mfa-send          # 发码，一次会话只发一次，别反复点
# ← 停下来问用户要 6 位验证码
python -X utf8 $TOOL auth mfa-verify 123456
```

或者在拉取时一并带上：

```powershell
python -X utf8 $TOOL fetch <trace_id> --env prod --mfa-code 123456
```

过完 MFA 后 `auth status` 的 `decrypt_session` 是 `ok`，并显示剩余小时数。

## 过期表现

| 现象 | 含义 | 处理 |
|---|---|---|
| exit `3` + `needs_jwt: true` | JWT 没了/被换成登录跳转 | `auth set-cookie` |
| `{"code":40309,"redirect_url":"https://portal.kwps.cn/..."}` | 同上（Grafana 未登录） | 同上 |
| exit `3` + `needs_mfa: true` | decrypt session 缺失或过期 | `auth mfa-send` → `auth mfa-verify` |
| 解密日志里有 `MFA 错误 N` / `mfa_required` | 同上 | 同上 |

密文骨架已经落在 `<out>/_raw` 时，过完 MFA **重跑同一条命令**即可，不会重新拉 ES。
