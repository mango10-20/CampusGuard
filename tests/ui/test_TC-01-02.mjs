// TC-01-02 岗位账号登录（UI 部分）：无头 Edge 走 5173 登录页，验证跳转、登录态、
// 选人提示（不自动弹窗）与侧栏 7 项菜单。
// 断言来源：openspec/specs/web-login/spec.md「岗位账号登录后看到选人提示」、
// openspec/specs/web-shell/spec.md「安保人员看不到管理菜单」、
// docs/04 §1 needSelectStaff 仅用于动作按钮选人、docs/course/测试用例表.md TC-01-02
//（测试用例表「弹人员选择框」与 spec 冲突，以 spec 为准，断言不自动弹窗）。
//
// 运行：
//   node tests\ui\test_TC-01-02.mjs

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
const COMMAND = "node tests\\ui\\test_TC-01-02.mjs";
const MENU_KEYWORDS = [
  "概览",
  "事件列表",
  "任务中心",
  "历史事件",
  "统计报表",
  "责任区域",
  "摄像头管理",
];
const FORBIDDEN_KEYWORDS = ["账号管理", "人员档案", "检测规则配置", "系统日志"];

function nowStamp() {
  const d = new Date();
  const p = (n) => String(n).padStart(2, "0");
  return {
    ts: `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}_${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}`,
    text: `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`,
  };
}

const started = nowStamp();
const reportPath = path.join(REPORT_DIR, `run_TC-01-02_ui_${started.ts}.md`);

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
    `# TC-01-02 执行报告（UI） ${started.ts}`,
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

