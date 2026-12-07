#!/usr/bin/env node
/**
 * 把 kae-gf trace JSON 里的加密 tag 解成明文。
 *
 *   正常模式：node decrypt_traces.js --in <原始目录> --out <输出目录>
 *   补偿模式：node decrypt_traces.js --fix --dir <目录>      # 原地只处理残留的加密 tag
 *   并行分片：给上面的命令再加 --shard 0/5 … --shard 4/5（起 5 个进程，每个独立 wasm 实例）
 *
 * 产物结构、字段顺序、span 顺序完全不变，只是把
 *   key "xxx.z.s" / "xxx.s" → "xxx"，value 密文 → 明文
 *
 * ⚠ 三条铁律（违反会得到"看起来完整但内容全错"的数据）：
 *   1. probe → record-key → ingest → decrypt 必须严格串行，wasm 里的 ECDH 私钥是单例，
 *      并发会让它互相覆盖，报 "ecdh private key not found" / "authentication failed"。
 *   2. 解密结果必须按 (span 下标, tag 名) 存，不能只按 tag 名存 —— 一条 trace 里
 *      gen_ai.tool.input 有上百个，按名字存会互相覆盖，最后全变成同一个值。
 *   3. record-key 会偶发 429 限流，必须带退避重试；跑完一定要检查残留数是否为 0。
 */
const fs = require("fs");
const path = require("path");
const https = require("https");
const zlib = require("zlib");

const SCRIPTS = __dirname;
// 凭据放在 skill 目录之外，避免拷贝技能时连带泄露
const STATE = process.env.KSO_TRACE_STATE
  || path.join(require("os").homedir(), ".dsh", "state", "kso-trace");
const BASE = "https://kae-gf.kso.net";
const API = "/kso-unified-tracing-server/api/v1";
const ENC_SUFFIX = [".z.s", ".s"];
const isEnc = (k) => ENC_SUFFIX.some((s) => String(k).endsWith(s));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function arg(name, def) {
  const i = process.argv.indexOf("--" + name);
  return i > 0 ? process.argv[i + 1] : def;
}
function flag(name) {
  return process.argv.includes("--" + name);
}

/** 找一个可用的 python：优先 $PYTHON，其次 PATH（回填脚本用；本 skill 不假定固定安装路径） */
function findPython() {
  const { spawnSync } = require("child_process");
  const cands = [
    process.env.PYTHON,
    "python",
    "python3",
  ].filter(Boolean);
  for (const c of cands) {
    // stdio 用 ignore：沙箱下 piped stdio 会 EPERM
    const r = spawnSync(c, ["-V"], { stdio: "ignore" });
    if (r.status === 0) return c;
  }
  return null;
}

