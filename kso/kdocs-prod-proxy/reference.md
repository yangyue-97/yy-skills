# kdocs-prod-proxy — Reference

## PAC（浏览器）vs CLI 代理

| 通道 | 机制 | 是否自动带 SwitchyOmega |
|------|------|-------------------------|
| 浏览器 | PAC：命中 `kdocs.cn`/`wps.cn` 等走 `PROXY host:port` | 是（插件启用时） |
| `kdocs-cli` / Agent shell | `HTTP_PROXY` / `HTTPS_PROXY` | **否** |

因此测试网上导出云文档必须给 CLI 会话设代理，不能只开浏览器插件。

## 默认代理

- URL：`http://54.222.136.100:37070`
- 公开归属：AWS 中国（北京）EC2 网段；是否公司官方维护由用户自行确认
- 更换地址：编辑 `~/.cursor/kdocs-prod-proxy.env`，勿改业务项目仓库

## env 文件示例

路径：`%USERPROFILE%\.cursor\kdocs-prod-proxy.env`

```env
HTTP_PROXY=http://54.222.136.100:37070
HTTPS_PROXY=http://54.222.136.100:37070
```

## 故障排查

| 现象 | 处理 |
|------|------|
| `400006` 且未设代理 | 设代理后重试（优先于立即判定 Token 永久失效） |
| `400006` 且已设代理 | `kdocs-cli auth login`（浏览器走正式环境） |
| 代理连接超时/拒绝 | 检查 host:port 与网络；更新 env |
| 直连已成功 | 不要强制设代理 |
| `429001`/`429002` | 按 kdocs skill 限频/熔断处理，不因代理绕过 |

## 快速探测命令

```powershell
$env:HTTP_PROXY  = "http://54.222.136.100:37070"
$env:HTTPS_PROXY = "http://54.222.136.100:37070"
kdocs-cli auth status
kdocs-cli drive read-file '{"url":"https://365.kdocs.cn/l/<link_id>","format":"markdown"}' --timeout 120000
```

成功时 `code` 为 `0`；勿在日志中输出 token 全文。
