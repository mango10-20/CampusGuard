// TC-03-03 岗位账号区域边界（UI 部分）：无头 Edge 走 5173，以岗位账号 post-lab 登录，
// 点击侧栏「事件列表」，验证默认仅展示实验楼（区域 2）事件、状态=全部后仍仅限本区域、
// 用其他区域事件编号/摄像头名作为关键字查询得到空结果。
// 断言来源：openspec/specs/event-review/spec.md「岗位账号只看到本区域事件」、
// openspec/specs/web-events/spec.md「事件列表页」、docs/course/测试用例表.md TC-03-03、
// tests/CASES.md TC-03-03。
//
// 运行：
//   node tests\ui\test_TC-03-03.mjs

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
const COMMAND = "node tests\\ui\\test_TC-03-03.mjs";

const EXPECTED_DEFAULT_NOS = ["AL-20261216-9002", "AL-20261216-9004"];
const EXPECTED_ALL_NOS = [
  "AL-20261216-9002",
  "AL-20261216-9102",
  "AL-20261216-9004",
  "AL-20261216-9201",
];
const AREA2_CAMERA = "实验楼 B204 化学实验室";
const OTHER_AREA_CAMERAS = ["第三教学楼", "学生宿舍", "校门", "地下车库", "图书馆"];
const OTHER_AREA_NOS = [
  "9001",
  "9003",
  "9005",
  "9006",
  "9007",
  "9101",
  "9103",
  "9104",
  "9202",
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
const reportPath = path.join(REPORT_DIR, `run_TC-03-03_ui_${started.ts}.md`);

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
    `# TC-03-03 执行报告（UI） ${started.ts}`,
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

const port = 9333 + Math.floor(Math.random() * 200);
const profileDir = path.join(os.tmpdir(), `cg-ui-tc0303-${process.pid}-${Date.now()}`);
let edgeProc = null;
let cdp = null;
const eventRequests = [];

function recordEventRequest(request) {
  if (!request || !request.url) return;
  try {
    const u = new URL(request.url);
    if (u.pathname === "/api/v1/events") {
      eventRequests.push({ url: request.url, method: request.method, at: Date.now() });
    }
  } catch (e) {
    // 忽略非法 URL
  }
}

async function readTable() {
  return cdp.eval(`(() => {
    const headers = Array.from(
      document.querySelectorAll('.events-table .el-table__header-wrapper th .cell')
    ).map((e) => e.textContent.trim());
    const bodyRows = Array.from(
      document.querySelectorAll('.events-table .el-table__body tbody tr')
    ).map((tr) => Array.from(tr.querySelectorAll('td .cell')).map((td) => td.textContent.trim()));
    const bodyText = document.body.innerText || '';
    return {
      headers,
      rows: bodyRows,
      bodyText,
      path: location.pathname,
      menuCount: document.querySelectorAll('.layout-menu .menu-title').length,
    };
  })()`);
}

async function clickSelectAndPick(labelText, optionLabel) {
  const opened = await cdp.eval(`(() => {
    const items = Array.from(document.querySelectorAll('.filter-form .el-form-item'));
    const target = items.find((it) => {
      const label = it.querySelector('.el-form-item__label');
      return label && label.textContent.trim().includes(${JSON.stringify(labelText)});
    });
    if (!target) return { ok: false, reason: '未找到表单项 ' + ${JSON.stringify(labelText)} };
    const wrapper = target.querySelector('.el-select__wrapper') || target.querySelector('.el-select');
    if (!wrapper) return { ok: false, reason: '未找到下拉框 ' + ${JSON.stringify(labelText)} };
    wrapper.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, view: window }));
    return { ok: true };
  })()`);
  if (!opened || opened.ok !== true) {
    throw new Error(`打开下拉框失败：${JSON.stringify(opened)}`);
  }
  await waitFor(
    async () =>
      (await cdp.eval(`(() => {
        const items = Array.from(document.querySelectorAll('.el-select-dropdown__item'));
        const t = items.find((el) => {
          if (el.textContent.trim() !== ${JSON.stringify(optionLabel)}) return false;
          const r = el.getBoundingClientRect();
          return r.width > 0 && r.height > 0 && el.offsetParent !== null;
        });
        return Boolean(t);
      })()`)) === true,
    8000,
    `下拉选项「${optionLabel}」可见`,
  );
  const picked = await cdp.eval(`(() => {
    const items = Array.from(document.querySelectorAll('.el-select-dropdown__item'));
    const t = items.find((el) => {
      if (el.textContent.trim() !== ${JSON.stringify(optionLabel)}) return false;
      const r = el.getBoundingClientRect();
      return r.width > 0 && r.height > 0 && el.offsetParent !== null;
    });
    if (!t) return false;
    t.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, view: window }));
    return true;
  })()`);
  if (picked !== true) throw new Error(`点击下拉选项「${optionLabel}」失败`);
  await sleep(350);
  return true;
}

async function clickQueryButton() {
  const clicked = await cdp.eval(`(() => {
    const buttons = Array.from(document.querySelectorAll('.filter-form button'));
    const t = buttons.find((b) => b.textContent.trim() === '查询');
    if (!t) return false;
    t.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, view: window }));
    return true;
  })()`);
  if (clicked !== true) throw new Error("未找到「查询」按钮");
}

async function setKeyword(value) {
  const filled = await cdp.eval(`(() => {
    const el = document.querySelector('input[placeholder="事件编号 / 摄像头"]');
    if (!el) return false;
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
    setter.call(el, ${JSON.stringify(value)});
    el.dispatchEvent(new Event('input', { bubbles: true }));
    return true;
  })()`);
  if (filled !== true) throw new Error(`关键字输入框填入「${value}」失败`);
  await sleep(200);
}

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
  await cdp.send("Network.enable");
  cdp.on("Network.requestWillBeSent", (params) => recordEventRequest(params.request));

  // ---- 打开登录页并以 post-lab 登录 ----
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
      (await cdp.eval(
        `location.pathname === '/dashboard' && document.querySelectorAll('.layout-menu .menu-title').length > 0`,
      )) === true,
    15000,
    "登录成功跳转 /dashboard 并渲染侧栏菜单",
  );

  // ---- ① 点击侧栏「事件列表」 ----
  eventRequests.length = 0;
  const menuClicked = await cdp.eval(`(() => {
    const items = Array.from(document.querySelectorAll('.layout-menu .el-menu-item'));
    const target = items.find(
      (li) => ((li.querySelector('.menu-title') || {}).textContent || '').trim() === '事件列表'
    );
    if (!target) return false;
    target.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, view: window }));
    return true;
  })()`);
  check("① 点击侧栏「事件列表」菜单项", menuClicked === true, `clicked=${menuClicked}`);

  await waitFor(
    async () =>
      (await cdp.eval(
        `location.pathname === '/events' && document.querySelectorAll('.events-table .el-table__body tbody tr').length > 0`,
      )) === true,
    15000,
    "跳转 /events 并渲染事件列表表格",
  );
  await waitFor(
    async () => eventRequests.some((r) => r.method === "GET"),
    5000,
    "捕获事件列表 GET 请求",
  );

  let table = await readTable();
  note(
    "① 默认列表请求与页面状态",
    `- 捕获请求：\`${JSON.stringify(eventRequests.map((r) => r.url))}\`\n` +
      `- path：\`${table.path}\`；侧栏菜单项：${table.menuCount}\n` +
      `- 表头：\`${JSON.stringify(table.headers)}\`\n` +
      `- 行数：${table.rows.length}\n` +
      `- 行数据：\`${JSON.stringify(table.rows)}\``,
  );

  const defaultReq = eventRequests.find((r) => {
    try {
      const u = new URL(r.url);
      return (
        u.pathname === "/api/v1/events" &&
        u.searchParams.get("status") === "pending" &&
        u.searchParams.get("page") === "1" &&
        u.searchParams.get("size") === "20"
      );
    } catch (e) {
      return false;
    }
  });
  check("① 地址为 /events", table.path === "/events", `path=${table.path}`);
  check(
    "① 页面发出 GET /api/v1/events?status=pending&page=1&size=20",
    Boolean(defaultReq) && defaultReq.method === "GET",
    `requests=${JSON.stringify(eventRequests.map((r) => r.url))}`,
  );
  check("① 侧栏为 7 项菜单（岗位账号）", table.menuCount === 7, `menuCount=${table.menuCount}`);

  const headers = table.headers;
  const eventNoIdx = headers.findIndex((h) => h === "事件编号" || h.includes("事件编号"));
  const typeIdx = headers.findIndex((h) => h === "类型");
  const statusIdx = headers.findIndex((h) => h === "状态");
  const cameraIdx = headers.findIndex((h) => h.includes("摄像头"));

  check("② 表格展示 2 条实验楼待复核事件", table.rows.length === 2, `rows=${table.rows.length}`);
  const defaultNos = table.rows.map((r) => r[eventNoIdx]);
  check(
    "② 事件编号列为 [AL-20261216-9002, AL-20261216-9004]",
    JSON.stringify(defaultNos) === JSON.stringify(EXPECTED_DEFAULT_NOS),
    `eventNos=${JSON.stringify(defaultNos)}`,
  );
  check(
    "② 2 行摄像头列均为「实验楼 B204 化学实验室」",
    cameraIdx >= 0 && table.rows.every((r) => r[cameraIdx] === AREA2_CAMERA),
    `cameras=${JSON.stringify(table.rows.map((r) => r[cameraIdx]))}`,
  );
  check(
    "② 2 行类型为烟雾/禁区入侵且状态均为待复核",
    typeIdx >= 0 &&
      statusIdx >= 0 &&
      JSON.stringify(table.rows.map((r) => r[typeIdx])) === JSON.stringify(["烟雾", "禁区入侵"]) &&
      table.rows.every((r) => r[statusIdx] === "待复核"),
    `types=${JSON.stringify(table.rows.map((r) => r[typeIdx]))} statuses=${JSON.stringify(table.rows.map((r) => r[statusIdx]))}`,
  );
  const unseenCameras1 = OTHER_AREA_CAMERAS.filter((kw) => table.bodyText.includes(kw));
  check(
    "② 页面不出现其他区域摄像头名称（第三教学楼/学生宿舍/校门/地下车库/图书馆）",
    unseenCameras1.length === 0,
    `命中=${JSON.stringify(unseenCameras1)}`,
  );
  const unseenNos1 = OTHER_AREA_NOS.filter((no) => table.bodyText.includes(no));
  check(
    "② 页面不出现其他区域事件编号（9001/9003/9005/9006/9007/9101/9103/9104/9202）",
    unseenNos1.length === 0,
    `命中=${JSON.stringify(unseenNos1)}`,
  );

  // ---- ③ 状态=全部，查询 ----
  await clickSelectAndPick("状态", "全部");
  const allMark = Date.now();
  await clickQueryButton();
  await waitFor(
    async () =>
      eventRequests.some((r) => {
        if (r.at < allMark) return false;
        try {
          const u = new URL(r.url);
          return (
            u.pathname === "/api/v1/events" &&
            !u.searchParams.has("status") &&
            u.searchParams.get("page") === "1" &&
            u.searchParams.get("size") === "20"
          );
        } catch (e) {
          return false;
        }
      }),
    10000,
    "发出不带 status 的事件列表请求",
  );
  await waitFor(
    async () => {
      const t = await readTable();
      return t.rows.length === 4;
    },
    10000,
    "状态=全部后表格刷新为 4 行",
  );
  table = await readTable();
  const allReq = eventRequests.find((r) => {
    if (r.at < allMark) return false;
    try {
      const u = new URL(r.url);
      return (
        u.pathname === "/api/v1/events" &&
        !u.searchParams.has("status") &&
        u.searchParams.get("page") === "1" &&
        u.searchParams.get("size") === "20"
      );
    } catch (e) {
      return false;
    }
  });
  const allNos = table.rows.map((r) => r[eventNoIdx]);
  note(
    "③ 状态=全部后请求与页面状态",
    `- 捕获请求：\`${allReq ? allReq.url : "无"}\`\n` +
      `- 行数：${table.rows.length}\n` +
      `- 行数据：\`${JSON.stringify(table.rows)}\``,
  );
  check(
    "③ 发出不带 status 的 GET /api/v1/events?page=1&size=20",
    Boolean(allReq),
    `url=${allReq ? allReq.url : "null"}`,
  );
  check(
    "③ 表格展示 4 条区域 2 事件，编号为 [9002, 9102, 9004, 9201]",
    table.rows.length === 4 && JSON.stringify(allNos) === JSON.stringify(EXPECTED_ALL_NOS),
    `eventNos=${JSON.stringify(allNos)}`,
  );
  check(
    "③ 4 行摄像头列均为「实验楼 B204 化学实验室」",
    cameraIdx >= 0 && table.rows.every((r) => r[cameraIdx] === AREA2_CAMERA),
    `cameras=${JSON.stringify(table.rows.map((r) => r[cameraIdx]))}`,
  );
  const unseenCameras2 = OTHER_AREA_CAMERAS.filter((kw) => table.bodyText.includes(kw));
  const unseenNos2 = OTHER_AREA_NOS.filter((no) => table.bodyText.includes(no));
  check(
    "③ 页面仍不出现其他区域摄像头名称与事件编号",
    unseenCameras2.length === 0 && unseenNos2.length === 0,
    `camera_hits=${JSON.stringify(unseenCameras2)} no_hits=${JSON.stringify(unseenNos2)}`,
  );

  // ---- ④ 关键字：其他区域事件编号 AL-20261216-9001 ----
  await setKeyword("AL-20261216-9001");
  const kwMark1 = Date.now();
  await clickQueryButton();
  await waitFor(
    async () =>
      eventRequests.some((r) => {
        if (r.at < kwMark1) return false;
        try {
          const u = new URL(r.url);
          return (
            u.pathname === "/api/v1/events" &&
            u.searchParams.get("keyword") === "AL-20261216-9001"
          );
        } catch (e) {
          return false;
        }
      }),
    10000,
    "发出带 keyword=AL-20261216-9001 的请求",
  );
  await waitFor(
    async () => {
      const t = await readTable();
      return t.rows.length === 0 && t.bodyText.includes("暂无符合条件的告警");
    },
    10000,
    "其他区域事件编号查询得到空结果",
  );
  table = await readTable();
  const kwReq1 = eventRequests.find((r) => {
    if (r.at < kwMark1) return false;
    try {
      const u = new URL(r.url);
      return u.pathname === "/api/v1/events" && u.searchParams.get("keyword") === "AL-20261216-9001";
    } catch (e) {
      return false;
    }
  });
  note(
    "④ 关键字 AL-20261216-9001 查询",
    `- 捕获请求：\`${kwReq1 ? kwReq1.url : "无"}\`\n- 行数：${table.rows.length}\n` +
      `- 含空状态提示：${table.bodyText.includes("暂无符合条件的告警")}`,
  );
  check(
    "④ 发出带 keyword=AL-20261216-9001 的 GET /api/v1/events 请求",
    Boolean(kwReq1),
    `url=${kwReq1 ? kwReq1.url : "null"}`,
  );
  check(
    "④ 表格 0 行并显示「暂无符合条件的告警」",
    table.rows.length === 0 && table.bodyText.includes("暂无符合条件的告警"),
    `rows=${table.rows.length} hasText=${table.bodyText.includes("暂无符合条件的告警")}`,
  );

  // ---- ⑤ 关键字：其他区域摄像头名 第三教学楼 ----
  await setKeyword("第三教学楼");
  const kwMark2 = Date.now();
  await clickQueryButton();
  await waitFor(
    async () =>
      eventRequests.some((r) => {
        if (r.at < kwMark2) return false;
        try {
          const u = new URL(r.url);
          return u.pathname === "/api/v1/events" && u.searchParams.get("keyword") === "第三教学楼";
        } catch (e) {
          return false;
        }
      }),
    10000,
    "发出带 keyword=第三教学楼 的请求",
  );
  await waitFor(
    async () => {
      const t = await readTable();
      return t.rows.length === 0 && t.bodyText.includes("暂无符合条件的告警");
    },
    10000,
    "其他区域摄像头名查询得到空结果",
  );
  table = await readTable();
  const kwReq2 = eventRequests.find((r) => {
    if (r.at < kwMark2) return false;
    try {
      const u = new URL(r.url);
      return u.pathname === "/api/v1/events" && u.searchParams.get("keyword") === "第三教学楼";
    } catch (e) {
      return false;
    }
  });
  note(
    "⑤ 关键字 第三教学楼 查询",
    `- 捕获请求：\`${kwReq2 ? kwReq2.url : "无"}\`\n- 行数：${table.rows.length}\n` +
      `- 含空状态提示：${table.bodyText.includes("暂无符合条件的告警")}`,
  );
  check(
    "⑤ 发出带 keyword=第三教学楼 的 GET /api/v1/events 请求",
    Boolean(kwReq2),
    `url=${kwReq2 ? kwReq2.url : "null"}`,
  );
  check(
    "⑤ 表格 0 行并显示「暂无符合条件的告警」",
    table.rows.length === 0 && table.bodyText.includes("暂无符合条件的告警"),
    `rows=${table.rows.length} hasText=${table.bodyText.includes("暂无符合条件的告警")}`,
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
