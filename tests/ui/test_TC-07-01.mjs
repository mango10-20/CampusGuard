// TC-07-01 新增个人账号（UI）：绑定人员留空必须可保存，前端不得拦截。
// 断言来源：openspec/changes/allow-personal-account-without-staff/specs/web-account-management/spec.md
// 「新增个人账号表单与前端校验」「新增个人账号成功（绑定人员留空）」
//
// 运行：node tests\ui\test_TC-07-01.mjs
// 注意：脚本用逻辑删除清理临时账号，硬清理见同批次验证命令。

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
const COMMAND = "node tests\\ui\\test_TC-07-01.mjs";

const stamp = new Date().toISOString().replace(/[-:.TZ]/g, "").slice(0, 14);
const USERNAME = `ui_nostaff_${stamp}`;
const PASSWORD = "UiNoStaff@123";
const reportPath = path.join(REPORT_DIR, `run_TC-07-01_ui_${stamp}.md`);

const rows = [];
let passed = 0;
let failed = 0;

function check(name, cond, detail = "") {
  const ok = Boolean(cond);
  ok ? passed++ : failed++;
  console.log(`${ok ? "PASS" : "FAIL"} ${name}${ok ? "" : " " + detail}`);
  rows.push({ name, res: ok ? "PASS" : "FAIL", detail: String(detail) });
  return ok;
}

function writeReport() {
  mkdirSync(REPORT_DIR, { recursive: true });
  const lines = [
    "# TC-07-01 执行报告（UI）",
    "",
    `- 命令：\`${COMMAND}\``,
    `- 结果：${passed} PASS / ${failed} FAIL`,
    "",
    "## 断言明细",
    "",
    "| # | 断言 | 结果 | 详情 |",
    "|---|---|---|---|",
  ];
  rows.forEach((r, i) =>
    lines.push(`| ${i + 1} | ${r.name} | ${r.res} | ${r.detail.replace(/\|/g, "\\|")} |`)
  );
  writeFileSync(reportPath, lines.join("\n") + "\n", "utf-8");
}

function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms));
}

