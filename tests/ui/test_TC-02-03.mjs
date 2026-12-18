// TC-02-03 新密码长度边界（UI 部分）：新密码 7 位或 33 位被前端拦截，提示「新密码长度需为 8–32 个字符」且 0 请求。
// 断言来源：openspec/specs/web-password/spec.md「前端校验前置不误发请求 / 新密码长度非法被拦截」、
// docs/course/测试用例表.md TC-02-03。
//
// 运行：
//   node tests\ui\test_TC-02-03.mjs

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
const COMMAND = "node tests\\ui\\test_TC-02-03.mjs";
const OLD_PASSWORD = "Admin@123";
const SHORT_PWD = "Abc1234";
const LONG_PWD = "A".repeat(33);
const EXPECTED_MSG = "新密码长度需为 8–32 个字符";

function nowStamp() {
  const d = new Date();
  const p = (n) => String(n).padStart(2, "0");
  return {
    ts: `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}_${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}`,
    text: `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`,
  };
}

const started = nowStamp();
const reportPath = path.join(REPORT_DIR, `run_TC-02-03_ui_${started.ts}.md`);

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
    `# TC-02-03 执行报告（UI） ${started.ts}`,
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

function dbSnapshot() {
  const hash = mysqlExec("SELECT password_hash FROM user WHERE id=1;");
  const logLine = mysqlExec("SELECT COUNT(*), COALESCE(MAX(id),0) FROM system_log;");
  const [count, maxId] = logLine.split(/\s+/);
  return { hash, count: Number(count), maxId: Number(maxId) };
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
const profileDir = path.join(os.tmpdir(), `cg-ui-tc0203-${process.pid}-${Date.now()}`);
let edgeProc = null;
let cdp = null;

async function main() {
  note("环境", `- 前端：${WEB}\n- Edge：${EDGE}\n- CDP 端口：${port}\n- 临时 profile：${profileDir}`);
  if (!existsSync(EDGE)) {
    check("无头 Edge 可执行文件存在", false, `未找到 ${EDGE}`);
    return;
  }
  const dbBefore = dbSnapshot();
  note(
    "数据库基线",
    `- admin.password_hash 前缀：\`${dbBefore.hash.slice(0, 7)}\`\n- system_log 总数：${dbBefore.count}，最大 id：${dbBefore.maxId}`,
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
  await cdp.send("Network.enable");

  let pwdRequestCount = 0;
  cdp.on("Network.requestWillBeSent", (params) => {
    const req = params.request || {};
    if (
      String(req.url || "").includes("/api/v1/auth/password") &&
      String(req.method || "").toUpperCase() === "POST"
    ) {
      pwdRequestCount += 1;
    }
  });

  // ---- 登录 admin → /password ----
  await cdp.send("Page.navigate", { url: `${WEB}/login` });
  await waitFor(
    async () =>
      (await cdp.eval(
        `document.readyState === 'complete' && !!document.querySelector('input[placeholder="请输入用户名"]') && !!document.querySelector('button.login-button')`,
      )) === true,
    15000,
    "登录页渲染出用户名输入框与登录按钮",
  );
  const loggedIn = await cdp.eval(`(() => {
    const setVal = (sel, v) => {
      const el = document.querySelector(sel);
      if (!el) return false;
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
      setter.call(el, v);
      el.dispatchEvent(new Event('input', { bubbles: true }));
      return true;
    };
    const a = setVal('input[placeholder="请输入用户名"]', 'admin');
    const b = setVal('input[placeholder="请输入密码"]', ${JSON.stringify(OLD_PASSWORD)});
    const btn = document.querySelector('button.login-button');
    if (!a || !b || !btn) return false;
    btn.click();
    return true;
  })()`);
  if (!check("登录表单已填入 admin / Admin@123 并提交", loggedIn === true)) return;
  await waitFor(
    async () =>
      (await cdp.eval(
        `location.pathname === '/dashboard' && document.querySelectorAll('.layout-menu .menu-title').length > 0`,
      )) === true,
    15000,
    "admin 登录进入 /dashboard",
  );
  const clicked = await cdp.eval(`(() => {
    const btn = Array.from(document.querySelectorAll('.layout-header button')).find((b) => (b.textContent || '').includes('修改密码'));
    if (!btn) return false;
    btn.click();
    return true;
  })()`);
  if (!check("顶栏点击「修改密码」进入 /password", clicked === true)) return;
  await waitFor(
    async () =>
      (await cdp.eval(
        `location.pathname === '/password' && document.querySelectorAll('.password-page input[type="password"]').length === 3`,
      )) === true,
    10000,
    "进入 /password 并渲染三个掩码输入框",
  );

  // ---- ① 新密码 7 位 ----
  const submitShort = await cdp.eval(`(() => {
    const setVal = (sel, v) => {
      const el = document.querySelector(sel);
      if (!el) return false;
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
      setter.call(el, v);
      el.dispatchEvent(new Event('input', { bubbles: true }));
      return true;
    };
    const a = setVal('.password-page input[placeholder="请输入原密码"]', ${JSON.stringify(OLD_PASSWORD)});
    const b = setVal('.password-page input[placeholder="请输入 8–32 位新密码"]', ${JSON.stringify(SHORT_PWD)});
    const c = setVal('.password-page input[placeholder="请再次输入新密码"]', ${JSON.stringify(SHORT_PWD)});
    const btn = document.querySelector('.password-button');
    if (!a || !b || !c || !btn) return false;
    btn.click();
    return true;
  })()`);
  if (!check("① 已填原密码与 7 位新密码 Abc1234 并点击确认修改", submitShort === true)) return;

  await waitFor(
    async () =>
      (await cdp.eval(
        `Array.from(document.querySelectorAll('.password-page .el-form-item__error')).some((e) => (e.textContent || '').trim() === ${JSON.stringify(EXPECTED_MSG)})`,
      )) === true,
    8000,
    "新密码 7 位出现长度校验提示",
  );
  await sleep(400);

  const stateShort = await cdp.eval(`(() => {
    const items = Array.from(document.querySelectorAll('.password-page .el-form-item')).map((item) => ({
      label: (item.querySelector('.el-form-item__label')?.textContent || '').trim(),
      error: (item.querySelector('.el-form-item__error')?.textContent || '').trim(),
    }));
    let auth = null;
    try { auth = JSON.parse(sessionStorage.getItem('campusguard_auth') || 'null'); } catch (e) { auth = null; }
    return {
      path: location.pathname,
      search: location.search,
      items,
      hasAuth: Boolean(auth && typeof auth.token === 'string' && auth.token.length > 0),
    };
  })()`);
  note("① 7 位新密码提交后的页面状态", "```json\n" + JSON.stringify(stateShort, null, 2) + "\n```");
  const newItemShort = (stateShort.items || []).find((it) => it.label === "新密码") || {};
  check(
    "① 新密码项校验提示恰为「新密码长度需为 8–32 个字符」",
    newItemShort.error === EXPECTED_MSG,
    `newItem=${JSON.stringify(newItemShort)} items=${JSON.stringify(stateShort.items)}`,
  );
  check(
    "① /api/v1/auth/password 请求数为 0，URL 仍为 /password，登录态保留",
    pwdRequestCount === 0 && stateShort.path === "/password" && stateShort.hasAuth === true,
    `count=${pwdRequestCount} path=${stateShort.path} hasAuth=${stateShort.hasAuth}`,
  );

  // ---- ② 新密码 33 位 ----
  const submitLong = await cdp.eval(`(() => {
    const setVal = (sel, v) => {
      const el = document.querySelector(sel);
      if (!el) return false;
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
      setter.call(el, v);
      el.dispatchEvent(new Event('input', { bubbles: true }));
      return true;
    };
    const a = setVal('.password-page input[placeholder="请输入原密码"]', ${JSON.stringify(OLD_PASSWORD)});
    const b = setVal('.password-page input[placeholder="请输入 8–32 位新密码"]', ${JSON.stringify(LONG_PWD)});
    const c = setVal('.password-page input[placeholder="请再次输入新密码"]', ${JSON.stringify(LONG_PWD)});
    const btn = document.querySelector('.password-button');
    if (!a || !b || !c || !btn) return false;
    btn.click();
    return true;
  })()`);
  if (!check("② 已填 33 位新密码并点击确认修改", submitLong === true)) return;
  await sleep(600);

  const stateLong = await cdp.eval(`(() => {
    const items = Array.from(document.querySelectorAll('.password-page .el-form-item')).map((item) => ({
      label: (item.querySelector('.el-form-item__label')?.textContent || '').trim(),
      error: (item.querySelector('.el-form-item__error')?.textContent || '').trim(),
    }));
    let auth = null;
    try { auth = JSON.parse(sessionStorage.getItem('campusguard_auth') || 'null'); } catch (e) { auth = null; }
    return {
      path: location.pathname,
      search: location.search,
      items,
      hasAuth: Boolean(auth && typeof auth.token === 'string' && auth.token.length > 0),
    };
  })()`);
  note("② 33 位新密码提交后的页面状态", "```json\n" + JSON.stringify(stateLong, null, 2) + "\n```");
  const newItemLong = (stateLong.items || []).find((it) => it.label === "新密码") || {};
  check(
    "② 新密码项校验提示恰为「新密码长度需为 8–32 个字符」",
    newItemLong.error === EXPECTED_MSG,
    `newItem=${JSON.stringify(newItemLong)} items=${JSON.stringify(stateLong.items)}`,
  );
  check(
    "② /api/v1/auth/password 请求数仍为 0，URL 仍为 /password，登录态保留",
    pwdRequestCount === 0 && stateLong.path === "/password" && stateLong.hasAuth === true,
    `count=${pwdRequestCount} path=${stateLong.path} hasAuth=${stateLong.hasAuth}`,
  );

  const dbAfter = dbSnapshot();
  note(
    "数据库收尾核对",
    `- admin.password_hash 不变：${dbAfter.hash === dbBefore.hash}\n- system_log 总数/最大 id：${dbBefore.count}/${dbBefore.maxId} -> ${dbAfter.count}/${dbAfter.maxId}`,
  );
  check(
    "两轮提交前后 admin.password_hash 不变、system_log 总数与最大 id 不变",
    dbAfter.hash === dbBefore.hash &&
      dbAfter.count === dbBefore.count &&
      dbAfter.maxId === dbBefore.maxId,
    `hash_same=${dbAfter.hash === dbBefore.hash} count=${dbBefore.count}->${dbAfter.count} max=${dbBefore.maxId}->${dbAfter.maxId}`,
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
