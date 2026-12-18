// TC-02-06 重置后强制改密（UI 部分）：重置临时账号密码后登录跳 /password?forced=1、
// 显示强制改密提示条、直接访问其他页面被拦回改密页；改密后清态回 /login，新密码登录不受限。
// 断言来源：openspec/specs/web-account-management/spec.md「重置密码后强制改密」各 Scenario、
// docs/course/测试用例表.md TC-02-06。
//
// 运行：
//   node tests\ui\test_TC-02-06.mjs

import { spawn } from "node:child_process";
import { existsSync, mkdirSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, "..", "..");
const REPORT_DIR = path.join(ROOT, "tests", "reports");
const WEB = process.env.CG_WEB || "http://localhost:5173";
const API = process.env.CG_API || "http://127.0.0.1:8000/api/v1";
const EDGE =
  process.env.CG_EDGE || "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe";
const COMMAND = "node tests\\ui\\test_TC-02-06.mjs";
const RESET_PASSWORD = "Campus@123";
const NEW_PASSWORD = "Force@1234";
const FORCED_HINT = "密码已重置，请先修改密码后再继续使用系统";

function nowStamp() {
  const d = new Date();
  const p = (n) => String(n).padStart(2, "0");
  return {
    ts: `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}_${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}`,
    text: `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`,
  };
}

const started = nowStamp();
const reportPath = path.join(REPORT_DIR, `run_TC-02-06_ui_${started.ts}.md`);
const TEMP_USERNAME = `tc0206_ui_${started.ts}`;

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
    `# TC-02-06 执行报告（UI） ${started.ts}`,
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

async function apiJson(url, options) {
  const res = await fetch(url, options);
  const text = await res.text();
  let json = {};
  try {
    json = JSON.parse(text);
  } catch (e) {
    json = { raw: text };
  }
  return { status: res.status, json };
}

const port = 9333 + Math.floor(Math.random() * 200);
const profileDir = path.join(os.tmpdir(), `cg-ui-tc0206-${process.pid}-${Date.now()}`);
let edgeProc = null;
let cdp = null;
let adminToken = "";
let tempId = null;

async function fillLoginAndSubmit(cdp, username, password) {
  return cdp.eval(`(() => {
    const setVal = (sel, v) => {
      const el = document.querySelector(sel);
      if (!el) return false;
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
      setter.call(el, v);
      el.dispatchEvent(new Event('input', { bubbles: true }));
      return true;
    };
    const a = setVal('input[placeholder="请输入用户名"]', ${JSON.stringify(username)});
    const b = setVal('input[placeholder="请输入密码"]', ${JSON.stringify(password)});
    const btn = document.querySelector('button.login-button');
    if (!a || !b || !btn) return false;
    btn.click();
    return true;
  })()`);
}