async function waitFor(fn, timeout, desc) {
  const start = Date.now();
  while (Date.now() - start < timeout) {
    try {
      if (await fn()) return true;
    } catch (e) {
      // ignore and retry
    }
    await sleep(200);
  }
  throw new Error(`等待超时：${desc}`);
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
      this.ws.addEventListener("open", resolve, { once: true });
      this.ws.addEventListener("error", reject, { once: true });
    });
    this.ws.addEventListener("message", (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        msg.error ? reject(new Error(msg.error.message)) : resolve(msg.result);
        return;
      }
      if (msg.method && this.handlers.has(msg.method)) {
        for (const fn of this.handlers.get(msg.method)) fn(msg.params || {});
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
    if (r.exceptionDetails) throw new Error(JSON.stringify(r.exceptionDetails).slice(0, 500));
    return r.result?.value;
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
  try {
    return { status: res.status, json: JSON.parse(text) };
  } catch (e) {
    return { status: res.status, json: { raw: text } };
  }
}

const port = 9600 + Math.floor(Math.random() * 200);
const profile = path.join(os.tmpdir(), `cg-ui-tc0701-${process.pid}-${Date.now()}`);
let edge = null;
let cdp = null;
let adminToken = "";
let createdId = null;

async function setInput(cdp, placeholder, value) {
  return cdp.eval(`(() => {
    const el = document.querySelector('input[placeholder=${JSON.stringify(placeholder)}]');
    if (!el) return false;
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
    setter.call(el, ${JSON.stringify(value)});
    el.dispatchEvent(new Event('input', { bubbles: true }));
    return true;
  })()`);
}

async function clickButtonText(cdp, text, scope = "document") {
  return cdp.eval(`(() => {
    const buttons = Array.from(${scope}.querySelectorAll('button'));
    const btn = buttons.find((b) => b.innerText.trim() === ${JSON.stringify(text)});
    if (!btn) return false;
    btn.click();
    return true;
  })()`);
}

async function dialogOpen(cdp) {
  return cdp.eval(
    `Array.from(document.querySelectorAll('.el-dialog')).some((d) => d.offsetParent !== null)`
  );
}

async function main() {
  const login = await apiJson(`${API}/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username: "admin", password: "Admin@123" }),
  });
  adminToken = login.json?.data?.token || "";
  if (!check("admin 登录成功", login.status === 200 && adminToken.length > 0)) return;

  if (!existsSync(EDGE)) {
    check("Edge 可执行文件存在", false, EDGE);
    return;
  }
  edge = spawn(
    EDGE,
    [
      "--headless=new",
      "--disable-gpu",
      "--no-first-run",
      "--no-default-browser-check",
      "--disable-extensions",
      `--remote-debugging-port=${port}`,
      `--user-data-dir=${profile}`,
      "--window-size=1440,900",
      "about:blank",
    ],
    { stdio: "ignore" }
  );
  let target = null;
  await waitFor(async () => {
    const res = await fetch(`http://127.0.0.1:${port}/json/list`);
    const list = await res.json();
    target = list.find((t) => t.type === "page" && t.webSocketDebuggerUrl?.startsWith("ws://"));
    return Boolean(target);
  }, 15000, "获取 CDP page");
  cdp = new CDP(target.webSocketDebuggerUrl);
  await cdp.connect();
  await cdp.send("Page.enable");
  await cdp.send("Runtime.enable");
  await cdp.send("Network.enable");

  const calls = [];
  cdp.on("Network.requestWillBeSent", (p) => {
    const url = p.request?.url || "";
    if (url.includes("/api/v1/users") && ["POST", "PUT"].includes(p.request?.method)) {
      calls.push({ method: p.request.method, url, body: p.request.postData || "" });
    }
  });

  await cdp.send("Page.navigate", { url: `${WEB}/login` });
  await waitFor(
    () => cdp.eval(`!!document.querySelector('button.login-button')`),
    15000,
    "登录页渲染"
  );
  await setInput(cdp, "请输入用户名", "admin");
  await setInput(cdp, "请输入密码", "Admin@123");
  await cdp.eval(`document.querySelector('button.login-button').click()`);
  await waitFor(() => cdp.eval(`location.pathname === '/dashboard'`), 15000, "登录跳转概览");

  await cdp.send("Page.navigate", { url: `${WEB}/accounts` });
  await waitFor(
    () => cdp.eval(`document.body.innerText.includes('账号管理') && document.body.innerText.includes('新增账号')`),
    15000,
    "账号管理页加载"
  );
  await clickButtonText(cdp, "新增账号");
  await waitFor(
    () => cdp.eval(`Array.from(document.querySelectorAll('.el-dialog')).some(d => d.offsetParent !== null && d.innerText.includes('新增账号'))`),
    10000,
    "新增账号弹窗打开"
  );

  const labelOk = await cdp.eval(
    `document.querySelector('.el-dialog')?.innerText.includes('绑定人员（可选）') === true`
  );
  check("绑定人员标签标注为可选", labelOk, `labelOk=${labelOk}`);

  const filled =
    (await setInput(cdp, "登录用户名，如 post-lab", USERNAME)) &&
    (await setInput(cdp, "显示名称", "界面测试管理员")) &&
    (await setInput(cdp, "8–32 位初始密码", PASSWORD));
  check("新增弹窗三个输入框已填入", filled === true);

  await waitFor(
    async () => (await cdp.eval(`document.querySelectorAll('.el-dialog .el-checkbox').length`)) > 0,
    10000,
    "角色复选框加载"
  );
  await cdp.eval(`document.querySelector('.el-dialog .el-checkbox').click()`);

  await clickButtonText(cdp, "保存", "document.querySelector('.el-dialog')");
  await waitFor(
    () =>
      cdp.eval(
        `!Array.from(document.querySelectorAll('.el-dialog')).some(d => d.offsetParent !== null && d.innerText.includes('新增账号'))`
      ),
    15000,
    "新增弹窗关闭"
  );

  const postCall = calls.find((c) => c.method === "POST" && /\/users$/.test(c.url));
  const postBody = postCall ? JSON.parse(postCall.body || "{}") : {};
  check(
    "POST /users 已发出且 staffId 留空（不传或 null）",
    Boolean(postCall) && (postBody.staffId === undefined || postBody.staffId === null),
    JSON.stringify(postBody)
  );
  check(
    "前端未因绑定人员留空而拦截（弹窗已关闭）",
    !(await dialogOpen(cdp)),
    ""
  );

  const list = await apiJson(
    `${API}/users?keyword=${encodeURIComponent(USERNAME)}`,
    { headers: { Authorization: `Bearer ${adminToken}` } }
  );
  const item = (list.json?.data?.items || []).find((u) => u.username === USERNAME);
  createdId = item?.id || null;
  check(
    "创建结果可在列表查到且绑定人员为空",
    Boolean(item) && item.staffId === null && item.staffName === null,
    JSON.stringify(item || {})
  );

  // 编辑同一账号，不选绑定人员直接保存：PUT 也应带 null 且不被前端拦截
  await waitFor(
    () => cdp.eval(`document.body.innerText.includes(${JSON.stringify(USERNAME)})`),
    10000,
    "列表出现新账号"
  );
  const editClicked = await cdp.eval(`(() => {
    const row = Array.from(document.querySelectorAll('.el-table__row')).find(r => r.innerText.includes(${JSON.stringify(USERNAME)}));
    if (!row) return false;
    const btn = Array.from(row.querySelectorAll('button')).find(b => b.innerText.trim() === '编辑');
    if (!btn) return false;
    btn.click();
    return true;
  })()`);
  check("找到新账号并点击编辑", editClicked === true);
  await waitFor(
    () => cdp.eval(`Array.from(document.querySelectorAll('.el-dialog')).some(d => d.offsetParent !== null && d.innerText.includes('编辑账号'))`),
    10000,
    "编辑弹窗打开"
  );
  await clickButtonText(cdp, "保存", "document.querySelector('.el-dialog')");
  await waitFor(
    () =>
      cdp.eval(
        `!Array.from(document.querySelectorAll('.el-dialog')).some(d => d.offsetParent !== null && d.innerText.includes('编辑账号'))`
      ),
    15000,
    "编辑弹窗关闭"
  );
  const putCall = calls.find((c) => c.method === "PUT" && /\/users\/\d+$/.test(c.url));
  const putBody = putCall ? JSON.parse(putCall.body || "{}") : {};
  check(
    "PUT /users/{id} 已发出且 staffId 为 null",
    Boolean(putCall) && putBody.staffId === null,
    JSON.stringify(putBody)
  );

  // 岗位账号所属区域仍必填：切到岗位账号后不填区域点保存，应被前端拦下
  await clickButtonText(cdp, "新增账号");
  await waitFor(
    () => cdp.eval(`Array.from(document.querySelectorAll('.el-dialog')).some(d => d.offsetParent !== null && d.innerText.includes('新增账号'))`),
    10000,
    "再次打开新增弹窗"
  );
  await cdp.eval(`(() => {
    const radios = Array.from(document.querySelectorAll('.el-dialog .el-radio'));
    const post = radios.find(r => r.innerText.includes('岗位账号'));
    if (post) post.click();
    return Boolean(post);
  })()`);
  const before = calls.length;
  await clickButtonText(cdp, "保存", "document.querySelector('.el-dialog')");
  await sleep(400);
  const blocked = await cdp.eval(
    `document.querySelector('.el-dialog')?.innerText.includes('请选择所属区域') === true`
  );
  check("岗位账号未选区域仍被前端拦截", blocked === true && calls.length === before);
}

try {
  await main();
} catch (e) {
  check("执行未抛异常", false, `${e?.name || "Error"}: ${e?.message || e}`);
  console.error(e?.stack || String(e));
} finally {
  if (cdp) cdp.close();
  if (edge && !edge.killed) edge.kill();
  await sleep(400);
  try {
    rmSync(profile, { recursive: true, force: true });
  } catch (e) {
    // ignore
  }
  if (createdId && adminToken) {
    const del = await apiJson(`${API}/users/${createdId}`, {
      method: "DELETE",
      headers: { Authorization: `Bearer ${adminToken}` },
    });
    check("清理：删除临时账号", del.status === 200 && del.json?.code === 0, del.status);
  }
  writeReport();
  console.log(`REPORT=${reportPath}`);
  process.exit(failed > 0 ? 1 : 0);
}
