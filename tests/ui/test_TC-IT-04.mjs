// TC-IT-04 断线补取（UI 部分）：无头 Edge 走 5173，admin 登录进入主布局后建立第 1 条 /ws?token= 连接，
// 首次 open 触发 GET /api/v1/events?status=pending&page=1&size=1；在页面内关闭当前连接模拟异常断开，
// 约 3 秒后重连为第 2 条连接，第 2 次 open 再次主动补取同一 GET（不依赖服务端消息补偿）。
// 断言来源：openspec/specs/web-realtime/spec.md「WebSocket 连接、心跳与重连补取 / 登录建立连接并在重连时补取待复核数量」、
// docs/course/测试用例表.md TC-IT-04、tests/CASES.md TC-IT-04。
//
// 运行：
//   node tests\ui\test_TC-IT-04.mjs

import { spawn, execFileSync } from "node:child_process";
import { existsSync, mkdirSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, "..", "..");
const REPORT_DIR = path.join(ROOT, "tests", "reports");
const WEB = process.env.CG_WEB || "http://localhost:5173";
const EDGE =
  process.env.CG_EDGE || "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe";
const MYSQL = process.env.CG_MYSQL || "D:/software/mysql-8.0.45-winx64/bin/mysql.exe";
const COMMAND = "node tests\\ui\\test_TC-IT-04.mjs";

const TRACK_SOURCE = `(() => {
  window.__cgErrors = [];
  window.__cgWsLog = [];
  window.__cgWsInstances = [];
  window.__cgReqLog = [];
  window.addEventListener('error', (e) => { window.__cgErrors.push('error:' + (e && e.message ? e.message : 'unknown')); });
  window.addEventListener('unhandledrejection', (e) => { window.__cgErrors.push('rejection:' + String(e && e.reason ? e.reason : 'unknown')); });
  const NativeWS = window.WebSocket;
  function TrackedWS(url, protocols) {
    const ws = protocols === undefined ? new NativeWS(url) : new NativeWS(url, protocols);
    let pathname = '';
    try { pathname = new URL(String(url), window.location.href).pathname; } catch (e) {}
    if (pathname === '/ws') {
      const rec = { url: String(url), opened: false, closeCode: null, createdAt: Date.now() };
      window.__cgWsLog.push(rec);
      window.__cgWsInstances.push(ws);
      ws.addEventListener('open', () => { rec.opened = true; rec.openedAt = Date.now(); });
      ws.addEventListener('close', (ev) => { rec.closeCode = ev.code; rec.closedAt = Date.now(); });
    }
    return ws;
  }
  TrackedWS.prototype = NativeWS.prototype;
  TrackedWS.CONNECTING = NativeWS.CONNECTING;
  TrackedWS.OPEN = NativeWS.OPEN;
  TrackedWS.CLOSING = NativeWS.CLOSING;
  TrackedWS.CLOSED = NativeWS.CLOSED;
  window.WebSocket = TrackedWS;

  const origOpen = XMLHttpRequest.prototype.open;
  const origSend = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.open = function(method, url) {
    try {
      const rec = { method: String(method), url: String(url), ts: Date.now(), status: null, via: 'xhr' };
      this.__cgReq = rec;
      window.__cgReqLog.push(rec);
    } catch (e) {}
    return origOpen.apply(this, arguments);
  };
  XMLHttpRequest.prototype.send = function() {
    try {
      if (this.__cgReq) {
        this.addEventListener('load', () => {
          try { this.__cgReq.status = this.status; } catch (e) {}
        });
      }
    } catch (e) {}
    return origSend.apply(this, arguments);
  };
  if (window.fetch) {
    const origFetch = window.fetch;
    window.fetch = function(input, init) {
      const rec = { method: ((init && init.method) || (input && input.method) || 'GET').toUpperCase(), url: String(typeof input === 'string' ? input : (input && input.url) || ''), ts: Date.now(), status: null, via: 'fetch' };
      window.__cgReqLog.push(rec);
      return origFetch.apply(this, arguments).then((resp) => {
        try { rec.status = resp.status; } catch (e) {}
        return resp;
      });
    };
  }
})();`;

