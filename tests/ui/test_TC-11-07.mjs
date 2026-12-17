// TC-11-07 反馈内容为空（UI 部分）：无头 Edge 走 5173，post-lab 登录进入 /tasks/68，
// 「处置结果」输入「已现场处置」而「现场情况说明」留空，点击「提交反馈」：
// 提示「请填写现场情况说明」、0 次 POST /tasks/68/feedback，输入保留、任务保持 processing。
// 断言来源：docs/course/测试用例表.md TC-11-07、tests/CASES.md TC-11-07。
//
// 运行：
//   node tests\ui\test_TC-11-07.mjs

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
const COMMAND = "node tests\\ui\\test_TC-11-07.mjs";

function nowStamp() {
  const d = new Date();
  const p = (n) => String(n).padStart(2, "0");
  return {
    ts: `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}_${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}`,
    text: `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`,
  };
}

const started = nowStamp();
const reportPath = path.join(REPORT_DIR, `run_TC-11-07_ui_${started.ts}.md`);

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
    `# TC-11-07 执行报告（UI） ${started.ts}`,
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
const profileDir = path.join(os.tmpdir(), `cg-ui-tc1107-${process.pid}-${Date.now()}`);
let edgeProc = null;
let cdp = null;

const TRACK_SOURCE = `(() => {
  window.__cgErrors = [];
  window.__cgReqLog = [];
  window.addEventListener('error', (e) => { window.__cgErrors.push('error:' + (e && e.message ? e.message : 'unknown')); });
  window.addEventListener('unhandledrejection', (e) => { window.__cgErrors.push('rejection:' + String(e && e.reason ? e.reason : 'unknown')); });
  const origOpen = XMLHttpRequest.prototype.open;
  XMLHttpRequest.prototype.open = function(method, url) {
    try { window.__cgReqLog.push({ method: String(method), url: String(url), ts: Date.now() }); } catch (e) {}
    return origOpen.apply(this, arguments);
  };
  if (window.fetch) {
    const origFetch = window.fetch;
    window.fetch = function(input, init) {
      try {
        const url = typeof input === 'string' ? input : (input && input.url) || '';
        const method = (init && init.method) || (input && input.method) || 'GET';
        window.__cgReqLog.push({ method: String(method), url: String(url), ts: Date.now() });
      } catch (e) {}
      return origFetch.apply(this, arguments);
    };
  }
})();`;

