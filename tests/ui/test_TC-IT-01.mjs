// TC-IT-01 WebSocket 鉴权（UI 部分）：无头 Edge 走 5173，以 admin 登录进入主布局，
// 验证自动建立 1 条 /ws?token=... 连接；将 admin 账号停用后关闭页面连接触发重连，
// 第 2 条连接收到关闭码 4401；此后超过 3 秒重连间隔仍不再发起第 3 条连接（4401 不重连）。
// 断言来源：openspec/specs/web-realtime/spec.md「退出登录关闭连接且鉴权失败不重连」、
// openspec/specs/realtime-push/spec.md「非法/过期/停用 token 被关闭」、
// tests/CASES.md TC-IT-01。
//
// 运行：
//   node tests\ui\test_TC-IT-01.mjs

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
const COMMAND = "node tests\\ui\\test_TC-IT-01.mjs";
const ADMIN_ID = 1;

// 在页面脚本执行前包装 window.WebSocket，记录每次连接的 URL / open / closeCode
const WS_TRACK_SOURCE = `(() => {
  const NativeWS = window.WebSocket;
  window.__cgWsLog = [];
  window.__cgWsInstances = [];
  function TrackedWS(url, protocols) {
    const ws = protocols === undefined ? new NativeWS(url) : new NativeWS(url, protocols);
    let pathname = '';
    try { pathname = new URL(String(url), window.location.href).pathname; } catch (e) {}
    if (pathname === '/ws') {
      const rec = { url: String(url), opened: false, closeCode: null, createdAt: Date.now() };
      window.__cgWsLog.push(rec);
      window.__cgWsInstances.push(ws);
      ws.addEventListener('open', () => { rec.opened = true; });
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
const reportPath = path.join(REPORT_DIR, `run_TC-IT-01_ui_${started.ts}.md`);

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
    `# TC-IT-01 执行报告（UI） ${started.ts}`,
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
const profileDir = path.join(os.tmpdir(), `cg-ui-tcit01-${process.pid}-${Date.now()}`);
let edgeProc = null;
let cdp = null;
let accountDisabled = false;

async function main() {
  note("环境", `- 前端：${WEB}\n- Edge：${EDGE}\n- CDP 端口：${port}\n- 临时 profile：${profileDir}`);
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
  await cdp.send("Page.addScriptToEvaluateOnNewDocument", { source: WS_TRACK_SOURCE });

  // ---- 打开登录页并以 admin 登录 ----
  await cdp.send("Page.navigate", { url: `${WEB}/login` });
  await waitFor(
    async () =>
      (await cdp.eval(
        `document.readyState === 'complete' && !!document.querySelector('input[placeholder="请输入用户名"]') && !!document.querySelector('button.login-button')`,
      )) === true,
    15000,
    "登录页渲染出用户名输入框与登录按钮",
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
      (await cdp.eval(
        `location.pathname === '/dashboard' && document.querySelectorAll('.layout-menu .menu-title').length > 0`,
      )) === true,
    15000,
    "登录成功跳转 /dashboard 并渲染侧栏菜单",
  );

  // ---- ① 首次连接 ----
  await waitFor(
    async () =>
      (await cdp.eval(`Array.isArray(window.__cgWsLog) && window.__cgWsLog.length >= 1 && window.__cgWsLog[0].opened === true`)) === true,
    10000,
    "页面自动建立 WebSocket 并 open",
  );
  let log = await cdp.eval(`JSON.parse(JSON.stringify(window.__cgWsLog))`);
  note("① 登录后的 WebSocket 连接记录", `\`${JSON.stringify(log)}\``);
  let firstUrl = null;
  try {
    firstUrl = new URL(log[0].url);
  } catch (e) {
    firstUrl = null;
  }
  check(
    "① 建立 1 条 WebSocket，路径 /ws 且 token 查询参数非空、状态已 open",
    Array.isArray(log) &&
      log.length === 1 &&
      firstUrl !== null &&
      firstUrl.pathname === "/ws" &&
      Boolean(firstUrl.searchParams.get("token")) &&
      log[0].opened === true,
    `log=${JSON.stringify(log)}`,
  );

  // ---- ② 停用 admin，关闭页面当前连接触发重连 ----
  const disableOut = mysqlExec(`UPDATE user SET status=0 WHERE id=${ADMIN_ID}; SELECT status FROM user WHERE id=${ADMIN_ID};`);
  accountDisabled = true;
  note("② 停用 admin", `- SQL 输出：\`${disableOut}\``);
  check("② admin 账号已停用（status=0）", disableOut.split(/\s+/).pop() === "0", `out=${disableOut}`);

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
      (await cdp.eval(
        `Array.isArray(window.__cgWsLog) && window.__cgWsLog.length >= 2 && window.__cgWsLog[1].closeCode === 4401`,
      )) === true,
    10000,
    "第 2 条 WebSocket 连接以 4401 关闭",
  );
  log = await cdp.eval(`JSON.parse(JSON.stringify(window.__cgWsLog))`);
  note("② 重连后的 WebSocket 连接记录", `\`${JSON.stringify(log)}\``);
  let secondUrl = null;
  try {
    secondUrl = new URL(log[1].url);
  } catch (e) {
    secondUrl = null;
  }
  check(
    "② 第 2 条 WebSocket 路径 /ws 且携带 token，关闭码 4401",
    log.length >= 2 &&
      secondUrl !== null &&
      secondUrl.pathname === "/ws" &&
      Boolean(secondUrl.searchParams.get("token")) &&
      log[1].closeCode === 4401,
    `log=${JSON.stringify(log)}`,
  );

  // ---- ③ 超过重连间隔后不再发起连接 ----
  await sleep(4500);
  log = await cdp.eval(`JSON.parse(JSON.stringify(window.__cgWsLog))`);
  note("③ 等待 4.5 秒后的 WebSocket 连接记录", `\`${JSON.stringify(log)}\``);
  check(
    "③ 等待 4.5 秒后连接记录数仍为 2，未发起第 3 次连接（收到 4401 不重连）",
    Array.isArray(log) && log.length === 2 && log[1].closeCode === 4401,
    `log=${JSON.stringify(log)}`,
  );
}

try {
  await main();
} catch (e) {
  check("执行未抛异常", false, `${e && e.name ? e.name : "Error"}: ${e && e.message ? e.message : e}`);
} finally {
  if (accountDisabled) {
    try {
      mysqlExec(`UPDATE user SET status=1 WHERE id=${ADMIN_ID};`);
      const st = mysqlExec(`SELECT status FROM user WHERE id=${ADMIN_ID};`);
      note("收尾恢复 admin", `- status=${st}`);
      check("收尾恢复 admin status=1", st.split(/\s+/).pop() === "1", `status=${st}`);
      accountDisabled = false;
    } catch (e) {
      check("收尾恢复 admin status=1", false, String(e && e.message ? e.message : e));
    }
  }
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