function nowStamp() {
  const d = new Date();
  const p = (n) => String(n).padStart(2, "0");
  return {
    ts: `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}_${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}`,
    text: `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`,
  };
}

const started = nowStamp();
const reportPath = path.join(REPORT_DIR, `run_TC-IT-04_ui_${started.ts}.md`);

const rows = [];
const notes = [];
let passed = 0;
let failed = 0;

function check(name, cond, detail = "") {
  const ok = Boolean(cond);
  if (ok) {
    passed += 1;
    console.log(`PASS ${name}`);
  } else {
    failed += 1;
    console.log(`FAIL ${name} ${detail}`);
  }
  rows.push({ name, res: ok ? "PASS" : "FAIL", detail: String(detail) });
  return ok;
}

function note(title, content) {
  notes.push({ title, content });
}

function writeReport() {
  const ended = nowStamp();
  mkdirSync(REPORT_DIR, { recursive: true });
  const lines = [
    `# TC-IT-04 执行报告（UI） ${started.ts}`,
    "",
    `- 命令：\`${COMMAND}\``,
    `- 开始时间：${started.text}`,
    `- 结束时间：${ended.text}`,
    `- 结果：${passed} PASS / ${failed} FAIL`,
    "",
  ];
  for (const n of notes) {
    lines.push(`## ${n.title}`, "", n.content, "");
  }
  lines.push("## 断言明细", "", "| # | 断言 | 结果 | 详情 |", "|---|---|---|---|");
  rows.forEach((r, i) => {
    const d = r.detail.replace(/\|/g, "\\|").replace(/\n/g, " ");
    lines.push(`| ${i + 1} | ${r.name} | ${r.res} | ${d} |`);
  });
  lines.push("");
  writeFileSync(reportPath, lines.join("\n"), "utf-8");
}

function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms));
}

async function waitFor(fn, timeoutMs, desc) {
  const begin = Date.now();
  let lastErr = "";
  while (Date.now() - begin < timeoutMs) {
    try {
      if (await fn()) return true;
    } catch (e) {
      lastErr = String(e && e.message ? e.message : e);
    }
    await sleep(200);
  }
  throw new Error(`等待超时（${timeoutMs}ms）：${desc}${lastErr ? " / " + lastErr : ""}`);
}

function mysqlExec(sql) {
  return execFileSync(
    MYSQL,
    ["-uroot", "-pcampusguard", "campusguard", "-N", "-e", sql],
    { encoding: "utf8" },
  ).trim();
}

class CDP {
  constructor(wsUrl) {
    this.wsUrl = wsUrl;
    this.seq = 0;
    this.pending = new Map();
  }

  async connect() {
    this.ws = new WebSocket(this.wsUrl);
    await new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error("CDP WebSocket 连接超时")), 10000);
      this.ws.addEventListener("open", () => {
        clearTimeout(timer);
        resolve();
      });
      this.ws.addEventListener("error", (e) => {
        clearTimeout(timer);
        reject(new Error("CDP WebSocket error: " + (e && e.message ? e.message : "unknown")));
      });
    });
    this.ws.addEventListener("message", (ev) => {
      let msg;
      try {
        msg = JSON.parse(ev.data);
      } catch (e) {
        return;
      }
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error(`CDP ${msg.error.message}`));
        else resolve(msg.result);
      }
    });
  }

  send(method, params = {}) {
    const id = ++this.seq;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }

  async eval(expression) {
    const r = await this.send("Runtime.evaluate", {
      expression,
      returnByValue: true,
      awaitPromise: true,
    });
    if (r && r.exceptionDetails) {
      throw new Error("JS 异常: " + JSON.stringify(r.exceptionDetails).slice(0, 600));
    }
    return r && r.result ? r.result.value : undefined;
  }

  close() {
    try {
      this.ws.close();
    } catch (e) {
      // ignore
    }
  }
}