async function main() {
  const statsBefore = mysqlExec(
    "SELECT CONCAT((SELECT COUNT(*) FROM disposal_feedback),'|',(SELECT COUNT(*) FROM task_progress),'|',(SELECT COUNT(*) FROM system_log),'|',(SELECT status FROM disposal_task WHERE id=68));",
  );
  note("环境与基线", `- 前端：${WEB}\n- Edge：${EDGE}\n- 基线 feedback|progress|logs|task68status：${statsBefore}`);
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

  // ---- 登录 post-lab ----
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
    const a = setVal('input[placeholder="请输入用户名"]', 'post-lab');
    const b = setVal('input[placeholder="请输入密码"]', 'Post@123');
    const btn = document.querySelector('button.login-button');
    if (!a || !b || !btn) return false;
    btn.click();
    return true;
  })()`);
  if (!check("post-lab 登录表单已填入并提交", filled === true, `filled=${filled}`)) return;
  await waitFor(
    async () =>
      (await cdp.eval(`location.pathname === '/dashboard' && document.querySelectorAll('.layout-menu .menu-title').length === 7`)) === true,
    15000,
    "post-lab 登录成功进入 /dashboard 且侧栏 7 项",
  );
  check("post-lab 登录成功进入主布局，侧栏 7 项", true);

  // ---- 进入任务 68 详情 ----
  await cdp.send("Page.navigate", { url: `${WEB}/tasks/68` });
  await waitFor(
    async () =>
      (await cdp.eval(
        `location.pathname === '/tasks/68' && document.body.innerText.includes('TK-20261216-9002') && !!document.querySelector('textarea[placeholder^="现场情况说明"]')`,
      )) === true,
    15000,
    "任务 68 详情渲染出提交处置反馈区",
  );
  const before = await cdp.eval(`(() => {
    const panelTitles = Array.from(document.querySelectorAll('.panel-title')).map((e) => e.innerText.trim());
    const content = document.querySelector('textarea[placeholder^="现场情况说明"]');
    const result = document.querySelector('input[placeholder^="处置结果"]');
    return {
      panelTitles,
      hasFeedbackSection: panelTitles.includes('提交处置反馈'),
      hasContent: Boolean(content),
      hasResult: Boolean(result),
    };
  })()`);
  note("任务详情页反馈区", `\`${JSON.stringify(before)}\``);
  check(
    "任务 68 详情显示「提交处置反馈」区与现场情况/处置结果输入",
    before.hasFeedbackSection === true && before.hasContent === true && before.hasResult === true,
    `before=${JSON.stringify(before)}`,
  );

  // 填写处置结果，现场情况留空
  const fillResult = await cdp.eval(`(() => {
    const input = document.querySelector('input[placeholder^="处置结果"]');
    if (!input) return false;
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
    setter.call(input, '已现场处置');
    input.dispatchEvent(new Event('input', { bubbles: true }));
    return true;
  })()`);
  check("在「处置结果」输入「已现场处置」，现场情况留空", fillResult === true, `fillResult=${fillResult}`);

  const reqBefore = await cdp.eval(
    `window.__cgReqLog.filter((r) => r.method.toUpperCase() === 'POST' && r.url.includes('/tasks/68/feedback')).length`,
  );
  const clicked = await cdp.eval(`(() => {
    const section = Array.from(document.querySelectorAll('.panel')).find((p) => (p.querySelector('.panel-title') || {}).innerText === '提交处置反馈');
    if (!section) return false;
    const btn = Array.from(section.querySelectorAll('button')).find((b) => b.innerText.replace(/\\s+/g, '') === '提交反馈');
    if (!btn) return false;
    btn.click();
    return true;
  })()`);
  check("点击「提交反馈」按钮", clicked === true, `clicked=${clicked}`);

  await waitFor(
    async () =>
      (await cdp.eval(`Array.from(document.querySelectorAll('.el-message')).some((m) => m.innerText.includes('请填写现场情况说明'))`)) === true,
    6000,
    "出现提示「请填写现场情况说明」",
  );
  await sleep(600);
  const after = await cdp.eval(`(() => {
    const content = document.querySelector('textarea[placeholder^="现场情况说明"]');
    const result = document.querySelector('input[placeholder^="处置结果"]');
    return {
      messages: Array.from(document.querySelectorAll('.el-message')).map((m) => m.innerText.replace(/\\s+/g, ' ').trim()),
      contentValue: content ? content.value : null,
      resultValue: result ? result.value : null,
      feedbackPosts: window.__cgReqLog.filter((r) => r.method.toUpperCase() === 'POST' && r.url.includes('/tasks/68/feedback')).length,
      errors: window.__cgErrors,
    };
  })()`);
  note("点击提交后页面状态", `\`${JSON.stringify(after)}\``);
  check(
    "提示包含「请填写现场情况说明」",
    after.messages.some((m) => m.includes("请填写现场情况说明")),
    `messages=${JSON.stringify(after.messages)}`,
  );
  check(
    "未发出 POST /tasks/68/feedback 请求（0 次，提交前后均 0）",
    reqBefore === 0 && after.feedbackPosts === 0,
    `before=${reqBefore} after=${after.feedbackPosts}`,
  );
  check(
    "保留输入：处置结果仍为「已现场处置」，现场情况仍为空",
    after.resultValue === "已现场处置" && after.contentValue === "",
    `result=${JSON.stringify(after.resultValue)} content=${JSON.stringify(after.contentValue)}`,
  );
  check("无未捕获 JS 错误", Array.isArray(after.errors) && after.errors.length === 0, `errors=${JSON.stringify(after.errors)}`);

  const statsAfter = mysqlExec(
    "SELECT CONCAT((SELECT COUNT(*) FROM disposal_feedback),'|',(SELECT COUNT(*) FROM task_progress),'|',(SELECT COUNT(*) FROM system_log),'|',(SELECT status FROM disposal_task WHERE id=68));",
  );
  note("数据库核对", `- 基线：${statsBefore}\n- 执行后：${statsAfter}`);
  check("数据库反馈/进度/日志计数与任务 68 状态不变（仍 processing）", statsAfter === statsBefore, `before=${statsBefore} after=${statsAfter}`);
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
