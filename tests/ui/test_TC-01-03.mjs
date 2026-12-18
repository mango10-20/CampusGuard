// TC-01-03 查看账号登录（UI 部分）：用临时 viewer 个人账号登录 5173，验证侧栏恰 4 项菜单且无管理类入口。
// 断言来源：openspec/specs/web-shell/spec.md「仅查看权限的账号菜单最少」、
// openspec/specs/web-account-management/spec.md「账号与人员页权限边界」、
// docs/course/测试用例表.md TC-01-03。
//
// 运行：
//   node tests\ui\test_TC-01-03.mjs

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
const COMMAND = "node tests\\ui\\test_TC-01-03.mjs";
const VIEWER_PASSWORD = "Viewer@1234";
const EXPECTED_MENUS = ["安全态势概览", "事件列表", "历史事件查询", "统计报表"];
const FORBIDDEN_MENUS = [
  "任务中心",
  "账号管理",
  "责任区域管理",
  "人员档案",
  "摄像头管理",
  "检测规则配置",
  "系统日志",
];

function nowStamp() {
  const d = new Date();
  const p = (n) => String(n).padStart(2, "0");
  return {
    ts: `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}_${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}`,
    text: `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`,
  };
}

const started = nowStamp();
const reportPath = path.join(REPORT_DIR, `run_TC-01-03_ui_${started.ts}.md`);
const VIEWER_USERNAME = `viewer_tc0103_ui_${started.ts}`;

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
    `# TC-01-03 执行报告（UI） ${started.ts}`,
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
const profileDir = path.join(os.tmpdir(), `cg-ui-tc0103-${process.pid}-${Date.now()}`);
let edgeProc = null;
let cdp = null;
let adminToken = "";
let viewerId = null;