async function main() {
  note(
    "环境",
    `- 前端：${WEB}\n- 后端：${API}\n- Edge：${EDGE}\n- CDP 端口：${port}\n- 临时 profile：${profileDir}\n- 临时账号：${TEMP_USERNAME}`,
  );
  if (!existsSync(EDGE)) {
    check("无头 Edge 可执行文件存在", false, `未找到 ${EDGE}`);
    return;
  }

  // ---- 准备：创建临时账号并重置密码 ----
  const adminLogin = await apiJson(`${API}/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username: "admin", password: "Admin@123" }),
  });
  adminToken = (adminLogin.json?.data || {}).token || "";
  if (!check("admin 登录成功并取得 token", adminLogin.status === 200 && adminToken.length > 0)) {
    return;
  }
  const createResp = await apiJson(`${API}/users`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${adminToken}` },
    body: JSON.stringify({
      username: TEMP_USERNAME,
      realName: "强制改密界面测试",
      accountType: "personal",
      staffId: 2,
      roleIds: [3],
      password: "Init@1234",
    }),
  });
  tempId = createResp.json?.data?.id ?? null;
  note(
    "准备：创建临时账号",
    `- 响应 HTTP ${createResp.status}\n\`\`\`json\n${JSON.stringify(createResp.json, null, 2)}\n\`\`\``,
  );
  if (!check("创建临时个人账号成功", createResp.status === 200 && Number.isInteger(tempId))) {
    return;
  }
  const resetResp = await apiJson(`${API}/users/${tempId}/reset-password`, {
    method: "POST",
    headers: { Authorization: `Bearer ${adminToken}` },
  });
  const resetData = resetResp.json?.data || {};
  note(
    "准备：重置密码（不传请求体）",
    `- 响应 HTTP ${resetResp.status}\n\`\`\`json\n${JSON.stringify(resetResp.json, null, 2)}\n\`\`\``,
  );
  if (
    !check(
      "重置密码成功：data.password == 'Campus@123'、mustChangePwd == true",
      resetResp.status === 200 &&
        resetResp.json?.code === 0 &&
        resetData.password === RESET_PASSWORD &&
        resetData.mustChangePwd === true,
      `status=${resetResp.status} data=${JSON.stringify(resetData)}`,
    )
  ) {
    return;
  }
  const directLogin = await apiJson(`${API}/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username: TEMP_USERNAME, password: RESET_PASSWORD }),
  });
  note(
    "准备：API 校验重置后登录响应",
    `- HTTP ${directLogin.status} / user.mustChangePwd=${directLogin.json?.data?.user?.mustChangePwd}`,
  );
  check(
    "重置后 API 登录返回 user.mustChangePwd == true",
    directLogin.status === 200 &&
      directLogin.json?.code === 0 &&
      directLogin.json?.data?.user?.mustChangePwd === true,
    `status=${directLogin.status} body=${JSON.stringify(directLogin.json).slice(0, 300)}`,
  );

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

  // ---- 登录临时账号 → 应被带到 /password?forced=1 ----
  await cdp.send("Page.navigate", { url: `${WEB}/login` });
  await waitFor(
    async () =>
      (await cdp.eval(
        `document.readyState === 'complete' && !!document.querySelector('input[placeholder="请输入用户名"]') && !!document.querySelector('button.login-button')`,
      )) === true,
    15000,
    "登录页渲染出用户名输入框与登录按钮",
  );
  const filled = await fillLoginAndSubmit(cdp, TEMP_USERNAME, RESET_PASSWORD);
  if (!check("登录表单已填入临时账号 / Campus@123 并提交", filled === true)) return;
  await waitFor(
    async () =>
      (await cdp.eval(
        `location.pathname === '/password' && location.search.includes('forced=1') && !!document.querySelector('.password-page')`,
      )) === true,
    15000,
    "登录后被带到 /password?forced=1",
  );

  const forcedState = await cdp.eval(`(() => {
    const alerts = Array.from(document.querySelectorAll('.password-page .el-alert__title')).map((e) => e.textContent.trim());
    let auth = null;
    try { auth = JSON.parse(sessionStorage.getItem('campusguard_auth') || 'null'); } catch (e) { auth = null; }
    return {
      path: location.pathname,
      search: location.search,
      href: location.href,
      alerts,
      passwordInputs: document.querySelectorAll('.password-page input[type="password"]').length,
      panelTitle: (document.querySelector('.password-page .panel-title')?.textContent || '').trim(),
      authUsername: auth && auth.user ? auth.user.username : null,
      mustChangePwd: auth && auth.user ? auth.user.mustChangePwd : null,
    };
  })()`);
  note("重置密码账号登录后的页面状态", "```json\n" + JSON.stringify(forcedState, null, 2) + "\n```");
  check(
    "登录成功 URL 变为 /password?forced=1（不是 /dashboard）",
    forcedState.path === "/password" && forcedState.search.includes("forced=1"),
    `href=${forcedState.href}`,
  );
  check(
    "页面显示强制改密提示条「密码已重置，请先修改密码后再继续使用系统」",
    Array.isArray(forcedState.alerts) && forcedState.alerts.some((t) => t.includes(FORCED_HINT)),
    `alerts=${JSON.stringify(forcedState.alerts)}`,
  );
  check(
    "修改密码表单展示三个 type=password 输入框",
    forcedState.passwordInputs === 3 && forcedState.panelTitle === "修改密码",
    `inputs=${forcedState.passwordInputs} panelTitle=${forcedState.panelTitle}`,
  );
  check(
    "本地登录态记录 user.mustChangePwd == true",
    forcedState.authUsername === TEMP_USERNAME && forcedState.mustChangePwd === true,
    `username=${forcedState.authUsername} mustChangePwd=${forcedState.mustChangePwd}`,
  );

  // ---- 未改密前直接访问 /dashboard、/events、/accounts 均被拦回 /password?forced=1 ----
  for (const targetPath of ["/dashboard", "/events", "/accounts"]) {
    await cdp.send("Page.navigate", { url: `${WEB}${targetPath}` });
    let ok = true;
    try {
      await waitFor(
        async () =>
          (await cdp.eval(
            `document.readyState === 'complete' && location.pathname === '/password' && location.search.includes('forced=1') && !!document.querySelector('.password-page')`,
          )) === true,
        12000,
        `访问 ${targetPath} 被重定向到改密页`,
      );
    } catch (e) {
      ok = false;
    }
    const st = await cdp.eval(`(() => ({
      path: location.pathname,
      search: location.search,
      panelTitle: (document.querySelector('.password-page .panel-title')?.textContent || '').trim(),
      forcedAlert: Array.from(document.querySelectorAll('.password-page .el-alert__title')).some((e) => (e.textContent || '').includes(${JSON.stringify(FORCED_HINT)})),
    }))()`);
    note(`直接访问 ${targetPath} 后的状态`, "```json\n" + JSON.stringify(st, null, 2) + "\n```");
    check(
      `未改密前直接访问 ${targetPath} 被重定向到 /password?forced=1 且只渲染修改密码页`,
      ok === true && st.path === "/password" && st.search.includes("forced=1") && st.panelTitle === "修改密码" && st.forcedAlert === true,
      JSON.stringify(st),
    );
  }

  // ---- 在 /password?forced=1 改密 ----
  const submitted = await cdp.eval(`(() => {
    const setVal = (sel, v) => {
      const el = document.querySelector(sel);
      if (!el) return false;
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
      setter.call(el, v);
      el.dispatchEvent(new Event('input', { bubbles: true }));
      return true;
    };
    const a = setVal('.password-page input[placeholder="请输入原密码"]', ${JSON.stringify(RESET_PASSWORD)});
    const b = setVal('.password-page input[placeholder="请输入 8–32 位新密码"]', ${JSON.stringify(NEW_PASSWORD)});
    const c = setVal('.password-page input[placeholder="请再次输入新密码"]', ${JSON.stringify(NEW_PASSWORD)});
    const btn = document.querySelector('.password-button');
    if (!a || !b || !c || !btn) return false;
    btn.click();
    return true;
  })()`);
  if (!check("改密表单已填入 Campus@123 / Force@1234 / Force@1234 并提交", submitted === true)) {
    return;
  }
  await waitFor(
    async () => (await cdp.eval(`location.pathname === '/login'`)) === true,
    12000,
    "改密成功后跳转 /login",
  );
  const afterChange = await cdp.eval(`(() => ({
    path: location.pathname,
    authRaw: sessionStorage.getItem('campusguard_auth'),
  }))()`);
  note("改密成功后的状态", "```json\n" + JSON.stringify(afterChange, null, 2) + "\n```");
  check(
    "改密后 URL 变为 /login 且 sessionStorage.campusguard_auth 不存在",
    afterChange.path === "/login" && (afterChange.authRaw === null || afterChange.authRaw === ""),
    JSON.stringify(afterChange),
  );

  // ---- 旧初始密码登录失败 ----
  const fillOld = await fillLoginAndSubmit(cdp, TEMP_USERNAME, RESET_PASSWORD);
  if (!check("登录页已填入 Campus@123 并提交", fillOld === true)) return;
  await waitFor(
    async () =>
      (await cdp.eval(
        `!!document.querySelector('.login-alert .el-alert__title') && document.querySelector('.login-alert .el-alert__title').textContent.includes('用户名或密码错误')`,
      )) === true,
    12000,
    "Campus@123 登录提示用户名或密码错误",
  );
  const oldLogin = await cdp.eval(`(() => ({
    path: location.pathname,
    alert: (document.querySelector('.login-alert .el-alert__title')?.textContent || '').trim(),
  }))()`);
  note("Campus@123 登录失败状态", "```json\n" + JSON.stringify(oldLogin, null, 2) + "\n```");
  check(
    "Campus@123 登录显示含「用户名或密码错误」并停留 /login",
    oldLogin.path === "/login" && oldLogin.alert.includes("用户名或密码错误"),
    JSON.stringify(oldLogin),
  );

  // ---- 新密码登录成功、不受强制改密限制 ----
  const fillNew = await fillLoginAndSubmit(cdp, TEMP_USERNAME, NEW_PASSWORD);
  if (!check("登录页已填入 Force@1234 并提交", fillNew === true)) return;
  await waitFor(
    async () =>
      (await cdp.eval(
        `location.pathname === '/dashboard' && document.querySelectorAll('.layout-menu .menu-title').length > 0`,
      )) === true,
    15000,
    "Force@1234 登录进入 /dashboard",
  );
  const newLogin = await cdp.eval(`(() => {
    let auth = null;
    try { auth = JSON.parse(sessionStorage.getItem('campusguard_auth') || 'null'); } catch (e) { auth = null; }
    const alerts = Array.from(document.querySelectorAll('.el-alert__title')).map((e) => e.textContent.trim());
    return {
      path: location.pathname,
      search: location.search,
      username: auth && auth.user ? auth.user.username : null,
      mustChangePwd: auth && auth.user ? auth.user.mustChangePwd : null,
      alerts,
    };
  })()`);
  note("新密码登录成功状态", "```json\n" + JSON.stringify(newLogin, null, 2) + "\n```");
  check(
    "Force@1234 登录进入 /dashboard、本地 user.mustChangePwd == false、不显示强制改密提示",
    newLogin.path === "/dashboard" &&
      newLogin.search === "" &&
      newLogin.username === TEMP_USERNAME &&
      newLogin.mustChangePwd === false &&
      !newLogin.alerts.some((t) => t.includes(FORCED_HINT)),
    JSON.stringify(newLogin),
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
  if (tempId && adminToken) {
    try {
      const del = await apiJson(`${API}/users/${tempId}`, {
        method: "DELETE",
        headers: { Authorization: `Bearer ${adminToken}` },
      });
      note(
        "清理：DELETE 临时账号",
        `- 请求：DELETE ${API}/users/${tempId}\n- 响应 HTTP ${del.status}\n\`\`\`json\n${JSON.stringify(del.json, null, 2)}\n\`\`\``,
      );
      check("清理：DELETE 临时账号返回 HTTP 200 / code=0", del.status === 200 && del.json?.code === 0, `status=${del.status}`);
    } catch (e) {
      check("清理：DELETE 临时账号未抛异常", false, String(e));
    }
  }
  writeReport();
  console.log(`REPORT=${reportPath}`);
  process.exit(failed > 0 ? 1 : 0);
}
