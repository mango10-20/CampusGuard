// TC-01-06 连续失败锁定（UI 部分）：无头 Edge 走 5173 登录页，连续 5 次错误密码，
// 验证第 5 次显示锁定提示与剩余分钟/锁定时间、停留 /login、不写登录态。
// 断言来源：openspec/specs/web-login/spec.md「登录失败按错误码提示」「连续失败锁定提示」、
// docs/course/测试用例表.md TC-01-06。
//
// 运行：
//   node tests\ui\test_TC-01-06.mjs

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
const COMMAND = "node tests\\ui\\test_TC-01-06.mjs";
const USERNAME = "admin01";
const WRONG_PASSWORD = "Wrong@12345";

function nowStamp() {
  const d = new Date();
  const p = (n) => String(n).padStart(2, "0");
  return {
    ts: `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}_${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}`,
    text: `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`,
  };
}

const started = nowStamp();
const reportPath = path.join(REPORT_DIR, `run_TC-01-06_ui_${started.ts}.md`);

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
    `# TC-01-06 执行报告（UI） ${started.ts}`,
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

const port = 9733 + Math.floor(Math.random() * 200);
const profileDir = path.join(os.tmpdir(), `cg-ui-tc0106-${process.pid}-${Date.now()}`);
let edgeProc = null;
let cdp = null;

async function submitOnce() {
  const before = await cdp.eval(`window.__cgLoginCalls.length`);
  await cdp.eval(`(() => {
    const setVal = (sel, v) => {
      const el = document.querySelector(sel);
      if (!el) return false;
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
      setter.call(el, v);
      el.dispatchEvent(new Event('input', { bubbles: true }));
      return true;
    };
    const a = setVal('input[placeholder="请输入用户名"]', '${USERNAME}');
    const b = setVal('input[placeholder="请输入密码"]', '${WRONG_PASSWORD}');
    const btn = document.querySelector('button.login-button');
    if (!a || !b || !btn) return false;
    btn.click();
    return true;
  })()`);
  await waitFor(
    async () =>
      (await cdp.eval(
        `window.__cgLoginCalls.length > ${before} && window.__cgLoginCalls[${before}].status !== null`,
      )) === true,
    15000,
    `第 ${before + 1} 次登录请求完成`,
  );
  await sleep(350);
  return cdp.eval(`(() => {
    const call = window.__cgLoginCalls[${before}];
    const alertEl = document.querySelector('.login-alert');
    let parsed = null;
    try { parsed = JSON.parse(call.response || 'null'); } catch (e) {}
    return {
      httpStatus: call.status,
      code: parsed ? parsed.code : null,
      lockedUntil: parsed && parsed.data ? parsed.data.lockedUntil || null : null,
      path: location.pathname,
      alertText: alertEl ? (alertEl.textContent || '').trim() : '',
      errorTitle: document.querySelector('.login-alert .el-alert__title')?.textContent?.trim() || '',
      hasAuthKey: sessionStorage.getItem('campusguard_auth') !== null,
      loginFormPresent: !!document.querySelector('input[placeholder="请输入用户名"]') && !!document.querySelector('button.login-button')
    };
  })()`);
}

async function main() {
  note(
    "环境",
    `- 前端：${WEB}\n- Edge：${EDGE}\n- CDP 端口：${port}\n- 临时 profile：${profileDir}\n- 账号：${USERNAME}`,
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

  await cdp.send("Page.navigate", { url: `${WEB}/login` });
  await waitFor(
    async () =>
      (await cdp.eval(
        `document.readyState === 'complete' && !!document.querySelector('input[placeholder="请输入用户名"]') && !!document.querySelector('button.login-button')`,
      )) === true,
    15000,
    "登录页渲染出用户名输入框与登录按钮",
  );

  // 包装 XHR 统计 /auth/login 请求与响应，逐次确认提交完成
  await cdp.eval(`(() => {
    if (window.__cginstalled) return true;
    window.__cginstalled = true;
    window.__cgLoginCalls = [];
    const origOpen = XMLHttpRequest.prototype.open;
    const origSend = XMLHttpRequest.prototype.send;
    XMLHttpRequest.prototype.open = function (method, url) {
      this.__cgUrl = String(url || '');
      return origOpen.apply(this, arguments);
    };
    XMLHttpRequest.prototype.send = function (body) {
      if (this.__cgUrl.includes('/auth/login')) {
        const rec = { status: null, response: null };
        window.__cgLoginCalls.push(rec);
        this.addEventListener('loadend', () => {
          rec.status = this.status;
          try { rec.response = this.responseText; } catch (e) { rec.response = null; }
        });
      }
      return origSend.apply(this, arguments);
    };
    return true;
  })()`);

  // ---- 第 1~4 次错误密码 ----
  for (let i = 1; i <= 4; i += 1) {
    const st = await submitOnce();
    note(`第 ${i} 次提交后状态`, "```json\n" + JSON.stringify(st, null, 2) + "\n```");
    check(
      `第 ${i} 次错误密码请求返回 HTTP 401 / code=40101`,
      st.httpStatus === 401 && st.code === 40101,
      `httpStatus=${st.httpStatus} code=${st.code}`,
    );
    check(
      `第 ${i} 次错误密码后停留在 /login 且提示含「用户名或密码错误」、未写入登录态`,
      st.path === "/login" &&
        (st.alertText.includes("用户名或密码错误") || st.errorTitle.includes("用户名或密码错误")) &&
        st.hasAuthKey === false,
      `path=${st.path} alert=${st.alertText} hasAuthKey=${st.hasAuthKey}`,
    );
  }

  // ---- 第 5 次错误密码：触发锁定 ----
  const st5 = await submitOnce();
  note("第 5 次提交后状态", "```json\n" + JSON.stringify(st5, null, 2) + "\n```");
  check(
    "第 5 次错误密码请求返回 HTTP 423 / code=42301 / data 含 lockedUntil",
    st5.httpStatus === 423 && st5.code === 42301 && Boolean(st5.lockedUntil),
    `httpStatus=${st5.httpStatus} code=${st5.code} lockedUntil=${st5.lockedUntil}`,
  );
  check("第 5 次提交后 URL 仍为 /login", st5.path === "/login", `path=${st5.path}`);
  check(
    "页面 .login-alert 显示含「锁定」且含剩余分钟数或锁定时间的提示",
    (st5.alertText.includes("锁定") || st5.errorTitle.includes("锁定")) &&
      (/\d+\s*分钟/.test(st5.alertText) || st5.alertText.includes("锁定截止时间")),
    `alertText=${st5.alertText} errorTitle=${st5.errorTitle}`,
  );
  check(
    "sessionStorage.campusguard_auth 仍不存在（未写入登录态）",
    st5.hasAuthKey === false,
    `hasAuthKey=${st5.hasAuthKey}`,
  );
  check(
    "登录表单仍在页面上（未跳转 /dashboard）",
    st5.loginFormPresent === true,
    `loginFormPresent=${st5.loginFormPresent}`,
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
