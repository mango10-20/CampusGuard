// TC-01-05 账号停用（UI 部分）：已停用账号以正确密码登录 5173，验证提示「账号已停用」、停留登录页且不写登录态。
// 断言来源：openspec/specs/user-auth/spec.md「停用或已删除账号拒绝登录」、
// openspec/specs/web-login/spec.md「登录失败按错误码提示 / 账号停用提示」、
// docs/course/测试用例表.md TC-01-05。
//
// 运行：
//   node tests\ui\test_TC-01-05.mjs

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
const COMMAND = "node tests\\ui\\test_TC-01-05.mjs";
const TEMP_PASSWORD = "Test@1234";

function nowStamp() {
  const d = new Date();
  const p = (n) => String(n).padStart(2, "0");
  return {
    ts: `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}_${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}`,
    text: `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`,
  };
}

const started = nowStamp();
const reportPath = path.join(REPORT_DIR, `run_TC-01-05_ui_${started.ts}.md`);
const TEMP_USERNAME = `tc0105_ui_${started.ts}`;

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
    `# TC-01-05 执行报告（UI） ${started.ts}`,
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
const profileDir = path.join(os.tmpdir(), `cg-ui-tc0105-${process.pid}-${Date.now()}`);
let edgeProc = null;
let cdp = null;
let adminToken = "";
let tempId = null;

async function main() {
  note(
    "环境",
    `- 前端：${WEB}\n- 后端：${API}\n- Edge：${EDGE}\n- CDP 端口：${port}\n- 临时 profile：${profileDir}\n- 临时停用账号：${TEMP_USERNAME}`,
  );
  if (!existsSync(EDGE)) {
    check("无头 Edge 可执行文件存在", false, `未找到 ${EDGE}`);
    return;
  }

  // ---- 准备：admin 登录、创建临时账号并停用 ----
  const adminLogin = await apiJson(`${API}/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username: "admin", password: "Admin@123" }),
  });
  adminToken = (adminLogin.json?.data || {}).token || "";
  note("准备：admin 登录", `HTTP ${adminLogin.status} / code=${adminLogin.json?.code}`);
  if (!check("admin 登录成功并取得 token", adminLogin.status === 200 && adminToken.length > 0)) {
    return;
  }
  const createResp = await apiJson(`${API}/users`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${adminToken}` },
    body: JSON.stringify({
      username: TEMP_USERNAME,
      realName: "停用测试",
      accountType: "personal",
      staffId: 2,
      roleIds: [3],
      password: TEMP_PASSWORD,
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
  const patchResp = await apiJson(`${API}/users/${tempId}/status`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${adminToken}` },
    body: JSON.stringify({ status: 0 }),
  });
  note(
    "准备：停用临时账号",
    `- 响应 HTTP ${patchResp.status}\n\`\`\`json\n${JSON.stringify(patchResp.json, null, 2)}\n\`\`\``,
  );
  if (
    !check(
      "停用临时账号成功（status=0）",
      patchResp.status === 200 && patchResp.json?.code === 0 && patchResp.json?.data?.status === 0,
      `status=${patchResp.status} body=${JSON.stringify(patchResp.json).slice(0, 300)}`,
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
    const a = setVal('input[placeholder="请输入用户名"]', ${JSON.stringify(TEMP_USERNAME)});
    const b = setVal('input[placeholder="请输入密码"]', ${JSON.stringify(TEMP_PASSWORD)});
    const btn = document.querySelector('button.login-button');
    if (!a || !b || !btn) return false;
    btn.click();
    return true;
  })()`);
  if (!check("登录表单已填入已停用账号与正确密码并点击登录", filled === true, `filled=${filled}`)) {
    return;
  }

  await waitFor(
    async () =>
      (await cdp.eval(
        `!!document.querySelector('.login-alert .el-alert__title') && document.querySelector('.login-alert .el-alert__title').textContent.trim().length > 0`,
      )) === true,
    15000,
    "登录失败提示出现",
  );

  const state = await cdp.eval(`(() => {
    const titleEl = document.querySelector('.login-alert .el-alert__title');
    return {
      path: location.pathname,
      search: location.search,
      alertTitle: titleEl ? titleEl.textContent.trim() : '',
      authRaw: sessionStorage.getItem('campusguard_auth'),
      hasUsernameInput: !!document.querySelector('input[placeholder="请输入用户名"]'),
    };
  })()`);
  note("登录失败后的页面状态", "```json\n" + JSON.stringify(state, null, 2) + "\n```");

  check(
    "错误提示含「账号已停用」且完整文案为「账号已停用，请联系管理员」",
    state.alertTitle.includes("账号已停用") && state.alertTitle === "账号已停用，请联系管理员",
    `alertTitle=${state.alertTitle}`,
  );
  check(
    "URL 仍为 /login，未跳转 /dashboard",
    state.path === "/login" && state.search === "",
    `path=${state.path} search=${state.search}`,
  );
  check(
    "sessionStorage.campusguard_auth 不存在（未写入登录态）",
    state.authRaw === null || state.authRaw === "",
    `authRaw=${state.authRaw}`,
  );
    check("页面仍停留在登录表单", state.hasUsernameInput === true, `hasUsernameInput=${state.hasUsernameInput}`);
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
      check(
        "清理：DELETE 临时账号返回 HTTP 200 / code=0",
        del.status === 200 && del.json?.code === 0,
        `status=${del.status} body=${JSON.stringify(del.json).slice(0, 300)}`,
      );
    } catch (e) {
      check("清理：DELETE 临时账号未抛异常", false, String(e));
    }
  }
  writeReport();
  console.log(`REPORT=${reportPath}`);
  process.exit(failed > 0 ? 1 : 0);
}
