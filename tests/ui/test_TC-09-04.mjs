// TC-09-04 不可派发提示（UI 部分）：停用区域 2 岗位账号后 /areas 区域 2 行标红并显示红色「不可派发」标签，
// 其余区域仍显示「可派发」，恢复后重新可派发。
// 断言来源：openspec/specs/web-camera-config/spec.md「责任区域管理页 / 不可派发区域标红」、
// openspec/specs/camera-config/spec.md「区域不可派发时 assignable 为 false」、
// docs/course/测试用例表.md TC-09-04。
//
// 运行：
//   node tests\ui\test_TC-09-04.mjs

import { spawn, execFileSync } from "node:child_process";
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
const MYSQL = process.env.CG_MYSQL || "D:/software/mysql-8.0.45-winx64/bin/mysql.exe";
const COMMAND = "node tests\\ui\\test_TC-09-04.mjs";

function nowStamp() {
  const d = new Date();
  const p = (n) => String(n).padStart(2, "0");
  return {
    ts: `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}_${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}`,
    text: `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`,
  };
}

const started = nowStamp();
const reportPath = path.join(REPORT_DIR, `run_TC-09-04_ui_${started.ts}.md`);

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
    `# TC-09-04 执行报告（UI） ${started.ts}`,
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
const profileDir = path.join(os.tmpdir(), `cg-ui-tc0904-${process.pid}-${Date.now()}`);
let edgeProc = null;
let cdp = null;
let adminToken = "";
let postLabDisabled = false;
let logMaxBefore = 0;
let logCountBefore = 0;

async function loginAdmin() {
  await cdp.send("Page.navigate", { url: `${WEB}/login` });
  await waitFor(
    async () =>
      (await cdp.eval(
        `document.readyState === 'complete' && !!document.querySelector('input[placeholder="请输入用户名"]') && !!document.querySelector('button.login-button')`,
      )) === true,
    15000,
    "登录页渲染出用户名输入框与登录按钮",
  );
  await cdp.eval(`(() => {
    const setVal = (sel, v) => {
      const el = document.querySelector(sel);
      if (!el) return false;
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
      setter.call(el, v);
      el.dispatchEvent(new Event('input', { bubbles: true }));
      return true;
    };
    setVal('input[placeholder="请输入用户名"]', 'admin');
    setVal('input[placeholder="请输入密码"]', 'Admin@123');
    document.querySelector('button.login-button')?.click();
    return true;
  })()`);
  await waitFor(
    async () => (await cdp.eval(`location.pathname === '/dashboard'`)) === true,
    15000,
    "admin 登录后跳转 /dashboard",
  );
}

async function gotoAreas() {
  await cdp.send("Page.navigate", { url: `${WEB}/areas` });
  await waitFor(async () => {
    const v = await cdp.eval(`(() => {
      if (location.pathname !== '/areas') return null;
      const trs = Array.from(document.querySelectorAll('.el-table__body tbody tr'));
      if (trs.length !== 6) return null;
      const rows = trs.map((tr) => {
        const tds = Array.from(tr.querySelectorAll('td'));
        const tag = tr.querySelector('td:nth-child(8) .el-tag');
        const style = tag ? window.getComputedStyle(tag) : null;
        return {
          className: tr.className,
          name: (tds[1]?.textContent || '').trim(),
          post: (tds[4]?.textContent || '').trim(),
          staffCount: (tds[5]?.textContent || '').trim(),
          cameraCount: (tds[6]?.textContent || '').trim(),
          tagText: (tag?.textContent || '').trim(),
          tagClass: tag?.className || '',
          tagColor: style ? style.color : '',
        };
      });
      return {
        path: location.pathname,
        sub: (document.querySelector('.page-sub')?.textContent || '').trim(),
        rows,
      };
    })()`);
    return v || false;
  }, 15000, "/areas 表格渲染 6 行");
  await sleep(400);
  return cdp.eval(`(() => {
    const trs = Array.from(document.querySelectorAll('.el-table__body tbody tr'));
    const rows = trs.map((tr) => {
      const tds = Array.from(tr.querySelectorAll('td'));
      const tag = tr.querySelector('td:nth-child(8) .el-tag');
      const style = tag ? window.getComputedStyle(tag) : null;
      return {
        className: tr.className,
        name: (tds[1]?.textContent || '').trim(),
        post: (tds[4]?.textContent || '').trim(),
        staffCount: (tds[5]?.textContent || '').trim(),
        cameraCount: (tds[6]?.textContent || '').trim(),
        tagText: (tag?.textContent || '').trim(),
        tagClass: tag?.className || '',
        tagColor: style ? style.color : '',
      };
    });
    return {
      path: location.pathname,
      sub: (document.querySelector('.page-sub')?.textContent || '').trim(),
      rows,
    };
  })()`);
}