// ---------------- HTTP ----------------
let JWT = null;
/** JWT 解析顺序与 common.py 一致：环境变量 → <state>/jwt.txt → ~/.cursor/kso-tracing.env */
function jwt() {
  if (JWT === null) {
    if (process.env.KSO_JWT_TOKEN && process.env.KSO_JWT_TOKEN.trim()) {
      JWT = process.env.KSO_JWT_TOKEN.trim();
    } else {
      const p = path.join(STATE, "jwt.txt");
      if (fs.existsSync(p)) JWT = fs.readFileSync(p, "ascii").trim();
    }
    if (!JWT) {
      const legacy = path.join(require("os").homedir(), ".cursor", "kso-tracing.env");
      if (fs.existsSync(legacy)) {
        for (const line of fs.readFileSync(legacy, "utf8").split(/\r?\n/)) {
          if (line.trim().startsWith("KSO_JWT_TOKEN=")) {
            JWT = line.trim().split("=")[1].trim().replace(/^["']|["']$/g, "");
            break;
          }
        }
      }
    }
    if (!JWT) {
      throw new Error(`缺少 JWT，先运行: python scripts/trace_fetch.py auth set-cookie <jwt>` +
                      `  (预期文件 ${path.join(STATE, "jwt.txt")})`);
    }
  }
  return JWT;
}

function httpJson(method, apiPath, bodyObj, headers = {}) {
  return new Promise((resolve, reject) => {
    const data = bodyObj === undefined ? undefined : JSON.stringify(bodyObj);
    const req = https.request(BASE + apiPath, {
      method,
      // 必须设超时：没有它时偶发“连接建好但对端不回”，实测卡住过 20 分钟
      timeout: 60000,
      headers: {
        Cookie: "kso_jwt_token=" + jwt(),
        "User-Agent": "Mozilla/5.0",
        Accept: "application/json",
        ...(data ? { "Content-Type": "application/json", "Content-Length": Buffer.byteLength(data) } : {}),
        ...headers,
      },
    }, (res) => {
      const chunks = [];
      res.on("data", (c) => chunks.push(c));
      res.on("end", () => {
        let buf = Buffer.concat(chunks);
        const enc = (res.headers["content-encoding"] || "").toLowerCase();
        try {
          if (enc.includes("gzip")) buf = zlib.gunzipSync(buf);
          else if (enc.includes("deflate")) buf = zlib.inflateSync(buf);
        } catch (_) { }
        let json = null;
        try { json = JSON.parse(buf.toString("utf8")); } catch (_) { }
        resolve({ status: res.statusCode, json });
      });
    });
    req.on("error", reject);
    req.on("timeout", () => req.destroy(new Error("request timeout")));
    if (data) req.write(data);
    req.end();
  });
}

// ---------------- 解密核心 ----------------
class Stats {
  constructor() {
    this.ok = 0; this.fail = 0; this.files = 0; this.residual = 0;
    this.ingested = 0; this.netErr = 0; this.httpErr = 0; this.rateLimited = 0;
    this.mfaErr = 0; this.ingestErr = 0;
    this.httpSamples = []; this.ingestSamples = [];
  }
}

/**
 * 取密钥并灌进 wasm。失败自动退避重试 4 次。
 * 返回 true 表示密钥已就绪，可以 decrypt。
 */
async function fetchAndIngest(engine, decToken, desc, st) {
  const body = JSON.parse(desc);
  for (let attempt = 1; attempt <= 4; attempt++) {
    let r;
    try {
      r = await httpJson("POST", API + "/keys/record-key", body, { "X-Uto-Decrypt-Token": decToken });
    } catch (e) {
      st.netErr++; await sleep(300 * attempt); continue;
    }
    if (r.status === 200 && r.json && r.json.status !== "error") {
      const resp = r.json;
      const inner = (resp.data && typeof resp.data.encrypted_record_key === "string"
        && typeof resp.data.salt === "string") ? resp.data : resp;
      try {
        engine.ingestKey(JSON.stringify(inner));
        st.ingested++;
        return true;
      } catch (e) {
        st.ingestErr++;
        if (st.ingestSamples.length < 3) st.ingestSamples.push(e.message.slice(0, 120));
        await sleep(200 * attempt);
        continue;
      }
    }
    const err = JSON.stringify(r.json || {});
    if (/mfa_required/.test(err)) { st.mfaErr++; return false; }
    if (r.status === 429 || /rate|limit|too many/i.test(err)) {
      st.rateLimited++; await sleep(800 * attempt); continue;
    }
    st.httpErr++;
    if (st.httpSamples.length < 5) st.httpSamples.push(`${r.status} ${err.slice(0, 160)}`);
    await sleep(300 * attempt);
  }
  return false;
}

/** 处理一条 trace：顺序遍历加密 tag，返回 {spans, residual} */
async function decryptSpans(engine, decToken, spans, st) {
  const jobs = [];
  spans.forEach((s, si) => (s.tags || []).forEach((t) => {
    if (isEnc(t.key)) jobs.push({ si, key: String(t.key), value: t.value });
  }));

  // 铁律 2：按 span 下标分组，避免同名 tag 覆盖
  const results = new Map();

  for (const j of jobs) {
    let done = false;
    for (let attempt = 1; attempt <= 2 && !done; attempt++) {
      try {
        // 铁律 1：probe 与 ingest 之间不能插入别的 probe
        const desc = engine.probe(j.key, j.value);
        if (desc !== "hit") {
          if (!(await fetchAndIngest(engine, decToken, desc, st))) continue;
        }
        const [baseKey, plaintext] = JSON.parse(engine.decrypt(j.key, j.value));
        if (!results.has(j.si)) results.set(j.si, new Map());
        results.get(j.si).set(j.key, { baseKey, plaintext });
        st.ok++;
        done = true;
      } catch (e) {
        if (attempt === 2) st.fail++;
        else await sleep(150);
      }
    }
  }

  let residual = 0;
  const out = spans.map((s, si) => {
    const m = results.get(si);
    const tags = (s.tags || []).map((t) => {
      const d = m && m.get(String(t.key));
      // 展开原 tag 对象（保留 type 等原有附属字段），只改 key 和 value
      if (d) return { ...t, key: d.baseKey, value: d.plaintext };
      return t;
    });
    residual += tags.filter((t) => isEnc(t.key)).length;
    return { ...s, tags };
  });
  return { spans: out, residual };
}

// ---------------- main ----------------
async function main() {
  const fix = flag("fix");
  const inDir = arg("in", arg("dir", null));
  const outDir = arg("out", fix ? inDir : null);
  if (!inDir) {
    console.error("用法: node decrypt_traces.js --in <原始目录> --out <输出目录> [--shard k/n] [--hydrate]\n" +
                  "      node decrypt_traces.js --fix --dir <目录>\n" +
                  "  --hydrate  解完后把 seq_v1 的引用展开成完整 input.messages（另存 <out>_hydrated）");
    process.exit(2);
  }
  if (!outDir) {
    console.error("缺少 --out");
    process.exit(2);
  }

  const sessPath = path.join(STATE, "decrypt_session.json");
  if (!fs.existsSync(sessPath)) {
    console.error(`缺少 decrypt session（${sessPath}）。先跑:\n  python scripts/trace_fetch.py auth mfa-send\n  python scripts/trace_fetch.py auth mfa-verify <验证码>`);
    process.exit(2);
  }
  const sess = JSON.parse(fs.readFileSync(sessPath, "utf8"));
  if (sess.expiresAt * 1000 < Date.now()) {
    console.error("decrypt session 已过期，重新 mfa-send / mfa-verify");
    process.exit(2);
  }
  const decToken = sess.token;

  const { createEngine } = require(path.join(SCRIPTS, "utosec.js"));
  const engine = createEngine();
  const lic = await httpJson("GET", API + "/license");
  if (!lic.json || !lic.json.token) {
    console.error("获取 license 失败:", JSON.stringify(lic.json).slice(0, 200));
    process.exit(2);
  }
  engine.initLicenseBlinded(lic.json.token);
  if (!engine.isInitialized()) {
    console.error("wasm 初始化失败（license 无效？）");
    process.exit(2);
  }

  const shardArg = arg("shard", null);
  const N = shardArg ? Number(shardArg.split("/")[1]) : 1;
  const K = shardArg ? Number(shardArg.split("/")[0]) : 0;

  if (!fix) fs.mkdirSync(outDir, { recursive: true });
  const includeArg = arg("include", null);
  const includeFile = arg("include-file", null);
  let includeSet = null;
  if (includeFile) {
    // 大批量（几千条）时用文件传清单，避免 Windows 命令行 32K 限制
    const names = fs.readFileSync(includeFile, "utf8").split(/\r?\n/)
      .map((s) => s.trim()).filter(Boolean);
    includeSet = new Set(names);
  } else if (includeArg) {
    includeSet = new Set(includeArg.split(",").map((s) => s.trim()).filter(Boolean));
  }
  const files = fs.readdirSync(inDir)
    .filter((f) => f.endsWith(".json"))
    .filter((f) => !includeSet || includeSet.has(f))
    .sort((a, b) => (parseInt(a, 10) || 0) - (parseInt(b, 10) || 0))
    .filter((_, i) => i % N === K);

  const st = new Stats();
  const t0 = Date.now();
  let touched = 0;

  for (let i = 0; i < files.length; i++) {
    const f = files[i];
    const src = path.join(inDir, f);
    const dst = path.join(outDir, f);
    let spans;
    try {
      spans = JSON.parse(fs.readFileSync(src, "utf8"));
    } catch (e) {
      console.error(`  [跳过] ${f} 解析失败: ${e.message}`);
      continue;
    }

    // 补偿模式：没有残留就直接跳过
    if (fix) {
      const n = spans.reduce((a, s) => a + (s.tags || []).filter((t) => isEnc(t.key)).length, 0);
      if (!n) continue;
    }

    const before = spans.reduce((a, s) => a + (s.tags || []).filter((t) => isEnc(t.key)).length, 0);
    const r = await decryptSpans(engine, decToken, spans, st);
    fs.writeFileSync(dst, JSON.stringify(r.spans, null, 2), "utf8");

    st.files++;
    st.residual += r.residual;
    touched++;
    const tail = r.residual ? `  ⚠ 残留 ${r.residual}` : "";
    console.log(`[${i + 1}/${files.length}] ${f}  解密 ${before - r.residual}/${before}${tail}` +
                `  (${((Date.now() - t0) / 1000).toFixed(1)}s)`);
  }

  const el = ((Date.now() - t0) / 1000).toFixed(1);
  console.log(`\n── 汇总 ──`);
  console.log(`文件 ${st.files} | tag 解密 ${st.ok} 失败 ${st.fail} | 残留 ${st.residual} | 耗时 ${el}s`);
  console.log(`record-key 调用 ${st.ingested} | 网络错误 ${st.netErr} | HTTP 错误 ${st.httpErr} ` +
              `| 限流 ${st.rateLimited} | ingest 错误 ${st.ingestErr} | MFA 错误 ${st.mfaErr}`);
  if (st.httpSamples.length) console.log("HTTP 样例:", st.httpSamples);
  if (st.ingestSamples.length) console.log("ingest 样例:", st.ingestSamples);

  if (st.residual > 0) {
    console.log(`\n⚠ 还有 ${st.residual} 个加密 tag 没解开，跑补偿模式：`);
    console.log(`   node ${path.basename(__filename)} --fix --dir "${outDir}"`);
    process.exit(1);
  }
  if (st.mfaErr > 0) {
    console.log("\n⚠ 出现 mfa_required，decrypt session 已失效，重新 mfa-verify");
    process.exit(3);
  }
  console.log(fix ? "\n✅ 残留已清零" : "\n✅ 全部解密完成，零残留");

  // ---- --hydrate：把 seq_v1 的引用展开成完整 input.messages ----
  if (flag("hydrate")) {
    const hydOut = outDir.replace(/[\\/]+$/, "") + "_hydrated";
    if (!fix && !arg("shard", null)) {
      const { spawnSync } = require("child_process");
      const py = findPython();
      if (!py) {
        console.log(`\n⚠ 没找到 python，跳过回填。请手动执行：\n   python hydrate.py --in "${outDir}" --out "${hydOut}"`);
        return;
      }
      console.log(`\n── 回填 input.messages ──`);
      const r = spawnSync(py, [path.join(SCRIPTS, "hydrate.py"), "--in", outDir, "--out", hydOut],
        { stdio: "inherit" });
      if (r.status !== 0) {
        console.log(`⚠ 回填失败（exit ${r.status}），可单独重跑：\n   python hydrate.py --in "${outDir}" --out "${hydOut}"`);
        process.exit(r.status || 1);
      }
    } else {
      console.log(`\n⚠ 分片/补偿模式下不回填。全部跑完后单独执行：\n   python hydrate.py --in "${outDir}" --out "${hydOut}"`);
    }
  }
}

main().catch((e) => { console.error("FATAL:", e); process.exit(1); });
