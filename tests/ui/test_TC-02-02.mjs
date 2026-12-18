// TC-02-02 原密码错误（UI 部分）：登录 admin 进 /password，填错误原密码提交，
// 验证 40001 提示含「旧密码不正确」、停留 /password、保留输入与登录态。
// 断言来源：openspec/specs/user-auth/spec.md「修改自己的密码 / 旧密码错误被拒绝」、
// openspec/specs/web-password/spec.md「失败提示并保持登录态 / 原密码错误」、
// docs/course/测试用例表.md TC-02-02。
//
// 运行：
//   node tests\ui\test_TC-02-02.mjs

import { spawn } from "node:child_process";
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
const COMMAND = "node tests\\ui\\test_TC-02-02.mjs";
const WRONG_OLD = "Wrong@12345";
const NEW_PASSWORD = "ValidPass@123";

function nowStamp() {
  const d = new Date();
  const p = (n) => String(n).padStart(2, "0");
  return {
    ts: `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}_${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}`,
    text: `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`,
  };
}

const started = nowStamp();
const reportPath = path.join(REPORT_DIR, `run_TC-02-02_ui_${started.ts}.md`);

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
    `# TC-02-02 执行报告（UI） ${started.ts}`,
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

class CDP {
  constructor(wsUrl) {
    this.wsUrl = wsUrl;
    this.seq = 0;
    this.pending = new Map();
    this.handlers = new Map();
  }