async function main() {
  note(
    "环境",
    `- 前端：${WEB}\n- 后端：${API}\n- Edge：${EDGE}\n- CDP 端口：${port}\n- 临时 profile：${profileDir}`,
  );
  if (!existsSync(EDGE)) {
    check("无头 Edge 可执行文件存在", false, `未找到 ${EDGE}`);
    return;
  }

  const logStat = mysqlExec("SELECT COUNT(*), COALESCE(MAX(id),0) FROM system_log;");
  [logCountBefore, logMaxBefore] = logStat.split(/\s+/).map(Number);

  const adminLogin = await apiJson(`${API}/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username: "admin", password: "Admin@123" }),
  });
  adminToken = (adminLogin.json?.data || {}).token || "";
  note(
    "准备：admin 登录",
    `- 响应 HTTP ${adminLogin.status} / token 非空=${Boolean(adminToken)}\n- system_log 基线：count=${logCountBefore} max=${logMaxBefore}`,
  );
  if (!check("admin 登录成功并取得 token", adminLogin.status === 200 && adminToken.length > 0)) {
    return;
  }

  const baselineAreas = await apiJson(`${API}/areas`, {
    headers: { Authorization: `Bearer ${adminToken}` },
  });
  const baselineItems = baselineAreas.json?.data || [];
  note(
    "准备：基线 GET /api/v1/areas",
    `- HTTP ${baselineAreas.status} / code=${baselineAreas.json?.code}\n- assignable 列表：${JSON.stringify(
      baselineItems.map((a) => ({ id: a.id, name: a.name, assignable: a.assignable })),
    )}`,
  );
  if (
    !check(
      "基线 6 个区域均 assignable=true",
      baselineAreas.status === 200 &&
        baselineItems.length === 6 &&
        baselineItems.every((a) => a.assignable === true),
      `status=${baselineAreas.status} items=${JSON.stringify(baselineItems).slice(0, 500)}`,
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

  // 捕获 /api/v1/areas 响应
  const pendingArea = {};
  const areaResponses = [];
  cdp.on("Network.responseReceived", (p) => {
    if (p.response && p.response.url.includes("/api/v1/areas")) {
      pendingArea[p.requestId] = { status: p.response.status, url: p.response.url };
    }
  });
  cdp.on("Network.loadingFinished", ({ requestId }) => {
    const meta = pendingArea[requestId];
    if (!meta) return;
    delete pendingArea[requestId];
    cdp
      .send("Network.getResponseBody", { requestId })
      .then((res) => {
        try {
          areaResponses.push({ ...meta, json: JSON.parse(res.body) });
        } catch (e) {
          areaResponses.push({ ...meta, json: null });
        }
      })
      .catch(() => {});
  });

  await loginAdmin();
  const baseState = await gotoAreas();
  note("① 基线 /areas 页面状态", "```json\n" + JSON.stringify(baseState, null, 2) + "\n```");
  check(
    "① 基线：/areas 显示 6 行且派发状态均为「可派发」",
    baseState.path === "/areas" &&
      baseState.rows.length === 6 &&
      baseState.rows.every((r) => r.tagText === "可派发"),
    `rows=${JSON.stringify(baseState.rows.map((r) => [r.name, r.tagText]))}`,
  );
  check(
    "① 基线：无「不可派发」标签、无行带 row-unassignable 类，页面副标题含「不可自动派发」",
    baseState.rows.every((r) => r.tagText !== "不可派发" && !r.className.includes("row-unassignable")) &&
      baseState.sub.includes("不可自动派发"),
    `sub=${baseState.sub} classes=${JSON.stringify(baseState.rows.map((r) => r.className))}`,
  );
  await waitFor(() => areaResponses.length >= 1, 5000, "捕获到 GET /api/v1/areas 响应");
  const baseResp = areaResponses[areaResponses.length - 1];
  check(
    "① 捕获 GET /api/v1/areas 响应：HTTP 200 / code=0 / 6 项均 assignable=true",
    baseResp.status === 200 &&
      baseResp.json?.code === 0 &&
      (baseResp.json?.data || []).length === 6 &&
      (baseResp.json?.data || []).every((a) => a.assignable === true),
    `status=${baseResp.status} json=${JSON.stringify(baseResp.json).slice(0, 400)}`,
  );

  // ---- ② 停用 post-lab（user id=3）后刷新 ----
  const disableResp = await apiJson(`${API}/users/3/status`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${adminToken}` },
    body: JSON.stringify({ status: 0 }),
  });
  if (disableResp.status === 200 && disableResp.json?.code === 0) postLabDisabled = true;
  note(
    "准备：临时停用 post-lab",
    `- PATCH /api/v1/users/3/status body={"status":0} → HTTP ${disableResp.status}\n\`\`\`json\n${JSON.stringify(disableResp.json, null, 2)}\n\`\`\``,
  );
  if (
    !check(
      "临时停用 post-lab 成功（HTTP 200 / code=0 / data.status=0）",
      disableResp.status === 200 &&
        disableResp.json?.code === 0 &&
        disableResp.json?.data?.status === 0,
      `status=${disableResp.status} body=${JSON.stringify(disableResp.json).slice(0, 400)}`,
    )
  ) {
    return;
  }

  const areasAfterDisable = await apiJson(`${API}/areas`, {
    headers: { Authorization: `Bearer ${adminToken}` },
  });
  const area2Disabled = (areasAfterDisable.json?.data || []).find((a) => a.id === 2);
  note(
    "② 停用后 GET /api/v1/areas 区域 2",
    `- \`${JSON.stringify(area2Disabled)}\``,
  );
  check(
    "② API：区域 2 assignable=false、postAccountId=null、postAccountName=null、cameraCount=1",
    areasAfterDisable.status === 200 &&
      area2Disabled &&
      area2Disabled.assignable === false &&
      area2Disabled.postAccountId === null &&
      area2Disabled.postAccountName === null &&
      area2Disabled.cameraCount === 1,
    `area2=${JSON.stringify(area2Disabled)}`,
  );

  const respCountBeforeReload = areaResponses.length;
  const disabledState = await gotoAreas();
  await waitFor(
    () => areaResponses.length > respCountBeforeReload,
    5000,
    "刷新后捕获新的 GET /api/v1/areas 响应",
  );
  await waitFor(
    async () => {
      const s = await cdp.eval(
        `(() => {
          const tr = Array.from(document.querySelectorAll('.el-table__body tbody tr')).find((row) => (row.querySelector('td:nth-child(2)')?.textContent || '').trim() === '实验楼');
          const tag = tr ? tr.querySelector('td:nth-child(8) .el-tag') : null;
          return tag ? (tag.textContent || '').trim() === '不可派发' : false;
        })()`,
      );
      return s === true;
    },
    8000,
    "刷新后区域 2 行显示「不可派发」",
  );
  const disabledFinal = await gotoAreas();
  note("② 停用后 /areas 页面状态", "```json\n" + JSON.stringify(disabledFinal, null, 2) + "\n```");
  const rowLab = disabledFinal.rows.find((r) => r.name === "实验楼") || {};
  const respAfterDisable = areaResponses[areaResponses.length - 1];
  check(
    "② 捕获刷新后的 GET /api/v1/areas 响应：区域 2 assignable=false、postAccountId=null、postAccountName=null、cameraCount=1",
    respAfterDisable.status === 200 &&
      (() => {
        const a2 = (respAfterDisable.json?.data || []).find((a) => a.id === 2);
        return (
          a2 &&
          a2.assignable === false &&
          a2.postAccountId === null &&
          a2.postAccountName === null &&
          a2.cameraCount === 1
        );
      })(),
    `json=${JSON.stringify(respAfterDisable.json).slice(0, 500)}`,
  );
  check(
    "② 区域 2 行 tr 的 class 含 row-unassignable，派发状态标签文本为「不可派发」且 class 含 el-tag--danger",
    String(rowLab.className || "").includes("row-unassignable") &&
      rowLab.tagText === "不可派发" &&
      String(rowLab.tagClass || "").includes("el-tag--danger"),
    `rowLab=${JSON.stringify(rowLab)}`,
  );
  const colorMatch = /rgb\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)/.exec(String(rowLab.tagColor || ""));
  const isRedTag =
    Boolean(colorMatch) &&
    Number(colorMatch[1]) >= 150 &&
    Number(colorMatch[1]) > Number(colorMatch[2]) &&
    Number(colorMatch[1]) > Number(colorMatch[3]);
  check(
    "② 区域 2 行标签文字为红色样式（computed color 为 rgb 红色系）且岗位账号列显示「未配置」",
    isRedTag && rowLab.post === "未配置",
    `color=${rowLab.tagColor} post=${rowLab.post}`,
  );
  const othersDisabled = disabledFinal.rows.filter((r) => r.name !== "实验楼");
  check(
    "② 其余 5 行仍显示「可派发」且不含 row-unassignable",
    othersDisabled.length === 5 &&
      othersDisabled.every((r) => r.tagText === "可派发" && !r.className.includes("row-unassignable")),
    `others=${JSON.stringify(othersDisabled.map((r) => [r.name, r.tagText, r.className]))}`,
  );

  // ---- ③ 恢复 post-lab 后刷新 ----
  const enableResp = await apiJson(`${API}/users/3/status`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${adminToken}` },
    body: JSON.stringify({ status: 1 }),
  });
  if (enableResp.status === 200 && enableResp.json?.code === 0) postLabDisabled = false;
  note(
    "准备：恢复 post-lab 启用",
    `- PATCH /api/v1/users/3/status body={"status":1} → HTTP ${enableResp.status}\n\`\`\`json\n${JSON.stringify(enableResp.json, null, 2)}\n\`\`\``,
  );
  check(
    "恢复 post-lab 成功（HTTP 200 / code=0 / data.status=1）",
    enableResp.status === 200 &&
      enableResp.json?.code === 0 &&
      enableResp.json?.data?.status === 1,
    `status=${enableResp.status} body=${JSON.stringify(enableResp.json).slice(0, 300)}`,
  );

  const areasAfterEnable = await apiJson(`${API}/areas`, {
    headers: { Authorization: `Bearer ${adminToken}` },
  });
  const area2Enabled = (areasAfterEnable.json?.data || []).find((a) => a.id === 2);
  note(
    "③ 恢复后 GET /api/v1/areas 区域 2",
    `- \`${JSON.stringify(area2Enabled)}\``,
  );
  check(
    "③ API：区域 2 assignable=true、postAccountName='实验楼保安亭'",
    areasAfterEnable.status === 200 &&
      area2Enabled &&
      area2Enabled.assignable === true &&
      area2Enabled.postAccountName === "实验楼保安亭",
    `area2=${JSON.stringify(area2Enabled)}`,
  );

  const respCountBeforeRestore = areaResponses.length;
  await gotoAreas();
  await waitFor(
    () => areaResponses.length > respCountBeforeRestore,
    5000,
    "恢复后刷新捕获新的 GET /api/v1/areas 响应",
  );
  await waitFor(
    async () => {
      const s = await cdp.eval(
        `(() => {
          const tr = Array.from(document.querySelectorAll('.el-table__body tbody tr')).find((row) => (row.querySelector('td:nth-child(2)')?.textContent || '').trim() === '实验楼');
          const tag = tr ? tr.querySelector('td:nth-child(8) .el-tag') : null;
          return tag ? (tag.textContent || '').trim() === '可派发' && !tr.className.includes('row-unassignable') : false;
        })()`,
      );
      return s === true;
    },
    8000,
    "恢复后区域 2 行重新显示「可派发」且去掉 row-unassignable",
  );
  const enabledFinal = await gotoAreas();
  note("③ 恢复后 /areas 页面状态", "```json\n" + JSON.stringify(enabledFinal, null, 2) + "\n```");
  const rowLabRestored = enabledFinal.rows.find((r) => r.name === "实验楼") || {};
  check(
    "③ 区域 2 行恢复显示「可派发」且不含 row-unassignable",
    rowLabRestored.tagText === "可派发" &&
      !String(rowLabRestored.className || "").includes("row-unassignable"),
    `rowLabRestored=${JSON.stringify(rowLabRestored)}`,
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
  await sleep(300);
  try {
    rmSync(profileDir, { recursive: true, force: true });
  } catch (e) {
    // 临时 profile 清理失败不影响结果
  }
  if (postLabDisabled && adminToken) {
    try {
      await apiJson(`${API}/users/3/status`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${adminToken}` },
        body: JSON.stringify({ status: 1 }),
      });
    } catch (e) {
      // ignore
    }
  }
  try {
    mysqlExec(
      `DELETE FROM system_log WHERE id > ${Number(logMaxBefore || 0)} AND action='user.status' AND target_id='3';`,
    );
    const stat = mysqlExec("SELECT COUNT(*), COALESCE(MAX(id),0) FROM system_log;");
    const [cnt] = stat.split(/\s+/).map(Number);
    note(
      "清理：删除本次 user.status 日志并恢复 post-lab 启用",
      `- post-lab status：1\n- system_log 总数：${logCountBefore} -> ${cnt}`,
    );
    check(
      "清理：post-lab 已恢复启用，system_log 总数恢复执行前",
      cnt === logCountBefore,
      `count=${logCountBefore}->${cnt}`,
    );
  } catch (e) {
    check("清理：日志清理与计数恢复", false, String(e));
  }
  writeReport();
  console.log(`REPORT=${reportPath}`);
  process.exit(failed > 0 ? 1 : 0);
}