const port = 9333 + Math.floor(Math.random() * 200);
const profileDir = path.join(os.tmpdir(), `cg-ui-tcit04-${process.pid}-${Date.now()}`);
let edgeProc = null;
let cdp = null;

async function main() {
  const statsBefore = mysqlExec(
    "SELECT CONCAT((SELECT COUNT(*) FROM system_log),'|',(SELECT COUNT(*) FROM event),'|',(SELECT COUNT(*) FROM disposal_task));",
  );
  note(
    "环境与基线",
    `- 前端：${WEB}\n- Edge：${EDGE}\n- CDP 端口：${port}\n- 临时 profile：${profileDir}\n- system_log|event|disposal_task 计数：${statsBefore}`,
  );
  if (!existsSync(EDGE)) {
    check("无头 Edge 可执行文件存在", false, `未找到 ${EDGE}`);
    return;
  }
  edgeProc = spawn(
    EDGE,
    [
      "--headless=new",
      "--disable-gpu",
      "--no-first-run",
      "--no-default-browser-check",
      "--disable-extensions",
      `--remote-debugging-port=${port}`,
      `--user-data-dir=${profileDir}`,
      "--window-size=1440,900",
      "about:blank",
    ],
    { stdio: "ignore" },
  );

  let target = null;
  await waitFor(
    async () => {
      const res = await fetch(`http://127.0.0.1:${port}/json/list`);
      const list = await res.json();
      target = list.find((t) => t.type === "page" && t.webSocketDebuggerUrl);
      return Boolean(target);
    },
    15000,
    "获取 Edge CDP page target",
  );

  cdp = new CDP(target.webSocketDebuggerUrl);
  await cdp.connect();
  await cdp.send("Page.enable");
  await cdp.send("Runtime.enable");
  await cdp.send("Page.addScriptToEvaluateOnNewDocument", { source: TRACK_SOURCE });

  // ---- admin 登录 ----
  await cdp.send("Page.navigate", { url: `${WEB}/login` });
  await waitFor(
    async () =>
      (await cdp.eval(
        `document.readyState === 'complete' && !!document.querySelector('input[placeholder="请输入用户名"]') && !!document.querySelector('button.login-button')`,
      )) === true,
    15000,
    "登录页渲染",
  );
  const filled = await cdp.eval(`(() => {
    const setVal = (sel, v) => {
      const el = document.querySelector(sel);
      if (!el) return false;
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
      setter.call(el, v);
      el.dispatchEvent(new Event('input', { bubbles: true }));
      return true;
    };
    const a = setVal('input[placeholder="请输入用户名"]', 'admin');
    const b = setVal('input[placeholder="请输入密码"]', 'Admin@123');
    const btn = document.querySelector('button.login-button');
    if (!a || !b || !btn) return false;
    btn.click();
    return true;
  })()`);
  if (!check("admin 登录表单已填入并提交", filled === true, `filled=${filled}`)) return;

  await waitFor(
    async () =>
      (await cdp.eval(`location.pathname === '/dashboard' && document.querySelectorAll('.layout-menu .menu-title').length === 11`)) === true,
    15000,
    "登录成功进入 /dashboard 且侧栏 11 项",
  );

  await waitFor(
    async () =>
      (await cdp.eval(`Array.isArray(window.__cgWsLog) && window.__cgWsLog.length >= 1 && window.__cgWsLog[0].opened === true`)) === true,
    10000,
    "第 1 条 WebSocket 连接建立",
  );
  await waitFor(
    async () =>
      (await cdp.eval(`window.__cgReqLog.some((r) => r.method === 'GET' && /\\/events\\?/.test(r.url) && r.url.includes('status=pending') && r.url.includes('page=1') && r.url.includes('size=1') && r.status === 200)`)) === true,
    10000,
    "第 1 次 open 后发出待复核补取请求并 200",
  );

  const snapshot1 = await cdp.eval(`(() => {
    const isPendingFetch = (r) => {
      try {
        if (r.method !== 'GET') return false;
        const u = new URL(r.url, location.origin);
        if (!u.pathname.endsWith('/events')) return false;
        return u.searchParams.get('status') === 'pending' && u.searchParams.get('page') === '1' && u.searchParams.get('size') === '1';
      } catch (e) { return false; }
    };
    const reqs = window.__cgReqLog.filter(isPendingFetch);
    return {
      wsLog: JSON.parse(JSON.stringify(window.__cgWsLog)),
      pendingReqs: reqs.map((r) => ({ url: r.url, status: r.status, ts: r.ts, method: r.method })),
      token: (() => { try { return JSON.parse(sessionStorage.getItem('campusguard_auth') || '{}').token || ''; } catch (e) { return ''; } })(),
      path: location.pathname,
    };
  })()`);
  note("① 首次连接与补取", `\`${JSON.stringify(snapshot1)}\``);
  let firstWsUrl = null;
  try {
    firstWsUrl = new URL(snapshot1.wsLog[0].url);
  } catch (e) {
    firstWsUrl = null;
  }
  check(
    "① 建立第 1 条 /ws 连接（路径 /ws、token 查询参数非空、已 open）且侧栏 11 项",
    snapshot1.wsLog.length === 1
      && snapshot1.wsLog[0].opened === true
      && firstWsUrl !== null
      && firstWsUrl.pathname === "/ws"
      && Boolean(firstWsUrl.searchParams.get("token"))
      && snapshot1.path === "/dashboard",
    `snapshot1=${JSON.stringify(snapshot1)}`,
  );
  check(
    "① 首次 open 触发 1 次 GET /api/v1/events?status=pending&page=1&size=1 且 HTTP 200",
    snapshot1.pendingReqs.length === 1
      && snapshot1.pendingReqs[0].status === 200
      && snapshot1.pendingReqs[0].url.includes("/events")
      && snapshot1.token.length > 0,
    `pendingReqs=${JSON.stringify(snapshot1.pendingReqs)}`,
  );

  // ---- ② 页面内关闭当前连接触发异常断线重连 ----
  const beforeCloseMs = Date.now();
  const closeCalled = await cdp.eval(`(() => {
    const list = window.__cgWsInstances || [];
    const ws = list[list.length - 1];
    if (!ws) return false;
    ws.close();
    return true;
  })()`);
  check("② 调用页面内当前 WebSocket 连接 close() 触发重连", closeCalled === true, `closeCalled=${closeCalled}`);

  await waitFor(
    async () =>
      (await cdp.eval(`Array.isArray(window.__cgWsLog) && window.__cgWsLog.length >= 2 && window.__cgWsLog[0].closedAt > 0 && window.__cgWsLog[1].opened === true`)) === true,
    12000,
    "约 3 秒后重连建立第 2 条 WebSocket",
  );
  // 等待第 2 次补取请求返回 200
  await waitFor(
    async () =>
      (await cdp.eval(`(() => {
        const reqs = window.__cgReqLog.filter((r) => {
          try {
            if (r.method !== 'GET') return false;
            const u = new URL(r.url, location.origin);
            if (!u.pathname.endsWith('/events')) return false;
            return u.searchParams.get('status') === 'pending' && u.searchParams.get('page') === '1' && u.searchParams.get('size') === '1';
          } catch (e) { return false; }
        });
        return reqs.length >= 2 && reqs.every((r) => r.status === 200);
      })()`)) === true,
    10000,
    "重连后再次发出待复核补取请求并 200",
  );
  await sleep(800);

  const snapshot2 = await cdp.eval(`(() => {
    const isPendingFetch = (r) => {
      try {
        if (r.method !== 'GET') return false;
        const u = new URL(r.url, location.origin);
        if (!u.pathname.endsWith('/events')) return false;
        return u.searchParams.get('status') === 'pending' && u.searchParams.get('page') === '1' && u.searchParams.get('size') === '1';
      } catch (e) { return false; }
    };
    return {
      wsLog: JSON.parse(JSON.stringify(window.__cgWsLog)),
      pendingReqs: window.__cgReqLog.filter(isPendingFetch).map((r) => ({ url: r.url, status: r.status, ts: r.ts, method: r.method })),
      errors: window.__cgErrors,
      path: location.pathname,
      menuCount: document.querySelectorAll('.layout-menu .menu-title').length,
      token: (() => { try { return JSON.parse(sessionStorage.getItem('campusguard_auth') || '{}').token || ''; } catch (e) { return ''; } })(),
    };
  })()`);
  note("② 重连后的连接与补取记录", `\`${JSON.stringify(snapshot2)}\``);
  let secondWsUrl = null;
  try {
    secondWsUrl = new URL(snapshot2.wsLog[1].url);
  } catch (e) {
    secondWsUrl = null;
  }
  check(
    "② 第 2 条 /ws 连接建立（路径 /ws、携带 token、已 open）且第 1 条关闭码非 4401",
    snapshot2.wsLog.length >= 2
      && snapshot2.wsLog[0].closeCode !== null
      && snapshot2.wsLog[0].closeCode !== 4401
      && snapshot2.wsLog[1].opened === true
      && secondWsUrl !== null
      && secondWsUrl.pathname === "/ws"
      && Boolean(secondWsUrl.searchParams.get("token")),
    `wsLog=${JSON.stringify(snapshot2.wsLog)}`,
  );
  const pendingList = snapshot2.pendingReqs;
  const secondWsCreatedAt = snapshot2.wsLog[1].createdAt;
  const refetchBefore = pendingList.filter((r) => r.ts < beforeCloseMs).length;
  const refetchAfter = pendingList.filter((r) => r.ts >= secondWsCreatedAt).length;
  check(
    "③ 第 2 次 open 后前端再次主动发出 GET /api/v1/events?status=pending&page=1&size=1（补取总数 ≥2，重连后 ≥1 次且 200）",
    pendingList.length >= 2
      && pendingList.every((r) => r.status === 200)
      && refetchBefore >= 1
      && refetchAfter >= 1,
    `pendingReqs=${JSON.stringify(pendingList)} closeMs=${beforeCloseMs} secondCreated=${secondWsCreatedAt}`,
  );
  check(
    "③ 补取不依赖服务端消息补偿：整个过程中未触发业务写入/推送，两次补取均紧随两条连接 open",
    snapshot2.wsLog[0].opened === true && snapshot2.wsLog[1].opened === true && pendingList.length === 2,
    `wsLog=${JSON.stringify(snapshot2.wsLog)} pending=${JSON.stringify(pendingList)}`,
  );
  check(
    "④ 页面无未捕获 JS 异常，侧栏仍 11 项，登录态保留且仍在 /dashboard",
    Array.isArray(snapshot2.errors) && snapshot2.errors.length === 0
      && snapshot2.menuCount === 11
      && snapshot2.token.length > 0
      && snapshot2.path === "/dashboard",
    `errors=${JSON.stringify(snapshot2.errors)} menu=${snapshot2.menuCount} path=${snapshot2.path}`,
  );

  const statsAfter = mysqlExec(
    "SELECT CONCAT((SELECT COUNT(*) FROM system_log),'|',(SELECT COUNT(*) FROM event),'|',(SELECT COUNT(*) FROM disposal_task));",
  );
  note("数据库核对", `- 基线：${statsBefore}\n- 执行后：${statsAfter}`);
  check("④ system_log/event/disposal_task 计数不变（测试只读）", statsAfter === statsBefore, `before=${statsBefore} after=${statsAfter}`);
}

try {
  await main();
} catch (e) {
  check("执行未抛异常", false, `${e && e.name ? e.name : "Error"}: ${e && e.message ? e.message : e}`);
} finally {
  if (cdp) cdp.close();
  if (edgeProc && !edgeProc.killed) {
    try {
      edgeProc.kill();
    } catch (e) {
      // ignore
    }
  }
  await sleep(400);
  try {
    rmSync(profileDir, { recursive: true, force: true });
  } catch (e) {
    // 临时 profile 清理失败不影响结果
  }
  writeReport();
  console.log(`REPORT=${reportPath}`);
  process.exit(failed > 0 ? 1 : 0);
}