const port = 9533 + Math.floor(Math.random() * 200);
const profileDir = path.join(os.tmpdir(), `cg-ui-tc0102-${process.pid}-${Date.now()}`);
let edgeProc = null;
let cdp = null;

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

  // ---- 打开登录页 ----
  await cdp.send("Page.navigate", { url: `${WEB}/login` });
  await waitFor(
    async () =>
      (await cdp.eval(
        `document.readyState === 'complete' && !!document.querySelector('input[placeholder="请输入用户名"]') && !!document.querySelector('button.login-button')`,
      )) === true,
    15000,
    "登录页渲染出用户名输入框与登录按钮",
  );

  const loginForm = await cdp.eval(`(() => {
    const u = document.querySelector('input[placeholder="请输入用户名"]');
    const p = document.querySelector('input[placeholder="请输入密码"]');
    const b = document.querySelector('button.login-button');
    return {
      usernameInput: !!u,
      passwordInput: !!p,
      passwordType: p ? p.type : null,
      buttonText: b ? b.textContent.trim() : '',
      path: location.pathname
    };
  })()`);
  note("登录页状态", `\`${JSON.stringify(loginForm)}\``);
  check(
    "登录页显示用户名输入框、掩码密码输入框与登录按钮",
    loginForm.usernameInput === true &&
      loginForm.passwordInput === true &&
      loginForm.passwordType === "password" &&
      loginForm.buttonText.includes("登录") &&
      loginForm.path === "/login",
    JSON.stringify(loginForm),
  );

  // ---- 填写 post-lab / Post@123 并提交 ----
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
  if (!check("登录表单已填入 post-lab / Post@123 并点击登录", filled === true, `filled=${filled}`)) {
    return;
  }

  await waitFor(
    async () =>
      (await cdp.eval(
        `location.pathname === '/dashboard' && document.querySelectorAll('.layout-menu .menu-title').length > 0`,
      )) === true,
    15000,
    "登录成功跳转 /dashboard 并渲染侧栏菜单",
  );

  // 留出时间确认不会延迟自动弹出人员选择弹窗
  await sleep(1500);

  const state = await cdp.eval(`(() => {
    const menus = Array.from(document.querySelectorAll('.layout-menu .menu-title')).map((e) => e.textContent.trim());
    let auth = null;
    try { auth = JSON.parse(sessionStorage.getItem('campusguard_auth') || 'null'); } catch (e) { auth = null; }
    const visible = (el) => {
      const r = el.getBoundingClientRect();
      const st = getComputedStyle(el);
      return r.width > 0 && r.height > 0 && st.display !== 'none' && st.visibility !== 'hidden';
    };
    const dialogs = Array.from(document.querySelectorAll('.el-dialog')).filter(visible).map((e) => (e.textContent || '').trim().slice(0, 80));
    const overlays = Array.from(document.querySelectorAll('.el-overlay')).filter(visible).length;
    const staffTagEl = document.querySelector('.staff-tag');
    const staffAlertEl = document.querySelector('.staff-alert');
    const bodyText = document.body ? document.body.innerText : '';
    const user = auth && auth.user ? auth.user : {};
    return {
      path: location.pathname,
      menus,
      hasToken: Boolean(auth && typeof auth.token === 'string' && auth.token.length > 0),
      hasUser: Boolean(auth && auth.user && auth.user.username),
      authUsername: user.username ?? null,
      authAccountType: user.accountType ?? null,
      authNeedSelectStaff: user.needSelectStaff ?? null,
      authStaffId: user.staffId === undefined ? 'MISSING' : user.staffId,
      authAreaId: user.areaId ?? null,
      staffTagText: staffTagEl ? staffTagEl.textContent.trim() : '',
      staffAlertText: staffAlertEl ? staffAlertEl.textContent.trim() : '',
      visibleDialogs: dialogs,
      visibleOverlayCount: overlays,
      staffDialogBodyCount: document.querySelectorAll('.staff-dialog-body').length,
      staffListCount: document.querySelectorAll('.staff-list').length,
      bodyHasArea: bodyText.includes('实验楼'),
      userName: (document.querySelector('.user-name')?.textContent || '').trim(),
      userSub: (document.querySelector('.user-sub')?.textContent || '').trim()
    };
  })()`);
  note("登录后页面状态", "```json\n" + JSON.stringify(state, null, 2) + "\n```");

  check("登录后页面跳转到 /dashboard", state.path === "/dashboard", `path=${state.path}`);
  check(
    "sessionStorage.campusguard_auth 含非空 token 与 post-lab 用户信息（post / needSelectStaff / staffId=null / areaId=2）",
    state.hasToken === true &&
      state.hasUser === true &&
      state.authUsername === "post-lab" &&
      state.authAccountType === "post" &&
      state.authNeedSelectStaff === true &&
      state.authStaffId === null &&
      state.authAreaId === 2,
    `hasToken=${state.hasToken} hasUser=${state.hasUser} username=${state.authUsername} accountType=${state.authAccountType} needSelectStaff=${state.authNeedSelectStaff} staffId=${JSON.stringify(state.authStaffId)} areaId=${state.authAreaId}`,
  );
  check(
    "界面显示含「选择值守人」的岗位账号提示",
    state.staffTagText.includes("选择值守人") || state.staffAlertText.includes("选择值守人"),
    `staffTag=${state.staffTagText} staffAlert=${state.staffAlertText}`,
  );
  check(
    "界面显示岗位账号所属区域名「实验楼」",
    state.staffTagText.includes("实验楼") || state.staffAlertText.includes("实验楼") || state.bodyHasArea === true,
    `staffTag=${state.staffTagText} bodyHasArea=${state.bodyHasArea}`,
  );
  check(
    "没有自动弹出人员选择弹窗（无可见 .el-dialog / .el-overlay，无选人列表）",
    Array.isArray(state.visibleDialogs) &&
      state.visibleDialogs.length === 0 &&
      state.visibleOverlayCount === 0 &&
      state.staffDialogBodyCount === 0 &&
      state.staffListCount === 0,
    `visibleDialogs=${JSON.stringify(state.visibleDialogs)} overlays=${state.visibleOverlayCount} staffDialogBody=${state.staffDialogBodyCount} staffList=${state.staffListCount}`,
  );
  check(
    "顶栏显示「实验楼保安亭」与含「安保人员」的角色文本",
    state.userName.includes("实验楼保安亭") && state.userSub.includes("安保人员"),
    `userName=${state.userName} userSub=${state.userSub}`,
  );
  check(
    "侧栏菜单项数量 == 7",
    Array.isArray(state.menus) && state.menus.length === 7,
    `count=${state.menus ? state.menus.length : "null"} menus=${JSON.stringify(state.menus)}`,
  );
  const keywordDetail = MENU_KEYWORDS.map((kw) => {
    const matched = (state.menus || []).filter((t) => t.includes(kw));
    return `${kw}:${matched.length}${matched.length === 1 ? "" : JSON.stringify(matched)}`;
  }).join("; ");
  check(
    "侧栏菜单覆盖 7 个关键词且各恰好 1 项",
    MENU_KEYWORDS.every((kw) => (state.menus || []).filter((t) => t.includes(kw)).length === 1),
    keywordDetail,
  );
  const forbiddenDetail = FORBIDDEN_KEYWORDS.map((kw) => {
    const matched = (state.menus || []).filter((t) => t.includes(kw));
    return `${kw}:${matched.length}`;
  }).join("; ");
  check(
    "侧栏不含账号管理、人员档案、检测规则配置、系统日志",
    FORBIDDEN_KEYWORDS.every((kw) => (state.menus || []).filter((t) => t.includes(kw)).length === 0),
    forbiddenDetail,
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
