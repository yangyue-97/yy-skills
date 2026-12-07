// utosec 解密引擎：复用 kae-gf unified-tracing 插件 bundle 里的 wasm-bindgen 胶水 + 原始 import 表
//
// 目录约定（与本文件同级）：
//   utosec.wasm       —— 从插件 module.js 的 data:application/wasm;base64 解出
//   wasm_imports.js   —— 从插件 module.js 里原样抠出的 import 对象字面量
//
// 若插件升级导致 wasm 变更，运行 scripts/extract_wasm.py 重新抽取即可。
const fs = require("fs");
const path = require("path");

const WASM = path.join(__dirname, "utosec.wasm");
const IMPORTS = path.join(__dirname, "wasm_imports.js");

function createEngine() {
  const mod = new WebAssembly.Module(fs.readFileSync(WASM));

  // ---------------- wasm-bindgen 胶水（与 bundle 内实现逐行等价）----------------
  let Ac = Array(1024).fill(undefined);
  Ac.push(undefined, null, true, false);
  let Ad = Ac.length;          // 堆栈顶
  let Aw = 0;                  // passString 返回的长度
  let Ap = 0;                  // 已解码字节累计（TextDecoder 重建阈值）
  let As = null;               // Uint8Array 视图
  let Ao = null;               // DataView
  let AD = new TextDecoder("utf-8", { ignoreBOM: true, fatal: true });
  const Ay = new TextEncoder();
  let W = null;                // wasm exports

  function AE() {
    if (As === null || As.byteLength === 0) As = new Uint8Array(W.memory.buffer);
    return As;
  }
  function An() {
    if (Ao === null || Ao.buffer.detached === true ||
        (Ao.buffer.detached === undefined && Ao.buffer !== W.memory.buffer)) {
      Ao = new DataView(W.memory.buffer);
    }
    return Ao;
  }
  function AQ(obj) {
    if (Ad === Ac.length) Ac.push(Ac.length + 1);
    const e = Ad;
    Ad = Ac[e];
    Ac[e] = obj;
    return e;
  }
  function Au(idx) {
    const o = Ac[idx];
    if (idx < 1028) { /* 保留 */ } else { Ac[idx] = Ad; Ad = idx; }
    return o;
  }
  function Ar(ptr, len) {
    const g = ptr >>> 0;
    Ap += len;
    if (Ap >= 0x7ff00000) {
      AD = new TextDecoder("utf-8", { ignoreBOM: true, fatal: true });
      AD.decode();
      Ap = len;
    }
    return AD.decode(AE().subarray(g, g + len));
  }
  function Aa(ptr, len) {
    ptr >>>= 0;
    return AE().subarray(ptr, ptr + len);
  }
  function Ah(str, malloc, realloc) {
    if (realloc === undefined) {
      const b = Ay.encode(str);
      const p = malloc(b.length, 1) >>> 0;
      AE().subarray(p, p + b.length).set(b);
      Aw = b.length;
      return p;
    }
    let len = str.length;
    let ptr = malloc(len, 1) >>> 0;
    const mem = AE();
    let written = 0;
    for (; written < len; written++) {
      const code = str.charCodeAt(written);
      if (code > 0x7f) break;
      mem[ptr + written] = code;
    }
    if (written !== len) {
      if (written !== 0) str = str.slice(written);
      len = written + 3 * str.length;
      ptr = realloc(ptr, str.length + written, len, 1) >>> 0;
      const view = AE().subarray(ptr + written, ptr + len);
      written += Ay.encodeInto(str, view).written;
      ptr = realloc(ptr, len, written, 1) >>> 0;
    }
    Aw = written;
    return ptr;
  }
  function Al(fn, args) {
    try { return fn.apply(this, args); }
    catch (e) { W.__wbindgen_export(AQ(e)); }
  }

  // 直接 eval 以共享上面的胶水作用域；必须用括号包裹，否则 `{...}` 会被当成语句块
  const src = fs.readFileSync(IMPORTS, "utf8")
    .replace(/^\s*module\.exports\s*=\s*/, "")
    .replace(/;\s*$/, "");
  const importObject = eval("(" + src + ")");
  W = new WebAssembly.Instance(mod, importObject).exports;

  function passStr(s) {
    const p = Ah(s, W.__wbindgen_export2, W.__wbindgen_export3);
    return [p, Aw];
  }

  // wasm 约定：16 字节返回区 (ptr, len, errObj, errFlag)
  function callStrRet(fnName, ...args) {
    const stack = W.__wbindgen_add_to_stack_pointer(-16);
    let p = 0, l = 0, errObj = 0, errFlag = 0;
    try {
      const flat = [];
      for (const a of args) {
        if (typeof a === "string") { const [pp, ll] = passStr(a); flat.push(pp, ll); }
        else flat.push(a);
      }
      W[fnName](stack, ...flat);
      const dv = An();
      p = dv.getInt32(stack + 0, true);
      l = dv.getInt32(stack + 4, true);
      errObj = dv.getInt32(stack + 8, true);
      errFlag = dv.getInt32(stack + 12, true);
    } finally {
      W.__wbindgen_add_to_stack_pointer(16);
    }
    if (errFlag) {
      const e = Au(errObj);
      const err = new Error(typeof e === "string" ? e : JSON.stringify(e));
      err.__wasm = e;
      throw err;
    }
    const out = Ar(p, l);
    W.__wbindgen_export4(p, l, 1);
    return out;
  }

  return {
    isInitialized: () => W.utosec_is_initialized() !== 0,

    /** 用 /api/v1/license 拿到的 token 初始化（一次性） */
    initLicenseBlinded: (token) => {
      const stack = W.__wbindgen_add_to_stack_pointer(-16);
      let p = 0, errFlag = 0;
      try {
        const [tp, tl] = passStr(token);
        W.utosec_init_license_blinded(stack, tp, tl, Math.floor(Date.now() / 1000));
        const dv = An();
        p = dv.getInt32(stack + 0, true);
        errFlag = dv.getInt32(stack + 4, true);
      } finally {
        W.__wbindgen_add_to_stack_pointer(16);
      }
      if (errFlag) {
        const e = Au(p);
        throw new Error("init_license: " + (typeof e === "string" ? e : JSON.stringify(e)));
      }
    },

    evictExpired: () => W.utosec_evict_expired(),

    /** 返回 "hit"（密钥已缓存）或密钥描述符 JSON（需 POST /keys/record-key） */
    probe: (keyName, blob) => callStrRet("utosec_probe_key_by_key", keyName, blob),

    /** 返回 JSON 字符串 [baseKey, plaintext] */
    decrypt: (keyName, blob) => callStrRet("utosec_decrypt_by_key", keyName, blob),

    /** 把 record-key 接口返回的密钥灌进引擎 */
    ingestKey: (json) => {
      const stack = W.__wbindgen_add_to_stack_pointer(-16);
      let p = 0, errFlag = 0;
      try {
        const [jp, jl] = passStr(json);
        W.utosec_ingest_key(stack, jp, jl);
        const dv = An();
        p = dv.getInt32(stack + 0, true);
        errFlag = dv.getInt32(stack + 4, true);
      } finally {
        W.__wbindgen_add_to_stack_pointer(16);
      }
      if (errFlag) {
        const e = Au(p);
        throw new Error("ingest_key: " + (typeof e === "string" ? e : JSON.stringify(e)));
      }
    },

    raw: () => W,
  };
}

module.exports = { createEngine };