async function main() {
  note(
    "环境",
    `- 前端：${WEB}\n- 后端：${API}\n- Edge：${EDGE}\n- CDP 端口：${port}\n- 临时 profile：${profileDir}\n- 临时 viewer 账号：${VIEWER_USERNAME}`,
  );
  if (!existsSync(EDGE)) {
    check("无头 Edge 可执行文件存在", false, `未找到 ${EDGE}`);
    return;
  }

  // ---- 准备：admin 登录并创建临时 viewer 账号 ----
  const adminLogin = await apiJson(`${API}/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username: "admin", password: "Admin@123" }),
  });
  adminToken = (adminLogin.json?.data || {}).token || "";
  note(
    "准备：admin 登录",
    `- 响应 HTTP ${adminLogin.status}\n\`\`\`json\n${JSON.stringify(adminLogin.json, null, 2)}\n\`\`\``,
  );
  if (!check("admin 登录成功并取得 token", adminLogin.status === 200 && adminToken.length > 0)) {
    return;
  }
  const createResp = await apiJson(`${API}/users`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${adminToken}` },
    body: JSON.stringify({
      username: VIEWER_USERNAME,
      realName: "普通查看",
      accountType: "personal",
      staffId: 1,
      roleIds: [3],
      password: VIEWER_PASSWORD,
    }),
  });
  viewerId = createResp.json?.data?.id ?? null;
  note(
    "准备：创建临时 viewer 账号",
    `- 响应 HTTP ${createResp.status}\n\`\`\`json\n${JSON.stringify(createResp.json, null, 2)}\n\`\`\``,
  );
  if (
    !check(
      "创建临时 viewer 账号成功（roles=['viewer']、staffId=1）",
      createResp.status === 200 &&
        createResp.json?.code === 0 &&
        Number.isInteger(viewerId) &&
        JSON.stringify(createResp.json?.data?.roles) === JSON.stringify(["viewer"]),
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

  // ---- 打开登录页并用临时 viewer 登录 ----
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
    const a = setVal('input[placeholder="请输入用户名"]', ${JSON.stringify(VIEWER_USERNAME)});
    const b = setVal('input[placeholder="请输入密码"]', ${JSON.stringify(VIEWER_PASSWORD)});
    const btn = document.querySelector('button.login-button');
    if (!a || !b || !btn) return false;
    btn.click();
    return true;
  })()`);
  if (!check("登录表单已填入临时 viewer 账号并点击登录", filled === true, `filled=${filled}`)) {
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

  const state = await cdp.eval(`(() => {
    const menus = Array.from(document.querySelectorAll('.layout-menu .menu-title')).map((e) => e.textContent.trim());
    let auth = null;
    try { auth = JSON.parse(sessionStorage.getItem('campusguard_auth') || 'null'); } catch (e) { auth = null; }
    const visibleDialog = Array.from(document.querySelectorAll('.el-dialog, .el-message-box')).some((el) => {
      const style = window.getComputedStyle(el);
      return style.display !== 'none' && style.visibility !== 'hidden' && el.getBoundingClientRect().width > 0;
    });
    return {
      path: location.pathname,
      menus,
      hasToken: Boolean(auth && typeof auth.token === 'string' && auth.token.length > 0),
      authUsername: auth && auth.user ? auth.user.username : null,
      userName: (document.querySelector('.user-name')?.textContent || '').trim(),
      userSub: (document.querySelector('.user-sub')?.textContent || '').trim(),
      visibleDialog,
    };
  })()`);
  note("登录后页面状态", "```json\n" + JSON.stringify(state, null, 2) + "\n```");

  check("登录后页面跳转到 /dashboard", state.path === "/dashboard", `path=${state.path}`);
  check(
    "sessionStorage.campusguard_auth 含非空 token 且 user.username 为临时 viewer 账号",
    state.hasToken === true && state.authUsername === VIEWER_USERNAME,
    `hasToken=${state.hasToken} username=${state.authUsername}`,
  );
  check(
    "侧栏菜单恰 4 项且按顺序为 [安全态势概览, 事件列表, 历史事件查询, 统计报表]",
    Array.isArray(state.menus) &&
      state.menus.length === 4 &&
      EXPECTED_MENUS.every((m, i) => state.menus[i] === m),
    `menus=${JSON.stringify(state.menus)}`,
  );
  const forbiddenFound = FORBIDDEN_MENUS.filter((kw) =>
    (state.menus || []).some((t) => t.includes(kw)),
  );
  check(
    "侧栏不含管理类入口（任务中心/账号管理/责任区域/人员档案/摄像头管理/检测规则配置/系统日志）",
    forbiddenFound.length === 0,
    `found=${JSON.stringify(forbiddenFound)} menus=${JSON.stringify(state.menus)}`,
  );
  check(
    "顶栏显示姓名「普通查看」与含「普通查看」的角色文本",
    state.userName.includes("普通查看") && state.userSub.includes("普通查看"),
    `userName=${state.userName} userSub=${state.userSub}`,
  );
  check(
    "登录后不自动弹出选人弹窗",
    state.visibleDialog === false,
    `visibleDialog=${state.visibleDialog}`,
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
  // 清理临时 viewer 账号（DELETE 逻辑删除；非删除账号数恢复 8）
  if (viewerId && adminToken) {
    try {
      const del = await apiJson(`${API}/users/${viewerId}`, {
        method: "DELETE",
        headers: { Authorization: `Bearer ${adminToken}` },
      });
      note(
        "清理：DELETE 临时 viewer 账号",
        `- 请求：DELETE ${API}/users/${viewerId}\n- 响应 HTTP ${del.status}\n\`\`\`json\n${JSON.stringify(del.json, null, 2)}\n\`\`\``,
      );
      check(
        "清理：DELETE 临时 viewer 账号返回 HTTP 200 / code=0",
        del.status === 200 && del.json?.code === 0,
        `status=${del.status} body=${JSON.stringify(del.json).slice(0, 300)}`,
      );
    } catch (e) {
      check("清理：DELETE 临时 viewer 账号未抛异常", false, String(e));
    }
  }
  writeReport();
  console.log(`REPORT=${reportPath}`);
  process.exit(failed > 0 ? 1 : 0);
}
