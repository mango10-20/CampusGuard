// TC-01-07 多标签登录态隔离（UI）：同一 Edge 配置下开两个标签分别登 admin 与 post-lab，
// 验证会话存储互不覆盖、退出只清当前标签、刷新保留、401 只清发起请求的标签。
// 断言来源：openspec/changes/isolate-login-state-per-tab/specs/web-login/spec.md
//
// 运行：
//   node tests\ui\test_TC-01-07.mjs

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
const COMMAND = "node tests\\ui\\test_TC-01-07.mjs";

function nowStamp() {
  const d = new Date();
  const p = (n) => String(n).padStart(2, "0");
  return {
    ts: `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}_${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}`,
    text: `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`,
  };
}

const started = nowStamp();
const reportPath = path.join(REPORT_DIR, `run_TC-01-07_ui_${started.ts}.md`);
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
    `# TC-01-07 执行报告（UI） ${started.ts}`,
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
    await sleep(250);
  }
  throw new Error(`等待超时（${timeoutMs}ms）：${desc}${lastErr ? " / " + lastErr : ""}`);
}

class CDP {
  constructor(wsUrl, label) {
    this.wsUrl = wsUrl;
    this.label = label;
    this.seq = 0;
    this.pending = new Map();
  }

  async connect() {
    this.ws = new WebSocket(this.wsUrl);
    await new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error(`${this.label} CDP WebSocket 连接超时`)), 10000);
      this.ws.addEventListener("open", () => {
        clearTimeout(timer);
        resolve();
      });
      this.ws.addEventListener("error", (e) => {
        clearTimeout(timer);
        reject(new Error(`${this.label} CDP WebSocket error: ${e && e.message ? e.message : "unknown"}`));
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

// 读取当前标签的登录态快照：会话存储键、token、用户名、顶栏身份与路由
const AUTH_SNAPSHOT = `(() => {
  const raw = sessionStorage.getItem('campusguard_auth');
  let auth = null;
  try { auth = raw ? JSON.parse(raw) : null; } catch (e) { auth = null; }
  return {
    path: location.pathname,
    hasKey: raw !== null,
    hasToken: Boolean(auth && typeof auth.token === 'string' && auth.token.length > 0),
    username: auth && auth.user ? auth.user.username : null,
    userName: (document.querySelector('.user-name')?.textContent || '').trim()
  };
})()`;

async function loginTab(cdp, username, password) {
  await cdp.send("Page.navigate", { url: `${WEB}/login` });
  await waitFor(
    async () =>
      (await cdp.eval(
        `document.readyState === 'complete' && !!document.querySelector('input[placeholder="请输入用户名"]') && !!document.querySelector('button.login-button')`,
      )) === true,
    15000,
    `${cdp.label} 登录页渲染`,
  );
  const ok = await cdp.eval(`(() => {
    const setVal = (sel, v) => {
      const el = document.querySelector(sel);
      if (!el) return false;
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
      setter.call(el, v);
      el.dispatchEvent(new Event('input', { bubbles: true }));
      return true;
    };
    if (!setVal('input[placeholder="请输入用户名"]', '${username}')) return false;
    if (!setVal('input[placeholder="请输入密码"]', '${password}')) return false;
    const btn = document.querySelector('button.login-button');
    if (!btn) return false;
    btn.click();
    return true;
  })()`);
  if (!ok) throw new Error(`${cdp.label} 登录表单填写失败`);
  await waitFor(
    async () => (await cdp.eval(`location.pathname === '/dashboard'`)) === true,
    15000,
    `${cdp.label} 登录跳转 /dashboard`,
  );
}

const port = 9333 + Math.floor(Math.random() * 200);
const profileDir = path.join(os.tmpdir(), `cg-ui-tc0107-${process.pid}-${Date.now()}`);
let edgeProc = null;
let cdpA = null;
let cdpB = null;

async function main() {
  note(
    "环境",
    `- 前端：${WEB}\n- Edge：${EDGE}\n- CDP 端口：${port}\n- 临时 profile：${profileDir}`,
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

  let targetA = null;
  await waitFor(
    async () => {
      const res = await fetch(`http://127.0.0.1:${port}/json/list`);
      const list = await res.json();
      targetA = list.find((t) => t.type === "page" && t.webSocketDebuggerUrl);
      return Boolean(targetA);
    },
    15000,
    "获取标签 A 的 CDP page target",
  );
  const resNew = await fetch(`http://127.0.0.1:${port}/json/new?about:blank`, { method: "PUT" });
  const targetB = await resNew.json();
  check(
    "同一浏览器配置下成功创建两个标签",
    Boolean(targetA.webSocketDebuggerUrl && targetB.webSocketDebuggerUrl),
    `A=${targetA.id} B=${targetB.id}`,
  );

  cdpA = new CDP(targetA.webSocketDebuggerUrl, "标签 A");
  cdpB = new CDP(targetB.webSocketDebuggerUrl, "标签 B");
  await cdpA.connect();
  await cdpB.connect();
  for (const c of [cdpA, cdpB]) {
    await c.send("Page.enable");
    await c.send("Runtime.enable");
  }

  // 两个标签分别登录不同账号
  await loginTab(cdpA, "admin", "Admin@123");
  await loginTab(cdpB, "post-lab", "Post@123");

  const aAfterBLogin = await cdpA.eval(AUTH_SNAPSHOT);
  const bState = await cdpB.eval(AUTH_SNAPSHOT);
  note("双标签登录后状态", `\`A=${JSON.stringify(aAfterBLogin)}\` \`B=${JSON.stringify(bState)}\``);
  check(
    "标签 A 登录 admin 后会话存储与顶栏为管理员",
    aAfterBLogin.path === "/dashboard" &&
      aAfterBLogin.hasToken &&
      aAfterBLogin.username === "admin" &&
      aAfterBLogin.userName.includes("张伟"),
    JSON.stringify(aAfterBLogin),
  );
  check(
    "标签 B 登录 post-lab 后会话存储与顶栏为岗位账号",
    bState.path === "/dashboard" &&
      bState.hasToken &&
      bState.username === "post-lab" &&
      bState.userName.includes("实验楼保安亭"),
    JSON.stringify(bState),
  );
  check(
    "标签 B 登录不覆盖标签 A 的登录态",
    aAfterBLogin.username === "admin" && aAfterBLogin.userName.includes("张伟"),
    `A=${JSON.stringify(aAfterBLogin)}`,
  );

  // 标签 A 退出，标签 B 不受影响
  const clicked = await cdpA.eval(`(() => {
    const btn = Array.from(document.querySelectorAll('button')).find(b => b.textContent.includes('退出登录'));
    if (!btn) return false;
    btn.click();
    return true;
  })()`);
  check("标签 A 点击退出登录按钮", clicked === true, `clicked=${clicked}`);
  await waitFor(
    async () => (await cdpA.eval(`location.pathname === '/login'`)) === true,
    15000,
    "标签 A 退出后跳登录页",
  );
  const aAfterLogout = await cdpA.eval(AUTH_SNAPSHOT);
  const bAfterALogout = await cdpB.eval(AUTH_SNAPSHOT);
  check(
    "退出只清当前标签：A 跳 /login 且会话存储清空",
    aAfterLogout.path === "/login" && aAfterLogout.hasKey === false,
    JSON.stringify(aAfterLogout),
  );
  check(
    "退出不影响另一标签：B 仍登录且会话存储与身份不变",
    bAfterALogout.path === "/dashboard" &&
      bAfterALogout.hasToken &&
      bAfterALogout.username === "post-lab" &&
      bAfterALogout.userName.includes("实验楼保安亭"),
    JSON.stringify(bAfterALogout),
  );

  // 刷新标签 B 仍保持登录
  await cdpB.send("Page.reload");
  await waitFor(
    async () => (await cdpB.eval(`location.pathname === '/dashboard'`)) === true,
    15000,
    "标签 B 刷新后保持登录",
  );
  const bAfterReload = await cdpB.eval(AUTH_SNAPSHOT);
  check(
    "刷新保留：标签 B 刷新后仍为 post-lab 登录态",
    bAfterReload.hasToken && bAfterReload.username === "post-lab",
    JSON.stringify(bAfterReload),
  );

  // 标签 A 重新登录，触发 40101 自动清理，只影响 A
  await loginTab(cdpA, "admin", "Admin@123");
  const triggered = await cdpA.eval(`(async () => {
    const raw = JSON.parse(sessionStorage.getItem('campusguard_auth') || 'null');
    if (!raw) return false;
    raw.token = 'invalid.token.value';
    sessionStorage.setItem('campusguard_auth', JSON.stringify(raw));
    const mod = await import('/src/api/request.js');
    try { await mod.default.get('/auth/me'); } catch (e) { /* 401 由拦截器处理 */ }
    return true;
  })()`);
  check("标签 A 触发 40101 请求", triggered === true, `triggered=${triggered}`);
  await waitFor(
    async () => (await cdpA.eval(`location.pathname === '/login'`)) === true,
    15000,
    "标签 A 收到 40101 后跳登录页",
  );
  const aAfter401 = await cdpA.eval(AUTH_SNAPSHOT);
  const bAfterA401 = await cdpB.eval(AUTH_SNAPSHOT);
  check(
    "401 只清当前标签：A 会话存储清空并跳 /login",
    aAfter401.path === "/login" && aAfter401.hasKey === false,
    JSON.stringify(aAfter401),
  );
  check(
    "401 不影响另一标签：B 仍为 post-lab 登录态",
    bAfterA401.path === "/dashboard" &&
      bAfterA401.hasToken &&
      bAfterA401.username === "post-lab",
    JSON.stringify(bAfterA401),
  );
}

try {
  await main();
} catch (e) {
  check("执行未抛异常", false, `${e && e.name ? e.name : "Error"}: ${e && e.message ? e.message : e}`);
} finally {
  if (cdpA) cdpA.close();
  if (cdpB) cdpB.close();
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
