// TC-02-01 正常修改密码（UI 部分）：登录临时账号 → 顶栏修改密码 → 改密成功清态回 /login → 旧密码失败、新密码登录成功。
// 断言来源：openspec/specs/user-auth/spec.md「修改自己的密码」、
// openspec/specs/web-password/spec.md「修改成功清态并回到登录页 / 正确原密码修改成功」、
// docs/course/测试用例表.md TC-02-01。
//
// 运行：
//   node tests\ui\test_TC-02-01.mjs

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
const COMMAND = "node tests\\ui\\test_TC-02-01.mjs";
const OLD_PASSWORD = "Init@1234";
const NEW_PASSWORD = "NewPass@1234";

function nowStamp() {
  const d = new Date();
  const p = (n) => String(n).padStart(2, "0");
  return {
    ts: `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}_${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}`,
    text: `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`,
  };
}

const started = nowStamp();
const reportPath = path.join(REPORT_DIR, `run_TC-02-01_ui_${started.ts}.md`);
const TEMP_USERNAME = `tc0201_ui_${started.ts}`;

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
    `# TC-02-01 执行报告（UI） ${started.ts}`,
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
const profileDir = path.join(os.tmpdir(), `cg-ui-tc0201-${process.pid}-${Date.now()}`);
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

  // ---- 准备：admin 登录并创建临时个人账号 ----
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
      realName: "改密界面测试",
      accountType: "personal",
      staffId: 2,
      roleIds: [3],
      password: OLD_PASSWORD,
    }),
  });
  tempId = createResp.json?.data?.id ?? null;
  note(
    "准备：创建临时账号",
    `- 响应 HTTP ${createResp.status}\n\`\`\`json\n${JSON.stringify(createResp.json, null, 2)}\n\`\`\``,
  );
  if (
    !check(
      "创建临时账号成功且 mustChangePwd=false",
      createResp.status === 200 &&
        createResp.json?.code === 0 &&
        Number.isInteger(tempId) &&
        createResp.json?.data?.mustChangePwd === false,
      `status=${createResp.status} body=${JSON.stringify(createResp.json).slice(0, 400)}`,
    )
  ) {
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
      // 响应体读取失败时保留 null
    }
  });

  // ---- 登录临时账号 ----
  await cdp.send("Page.navigate", { url: `${WEB}/login` });
  await waitFor(
    async () =>
      (await cdp.eval(
        `document.readyState === 'complete' && !!document.querySelector('input[placeholder="请输入用户名"]') && !!document.querySelector('button.login-button')`,
      )) === true,
    15000,
    "登录页渲染出用户名输入框与登录按钮",
  );
  const filled = await fillLoginAndSubmit(cdp, TEMP_USERNAME, OLD_PASSWORD);
  if (!check("登录表单已填入临时账号 / Init@1234 并提交", filled === true)) return;
  await waitFor(
    async () =>
      (await cdp.eval(
        `location.pathname === '/dashboard' && document.querySelectorAll('.layout-menu .menu-title').length > 0`,
      )) === true,
    15000,
    "临时账号登录进入 /dashboard",
  );

  // ---- 点击顶栏「修改密码」进入 /password ----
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
  const formState = await cdp.eval(`(() => ({
    path: location.pathname,
    titles: Array.from(document.querySelectorAll('.password-page .el-form-item__label')).map((e) => e.textContent.trim()),
    passwordInputs: document.querySelectorAll('.password-page input[type="password"]').length,
    hasButton: !!document.querySelector('.password-button'),
  }))()`);
  note("修改密码页状态", "```json\n" + JSON.stringify(formState, null, 2) + "\n```");
  check(
    "修改密码页有原密码/新密码/确认新密码三个 type=password 输入框与提交按钮",
    formState.path === "/password" &&
      formState.passwordInputs === 3 &&
      formState.hasButton === true &&
      formState.titles.join(",").includes("原密码") &&
      formState.titles.join(",").includes("新密码") &&
      formState.titles.join(",").includes("确认新密码"),
    JSON.stringify(formState),
  );

  // ---- 填写并提交改密 ----
  const submitted = await cdp.eval(`(() => {
    const setVal = (sel, v) => {
      const el = document.querySelector(sel);
      if (!el) return false;
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
      setter.call(el, v);
      el.dispatchEvent(new Event('input', { bubbles: true }));
      return true;
    };
    const a = setVal('.password-page input[placeholder="请输入原密码"]', ${JSON.stringify(OLD_PASSWORD)});
    const b = setVal('.password-page input[placeholder="请输入 8–32 位新密码"]', ${JSON.stringify(NEW_PASSWORD)});
    const c = setVal('.password-page input[placeholder="请再次输入新密码"]', ${JSON.stringify(NEW_PASSWORD)});
    const btn = document.querySelector('.password-button');
    if (!a || !b || !c || !btn) return false;
    btn.click();
    return true;
  })()`);
  if (!check("改密表单已填写 Init@1234 / NewPass@1234 / NewPass@1234 并提交", submitted === true)) {
    return;
  }

  await waitFor(
    async () => (await cdp.eval(`location.pathname === '/login'`)) === true,
    12000,
    "改密成功后跳转 /login",
  );
  await waitFor(
    async () => pwdRequests.length > 0 && pwdRequests[0].status !== null,
    8000,
    "捕获 POST /api/v1/auth/password 请求与响应",
  );
  await sleep(300);

  const afterState = await cdp.eval(`(() => ({
    path: location.pathname,
    search: location.search,
    authRaw: sessionStorage.getItem('campusguard_auth'),
    message: (document.querySelector('.el-message__content')?.textContent || '').trim(),
    messageBox: (document.querySelector('.el-message')?.textContent || '').trim(),
  }))()`);
  note("改密成功后的页面状态", "```json\n" + JSON.stringify(afterState, null, 2) + "\n```");
  const pwdReq = pwdRequests[0] || {};
  let postDataJson = null;
  try {
    postDataJson = JSON.parse(pwdReq.postData || "null");
  } catch (e) {
    postDataJson = null;
  }
  let respJson = null;
  try {
    respJson = JSON.parse(pwdReq.responseBody || "null");
  } catch (e) {
    respJson = null;
  }
  note(
    "捕获的改密请求与响应",
    `- 请求：\`${pwdReq.method} ${pwdReq.url}\`，postData=\`${pwdReq.postData}\`\n` +
      `- 响应：HTTP ${pwdReq.status}，body=\`${pwdReq.responseBody}\`\n` +
      `- 解析后 postData=\`${JSON.stringify(postDataJson)}\`，body=\`${JSON.stringify(respJson)}\``,
  );

  check(
    "捕获到且仅 1 次 POST /api/v1/auth/password，HTTP 200 且 code == 0",
    pwdRequests.length === 1 && pwdReq.status === 200 && respJson && respJson.code === 0,
    `count=${pwdRequests.length} status=${pwdReq.status} body=${pwdReq.responseBody}`,
  );
  check(
    "改密请求体含 oldPassword=Init@1234、newPassword=NewPass@1234，且不含确认密码字段",
    postDataJson &&
      postDataJson.oldPassword === OLD_PASSWORD &&
      postDataJson.newPassword === NEW_PASSWORD &&
      Object.keys(postDataJson).sort().join(",") === "newPassword,oldPassword",
    `postData=${pwdReq.postData}`,
  );
  check(
    "页面出现含「密码修改成功」的成功提示",
    (afterState.message || afterState.messageBox || "").includes("密码修改成功"),
    `message=${afterState.message} box=${afterState.messageBox}`,
  );
  check(
    "URL 变为 /login 且 sessionStorage.campusguard_auth 不存在",
    afterState.path === "/login" && (afterState.authRaw === null || afterState.authRaw === ""),
    `path=${afterState.path} authRaw=${afterState.authRaw}`,
  );

  // ---- 旧密码登录失败 ----
  const fillOld = await fillLoginAndSubmit(cdp, TEMP_USERNAME, OLD_PASSWORD);
  if (!check("登录页已填入旧密码 Init@1234 并提交", fillOld === true)) return;
  await waitFor(
    async () =>
      (await cdp.eval(
        `!!document.querySelector('.login-alert .el-alert__title') && document.querySelector('.login-alert .el-alert__title').textContent.includes('用户名或密码错误')`,
      )) === true,
    12000,
    "旧密码登录提示用户名或密码错误",
  );
  const oldLoginState = await cdp.eval(`(() => ({
    path: location.pathname,
    alert: (document.querySelector('.login-alert .el-alert__title')?.textContent || '').trim(),
    authRaw: sessionStorage.getItem('campusguard_auth'),
  }))()`);
  note("旧密码登录失败状态", "```json\n" + JSON.stringify(oldLoginState, null, 2) + "\n```");
  check(
    "旧密码登录显示含「用户名或密码错误」并停留 /login，未写登录态",
    oldLoginState.path === "/login" &&
      oldLoginState.alert.includes("用户名或密码错误") &&
      (oldLoginState.authRaw === null || oldLoginState.authRaw === ""),
    JSON.stringify(oldLoginState),
  );

  // ---- 新密码登录成功 ----
  const fillNew = await fillLoginAndSubmit(cdp, TEMP_USERNAME, NEW_PASSWORD);
  if (!check("登录页已填入新密码 NewPass@1234 并提交", fillNew === true)) return;
  await waitFor(
    async () =>
      (await cdp.eval(
        `location.pathname === '/dashboard' && document.querySelectorAll('.layout-menu .menu-title').length > 0`,
      )) === true,
    15000,
    "新密码登录进入 /dashboard",
  );
  const newLoginState = await cdp.eval(`(() => {
    let auth = null;
    try { auth = JSON.parse(sessionStorage.getItem('campusguard_auth') || 'null'); } catch (e) { auth = null; }
    return {
      path: location.pathname,
      username: auth && auth.user ? auth.user.username : null,
      mustChangePwd: auth && auth.user ? auth.user.mustChangePwd : null,
      hasToken: Boolean(auth && auth.token),
    };
  })()`);
  note("新密码登录成功状态", "```json\n" + JSON.stringify(newLoginState, null, 2) + "\n```");
  check(
    "新密码登录进入 /dashboard，本地登录态含 token、username 正确且 mustChangePwd=false",
    newLoginState.path === "/dashboard" &&
      newLoginState.hasToken === true &&
      newLoginState.username === TEMP_USERNAME &&
      newLoginState.mustChangePwd === false,
    JSON.stringify(newLoginState),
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
