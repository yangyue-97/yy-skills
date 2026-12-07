#!/usr/bin/env node
// 上传 skills.zip 到 skill overlay 接口。
// 只把一行 JSON 打到 stdout 给 publish.ps1 解析，其余信息走 stderr。
// 退出码：0 成功；1 HTTP 非 2xx；2 参数/网络/环境错误

import { readFileSync, existsSync } from 'node:fs';
import { basename } from 'node:path';

function parseArgs(argv) {
  const out = { file: '', endpoint: '', cookie: '', cookieFile: '', timeout: 120000 };
  for (let i = 0; i < argv.length; i++) {
    const key = argv[i];
    const next = () => argv[++i];
    if (key === '--file') out.file = next();
    else if (key === '--endpoint') out.endpoint = next();
    else if (key === '--cookie') out.cookie = next();
    else if (key === '--cookie-file') out.cookieFile = next();
    else if (key === '--timeout') out.timeout = Number(next()) || 120000;
    else if (key === '--help' || key === '-h') out.help = true;
    else throw new Error(`未知参数: ${key}`);
  }
  return out;
}

function emit(payload, code) {
  process.stdout.write(JSON.stringify(payload));
  process.exit(code);
}

function fail(message, extra) {
  process.stderr.write(`[upload] ${message}\n`);
  if (extra) process.stderr.write(`${extra}\n`);
  emit({ ok: false, status: 0, body: '', error: message }, 2);
}

let args;
try {
  args = parseArgs(process.argv.slice(2));
} catch (err) {
  fail(err.message);
}

if (args.help) {
  process.stderr.write(
    'usage: upload.mjs --file <skills.zip> --endpoint <url> [--cookie <header>] [--cookie-file <path>]\n',
  );
  emit({ ok: true, status: 0, body: '', help: true }, 0);
}

if (!args.file || !existsSync(args.file)) {
  fail(`找不到待上传文件: ${args.file || '(未指定 --file)'}`);
}
if (!args.endpoint) {
  fail('缺少 --endpoint');
}

let cookie = (args.cookie || process.env.LINGXI_COOKIE || '').trim();
if (!cookie && args.cookieFile && existsSync(args.cookieFile)) {
  cookie = readFileSync(args.cookieFile, 'utf8').trim();
}
if (!cookie) {
  fail('缺少登录 Cookie（--cookie / --cookie-file / LINGXI_COOKIE）');
}

let buffer;
try {
  buffer = readFileSync(args.file);
} catch (err) {
  fail(`读取文件失败: ${err.message}`);
}

const form = new FormData();
form.append('file', new Blob([buffer], { type: 'application/zip' }), basename(args.file));

const headers = {
  // 生成服务脚本统一不带 X-Client-Product
  'Accept': 'application/json, text/plain, */*',
  'Cookie': cookie,
  'User-Agent': 'skill-zip-publish/1.0',
};

let response;
try {
  response = await fetch(args.endpoint, {
    method: 'POST',
    body: form,
    headers,
    signal: AbortSignal.timeout(args.timeout),
  });
} catch (err) {
  fail(`请求失败: ${err.message}`, err.cause ? String(err.cause.message || err.cause) : '');
}

let text = '';
try {
  text = await response.text();
} catch (err) {
  text = `<读取响应失败: ${err.message}>`;
}

// 只回传一段有界文本，完整内容留在服务端日志/页面
const body = text.length > 4000 ? `${text.slice(0, 4000)}…(truncated)` : text;

if (response.ok) {
  process.stderr.write(`[upload] HTTP ${response.status} 上传成功\n`);
  emit({ ok: true, status: response.status, body }, 0);
}

process.stderr.write(`[upload] HTTP ${response.status} 上传失败\n`);
emit({ ok: false, status: response.status, body }, 1);