  on(method, fn) {
    if (!this.handlers.has(method)) this.handlers.set(method, []);
    this.handlers.get(method).push(fn);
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
        return;
      }
      if (msg.method && this.handlers.has(msg.method)) {
        for (const fn of this.handlers.get(msg.method)) {
          try {
            fn(msg.params || {});
          } catch (e) {
            // 事件回调异常不影响主流程
          }
        }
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
const profileDir = path.join(os.tmpdir(), `cg-ui-tc0202-${process.pid}-${Date.now()}`);
let edgeProc = null;
let cdp = null;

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
  await cdp.send("Network.enable");

  const pwdRequests = [];
  const reqIndex = new Map();
  cdp.on("Network.requestWillBeSent", (params) => {
    const req = params.request || {};
    const url = String(req.url || "");
    if (url.includes("/api/v1/auth/password") && String(req.method || "").toUpperCase() === "POST") {
      const rec = {
        requestId: params.requestId,
        url,
        method: req.method,
        postData: req.postData || "",
        status: null,
        responseBody: null,
      };
      pwdRequests.push(rec);
      reqIndex.set(params.requestId, rec);
    }
  });
  cdp.on("Network.responseReceived", (params) => {
    const rec = reqIndex.get(params.requestId);
    if (rec) rec.status = params.response ? params.response.status : null;
  });
  cdp.on("Network.loadingFinished", async (params) => {
    const rec = reqIndex.get(params.requestId);
    if (!rec) return;
    try {
      const r = await cdp.send("Network.getResponseBody", { requestId: params.requestId });
      rec.responseBody = r && r.body ? r.body : null;
    } catch (e) {
      // 忽略响应体读取异常
    }
  });

  // ---- 登录 admin ----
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
  if (!check("登录表单已填入 admin / Admin@123 并提交", filled === true)) return;
  await waitFor(
    async () =>
      (await cdp.eval(
        `location.pathname === '/dashboard' && document.querySelectorAll('.layout-menu .menu-title').length > 0`,
      )) === true,
    15000,
    "admin 登录进入 /dashboard",
  );

  // ---- 进入 /password ----
  const clicked = await cdp.eval(`(() => {
    const btn = Array.from(document.querySelectorAll('.layout-header button')).find((b) => (b.textContent || '').includes('修改密码'));
    if (!btn) return false;
    btn.click();
    return true;
  })()`);
  if (!check("顶栏存在并点击「修改密码」入口", clicked === true)) return;
  await waitFor(
    async () =>
      (await cdp.eval(
        `location.pathname === '/password' && document.querySelectorAll('.password-page input[type="password"]').length === 3`,
      )) === true,
    10000,
    "进入 /password 并渲染三个掩码输入框",
  );

  // ---- 填写错误原密码并提交 ----
  const submitted = await cdp.eval(`(() => {
    const setVal = (sel, v) => {
      const el = document.querySelector(sel);
      if (!el) return false;
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
      setter.call(el, v);
      el.dispatchEvent(new Event('input', { bubbles: true }));
      return true;
    };
    const a = setVal('.password-page input[placeholder="请输入原密码"]', ${JSON.stringify(WRONG_OLD)});
    const b = setVal('.password-page input[placeholder="请输入 8–32 位新密码"]', ${JSON.stringify(NEW_PASSWORD)});
    const c = setVal('.password-page input[placeholder="请再次输入新密码"]', ${JSON.stringify(NEW_PASSWORD)});
    const btn = document.querySelector('.password-button');
    if (!a || !b || !c || !btn) return false;
    btn.click();
    return true;
  })()`);
  if (!check("改密表单已填入错误原密码 Wrong@12345 与合法新密码并提交", submitted === true)) {
    return;
  }

  await waitFor(
    async () => pwdRequests.length > 0 && pwdRequests[0].status !== null,
    10000,
    "捕获 POST /api/v1/auth/password 请求与响应",
  );
  await waitFor(
    async () =>
      (await cdp.eval(
        `Array.from(document.querySelectorAll('.password-page .el-alert__title')).some((e) => (e.textContent || '').includes('旧密码不正确'))`,
      )) === true,
    10000,
    "页面出现含「旧密码不正确」的错误提示",
  );
  await sleep(300);

  const state = await cdp.eval(`(() => {
    let auth = null;
    try { auth = JSON.parse(sessionStorage.getItem('campusguard_auth') || 'null'); } catch (e) { auth = null; }
    const alerts = Array.from(document.querySelectorAll('.password-page .el-alert__title')).map((e) => e.textContent.trim());
    const inputs = Array.from(document.querySelectorAll('.password-page input[type="password"]'));
    return {
      path: location.pathname,
      search: location.search,
      alerts,
      values: inputs.map((el) => el.value),
      hasAuth: Boolean(auth && typeof auth.token === 'string' && auth.token.length > 0),
      authUsername: auth && auth.user ? auth.user.username : null,
    };
  })()`);
  note("改密失败后的页面状态", "```json\n" + JSON.stringify(state, null, 2) + "\n```");

  const req = pwdRequests[0] || {};
  let respJson = null;
  try {
    respJson = JSON.parse(req.responseBody || "null");
  } catch (e) {
    respJson = null;
  }
  note(
    "捕获的改密请求与响应",
    `- 请求：\`${req.method} ${req.url}\`，共 ${pwdRequests.length} 次，postData=\`${req.postData}\`\n` +
      `- 响应：HTTP ${req.status}，body=\`${req.responseBody}\`\n` +
      `- 解析后 body=\`${JSON.stringify(respJson)}\``,
  );

  check(
    "捕获到且仅 1 次 POST /api/v1/auth/password，HTTP 400 且 code == 40001",
    pwdRequests.length === 1 && req.status === 400 && respJson && respJson.code === 40001,
    `count=${pwdRequests.length} status=${req.status} body=${req.responseBody}`,
  );
  check(
    "后端 message 含「旧密码不正确」，页面错误提示含「旧密码不正确」",
    respJson &&
      String(respJson.message || "").includes("旧密码不正确") &&
      state.alerts.some((a) => a.includes("旧密码不正确")),
    `message=${respJson ? respJson.message : null} alerts=${JSON.stringify(state.alerts)}`,
  );
  check(
    "URL 仍为 /password",
    state.path === "/password" && state.search === "",
    `path=${state.path} search=${state.search}`,
  );
  check(
    "三个输入框保留原输入（Wrong@12345 / ValidPass@123 / ValidPass@123）",
    Array.isArray(state.values) &&
      state.values.length === 3 &&
      state.values[0] === WRONG_OLD &&
      state.values[1] === NEW_PASSWORD &&
      state.values[2] === NEW_PASSWORD,
    `values=${JSON.stringify(state.values)}`,
  );
  check(
    "sessionStorage.campusguard_auth 仍存在且 user.username == 'admin'（登录态保留）",
    state.hasAuth === true && state.authUsername === "admin",
    `hasAuth=${state.hasAuth} username=${state.authUsername}`,
  );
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
