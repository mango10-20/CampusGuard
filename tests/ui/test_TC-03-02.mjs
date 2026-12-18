// TC-03-02 查看详情（UI 部分）：无头 Edge 走 5173，admin 从事件列表进入 /events/170 验证
// 详情基础信息、截图与空复核/空时间线；访问 /events/181 验证媒体证据链接可访问、复核记录与时间线；
// 访问 /events/999999 验证「资源不存在」；post-lab 访问区域 1 事件验证 40301 提示并跳回 /events。
// 断言来源：openspec/specs/web-events/spec.md「事件详情页」及三个 Scenario、
// docs/course/测试用例表.md TC-03-02、tests/CASES.md TC-03-02。
//
// 运行：
//   node tests\ui\test_TC-03-02.mjs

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
const COMMAND = "node tests\\ui\\test_TC-03-02.mjs";

function nowStamp() {
  const d = new Date();
  const p = (n) => String(n).padStart(2, "0");
  return {
    ts: `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}_${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}`,
    text: `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`,
  };
}

const started = nowStamp();
const reportPath = path.join(REPORT_DIR, `run_TC-03-02_ui_${started.ts}.md`);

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
    `# TC-03-02 执行报告（UI） ${started.ts}`,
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
    await sleep(150);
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
const profileDir = path.join(os.tmpdir(), `cg-ui-tc0302-${process.pid}-${Date.now()}`);
let edgeProc = null;
let cdp = null;
const apiResponses = [];
const pageErrors = [];

function recordResponse(params) {
  const resp = params && params.response;
  if (!resp || !resp.url) return;
  try {
    const u = new URL(resp.url);
    if (u.pathname.startsWith("/api/v1/events/")) {
      apiResponses.push({
        url: resp.url,
        path: u.pathname,
        status: resp.status,
        mimeType: resp.mimeType,
        at: Date.now(),
      });
    }
  } catch (e) {
    // 忽略非法 URL
  }
}

function findApi(pathname, status) {
  return apiResponses.find(
    (r) => r.path === pathname && (status === undefined || r.status === status),
  );
}

async function login(username, password) {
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
    const a = setVal('input[placeholder="请输入用户名"]', ${JSON.stringify(username)});
    const b = setVal('input[placeholder="请输入密码"]', ${JSON.stringify(password)});
    const btn = document.querySelector('button.login-button');
    if (!a || !b || !btn) return false;
    btn.click();
    return true;
  })()`);
  if (filled !== true) throw new Error("登录表单填写失败");
  await waitFor(
    async () =>
      (await cdp.eval(
        `location.pathname === '/dashboard' && document.querySelectorAll('.layout-menu .menu-title').length > 0`,
      )) === true,
    15000,
    `${username} 登录后跳转 /dashboard 并渲染侧栏`,
  );
}

async function readDetail() {
  return cdp.eval(`(() => {
    const labels = Array.from(document.querySelectorAll('.el-descriptions__label')).map((e) => e.textContent.trim());
    const contents = Array.from(document.querySelectorAll('.el-descriptions__content')).map((e) => e.textContent.trim());
    const desc = {};
    labels.forEach((lb, i) => { desc[lb] = contents[i] === undefined ? null : contents[i]; });
    const img = document.querySelector('.snapshot img');
    const fb = document.querySelector('.snapshot-fallback');
    const mediaLinks = Array.from(document.querySelectorAll('.media-link')).map((a) => ({
      text: a.textContent.trim(),
      href: a.getAttribute('href'),
    }));
    const reviewRows = Array.from(document.querySelectorAll('.detail-page .el-table__body tbody tr')).map((tr) =>
      Array.from(tr.querySelectorAll('td .cell')).map((td) => td.textContent.trim())
    );
    const timelineTitles = Array.from(document.querySelectorAll('.detail-page .tl-title')).map((e) => e.textContent.trim());
    const timelineContents = Array.from(document.querySelectorAll('.detail-page .tl-content')).map((e) => e.textContent.trim());
    return {
      path: location.pathname,
      bodyText: document.body.innerText || '',
      panelTitles: Array.from(document.querySelectorAll('.detail-page .panel-title')).map((e) => e.textContent.trim()),
      desc,
      img: img ? { src: img.getAttribute('src'), complete: img.complete, naturalWidth: img.naturalWidth } : null,
      fallback: fb ? fb.textContent.trim() : null,
      emptyTexts: Array.from(document.querySelectorAll('.detail-page .empty-text')).map((e) => e.textContent.trim()),
      backText: (document.querySelector('.detail-toolbar button') || {}).textContent || '',
      mediaLinks,
      reviewRows,
      timelineTitles,
      timelineContents,
      hasReviewPanel: Boolean(document.querySelector('.review-panel')),
    };
  })()`);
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
  cdp.on("Network.responseReceived", (params) => recordResponse(params));
  cdp.on("Runtime.exceptionThrown", (params) => {
    const text =
      (params && params.exceptionDetails && params.exceptionDetails.text) ||
      "unknown exception";
    pageErrors.push(text);
  });

  // ---- 前置：admin 登录 ----
  await login("admin", "Admin@123");
  check("前置：admin 登录成功进入 /dashboard", true, "");

  // ---- ① 从事件列表进入详情 /events/170 ----
  apiResponses.length = 0;
  const menuClicked = await cdp.eval(`(() => {
    const items = Array.from(document.querySelectorAll('.layout-menu .el-menu-item'));
    const target = items.find(
      (li) => ((li.querySelector('.menu-title') || {}).textContent || '').trim() === '事件列表'
    );
    if (!target) return false;
    target.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, view: window }));
    return true;
  })()`);
  check("① 点击侧栏「事件列表」", menuClicked === true, `clicked=${menuClicked}`);
  await waitFor(
    async () =>
      (await cdp.eval(
        `location.pathname === '/events' && document.querySelectorAll('.events-table .el-table__body tbody tr').length > 0`,
      )) === true,
    15000,
    "事件列表表格渲染",
  );
  const viewClicked = await cdp.eval(`(() => {
    const btn = document.querySelector('.events-table .el-table__body tbody tr .el-button');
    if (!btn) return false;
    btn.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, view: window }));
    return true;
  })()`);
  check("① 点击列表首行「查看」按钮", viewClicked === true, `clicked=${viewClicked}`);
  await waitFor(
    async () =>
      (await cdp.eval(
        `location.pathname === '/events/170' && !!document.querySelector('.detail-page .detail-grid') && (document.body.innerText || '').includes('AL-20261216-9001')`,
      )) === true,
    15000,
    "进入 /events/170 并渲染详情",
  );
  // 等截图 <img> 加载完成或出现占位
  await waitFor(
    async () =>
      (await cdp.eval(`(() => {
        const img = document.querySelector('.snapshot img');
        if (img && img.complete && img.naturalWidth > 0) return true;
        return Boolean(document.querySelector('.snapshot-fallback'));
      })()`)) === true,
    8000,
    "详情截图加载完成或显示占位",
  );
  let detail = await readDetail();
  note(
    "① 从列表进入 /events/170 详情",
    `- path：\`${detail.path}\`\n` +
      `- 面板标题：\`${JSON.stringify(detail.panelTitles)}\`\n` +
      `- 描述字段：\`${JSON.stringify(detail.desc, null, 1)}\`\n` +
      `- 截图 img：\`${JSON.stringify(detail.img)}\`；占位：\`${detail.fallback}\`\n` +
      `- 空状态文本：\`${JSON.stringify(detail.emptyTexts)}\`\n` +
      `- 返回按钮：\`${detail.backText}\`；复核区可见：${detail.hasReviewPanel}\n` +
      `- 捕获接口响应：\`${JSON.stringify(apiResponses.map((r) => `${r.path}:${r.status}`))}\``,
  );
  check("① 地址变为 /events/170", detail.path === "/events/170", `path=${detail.path}`);
  check(
    "① 页面发出 GET /api/v1/events/170 与 /events/170/timeline 且均 200",
    Boolean(findApi("/api/v1/events/170", 200)) &&
      Boolean(findApi("/api/v1/events/170/timeline", 200)),
    `responses=${JSON.stringify(apiResponses.map((r) => `${r.path}:${r.status}`))}`,
  );
  check(
    "① 页面显示事件编号 AL-20261216-9001、摄像头「第三教学楼 3F 走廊东」、类型「明火」、状态「待复核」、事件 ID「170」",
    detail.bodyText.includes("AL-20261216-9001") &&
      detail.desc["摄像头"] === "第三教学楼 3F 走廊东" &&
      detail.desc["事件类型"] === "明火" &&
      detail.desc["状态"] === "待复核" &&
      detail.desc["事件 ID"] === "170",
    `desc=${JSON.stringify(detail.desc)}`,
  );
  check(
    "① 截图区存在 <img> 且 src 含 /static/snapshots/AL-20261216-9001.svg 并成功加载（或存在占位元素）",
    (detail.img &&
      String(detail.img.src).includes("/static/snapshots/AL-20261216-9001.svg") &&
      detail.img.complete === true &&
      detail.img.naturalWidth > 0) ||
      detail.fallback === "截图加载失败" ||
      detail.fallback === "暂无截图",
    `img=${JSON.stringify(detail.img)} fallback=${detail.fallback}`,
  );
  check(
    "① 存在「← 返回列表」按钮",
    String(detail.backText).includes("返回列表"),
    `backText=${detail.backText}`,
  );
  check(
    "① 复核记录与时间线为空时显示「暂无复核记录」「暂无记录」",
    detail.emptyTexts.includes("暂无复核记录") && detail.emptyTexts.includes("暂无记录"),
    `emptyTexts=${JSON.stringify(detail.emptyTexts)}`,
  );
  check(
    "① 页面不出现「资源不存在」",
    !detail.bodyText.includes("资源不存在"),
    "bodyText 含资源不存在",
  );

  // ---- ② 访问 /events/181：媒体证据、复核记录、时间线 ----
  apiResponses.length = 0;
  await cdp.send("Page.navigate", { url: `${WEB}/events/181` });
  await waitFor(
    async () =>
      (await cdp.eval(
        `location.pathname === '/events/181' && (document.body.innerText || '').includes('AL-20261216-9201') && document.querySelectorAll('.detail-page .media-link').length > 0 && document.querySelectorAll('.detail-page .el-table__body tbody tr').length > 0`,
      )) === true,
    15000,
    "进入 /events/181 并渲染媒体证据、复核记录与时间线",
  );
  detail = await readDetail();
  const linkInfo = await cdp.eval(`(async () => {
    const a = document.querySelector('.detail-page .media-link');
    if (!a) return null;
    const href = a.getAttribute('href');
    const res = await fetch(href);
    const text = await res.text();
    return {
      text: a.textContent.trim(),
      href,
      status: res.status,
      contentType: res.headers.get('content-type'),
      bytes: text.length,
    };
  })()`);
  note(
    "② 访问 /events/181 详情",
    `- 面板标题：\`${JSON.stringify(detail.panelTitles)}\`\n` +
      `- 媒体链接：\`${JSON.stringify(detail.mediaLinks)}\`；实际请求：\`${JSON.stringify(linkInfo)}\`\n` +
      `- 复核记录行：\`${JSON.stringify(detail.reviewRows)}\`\n` +
      `- 时间线标题：\`${JSON.stringify(detail.timelineTitles)}\`\n` +
      `- 时间线内容：\`${JSON.stringify(detail.timelineContents)}\`\n` +
      `- 捕获接口响应：\`${JSON.stringify(apiResponses.map((r) => `${r.path}:${r.status}`))}\``,
  );
  check(
    "② 页面显示 AL-20261216-9201 / 已归档 / 王强，含「媒体证据」「复核记录」「时间线」区块",
    detail.bodyText.includes("AL-20261216-9201") &&
      detail.desc["状态"] === "已归档" &&
      detail.desc["复核人"] === "王强" &&
      detail.panelTitles.includes("媒体证据") &&
      detail.panelTitles.includes("复核记录") &&
      detail.panelTitles.includes("时间线"),
    `desc=${JSON.stringify(detail.desc)} panels=${JSON.stringify(detail.panelTitles)}`,
  );
  check(
    "② 媒体证据链接文本为 snapshots/AL-20261216-9201.svg 且 href=/static/snapshots/AL-20261216-9201.svg",
    detail.mediaLinks.length === 1 &&
      detail.mediaLinks[0].text === "snapshots/AL-20261216-9201.svg" &&
      detail.mediaLinks[0].href === "/static/snapshots/AL-20261216-9201.svg",
    `mediaLinks=${JSON.stringify(detail.mediaLinks)}`,
  );
  check(
    "② 证据链接可访问：请求返回 HTTP 200、Content-Type 含 image/svg+xml、内容非空",
    Boolean(linkInfo) &&
      linkInfo.status === 200 &&
      String(linkInfo.contentType || "").includes("image/svg+xml") &&
      linkInfo.bytes > 0,
    `linkInfo=${JSON.stringify(linkInfo)}`,
  );
  check(
    "② 复核记录表格 2 行且含「复查」「通过」「张伟」「王强」「现场处置到位，同意归档」",
    detail.reviewRows.length === 2 &&
      JSON.stringify(detail.reviewRows).includes("复查") &&
      JSON.stringify(detail.reviewRows).includes("通过") &&
      JSON.stringify(detail.reviewRows).includes("张伟") &&
      JSON.stringify(detail.reviewRows).includes("王强") &&
      JSON.stringify(detail.reviewRows).includes("现场处置到位，同意归档"),
    `reviewRows=${JSON.stringify(detail.reviewRows)}`,
  );
  check(
    "② 时间线 4 项标题含「复核有效」「生成处置任务」「提交处置反馈」「复查通过」",
    detail.timelineTitles.length === 4 &&
      ["复核有效", "生成处置任务", "提交处置反馈", "复查通过"].every((t) =>
        detail.timelineTitles.includes(t),
      ),
    `timelineTitles=${JSON.stringify(detail.timelineTitles)}`,
  );
  const backClicked = await cdp.eval(`(() => {
    const btn = document.querySelector('.detail-toolbar button');
    if (!btn) return false;
    btn.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, view: window }));
    return true;
  })()`);
  await waitFor(
    async () => (await cdp.eval(`location.pathname === '/events'`)) === true,
    10000,
    "点击返回列表后回到 /events",
  );
  check(
    "② 点击「← 返回列表」跳回 /events",
    backClicked === true && (await cdp.eval(`location.pathname`)) === "/events",
    `clicked=${backClicked}`,
  );

  // ---- ③ 访问不存在事件 /events/999999 ----
  const errCountBefore = pageErrors.length;
  await cdp.send("Page.navigate", { url: `${WEB}/events/999999` });
  await waitFor(
    async () =>
      (await cdp.eval(
        `location.pathname === '/events/999999' && (document.body.innerText || '').includes('资源不存在')`,
      )) === true,
    15000,
    "访问 /events/999999 显示「资源不存在」",
  );
  const notFoundInfo = await cdp.eval(`(() => ({
    path: location.pathname,
    bodyText: document.body.innerText || '',
    emptyDesc: (document.querySelector('.el-empty__description') || {}).textContent || '',
    backText: (document.querySelector('.detail-toolbar button') || {}).textContent || '',
  }))()`);
  note(
    "③ 访问 /events/999999",
    `- path：\`${notFoundInfo.path}\`\n- 空状态描述：\`${notFoundInfo.emptyDesc}\`\n` +
      `- 返回按钮：\`${notFoundInfo.backText}\`\n- pageErrors：\`${JSON.stringify(pageErrors.slice(errCountBefore))}\``,
  );
  check(
    "③ 页面显示「资源不存在」提示且不崩溃（无脚本异常）",
    notFoundInfo.bodyText.includes("资源不存在") &&
      pageErrors.length === errCountBefore &&
      notFoundInfo.bodyText.includes("返回列表"),
    `desc=${notFoundInfo.emptyDesc} errors=${JSON.stringify(pageErrors.slice(errCountBefore))}`,
  );

  // ---- ④ post-lab 访问区域 1 事件 /events/170 ----
  await cdp.eval(`sessionStorage.clear(); true`);
  await login("post-lab", "Post@123");
  apiResponses.length = 0;
  const errCountBefore2 = pageErrors.length;
  await cdp.send("Page.navigate", { url: `${WEB}/events/170` });
  await waitFor(
    async () => (await cdp.eval(`location.pathname === '/events'`)) === true,
    15000,
    "post-lab 访问 /events/170 后跳回 /events",
  );
  const forbiddenInfo = await cdp.eval(`(() => ({
    path: location.pathname,
    bodyText: document.body.innerText || '',
    hasDetailGrid: Boolean(document.querySelector('.detail-grid')),
  }))()`);
  note(
    "④ post-lab 访问 /events/170",
    `- 捕获接口响应：\`${JSON.stringify(apiResponses.map((r) => `${r.path}:${r.status}`))}\`\n` +
      `- 跳转后 path：\`${forbiddenInfo.path}\`\n` +
      `- 页面含「无该操作权限」：${forbiddenInfo.bodyText.includes("无该操作权限")}\n` +
      `- 详情网格存在：${forbiddenInfo.hasDetailGrid}\n` +
      `- pageErrors：\`${JSON.stringify(pageErrors.slice(errCountBefore2))}\``,
  );
  check(
    "④ post-lab 访问 /events/170 接口返回 HTTP 403 / code=40301（详情请求被拒）",
    Boolean(findApi("/api/v1/events/170", 403)),
    `responses=${JSON.stringify(apiResponses.map((r) => `${r.path}:${r.status}`))}`,
  );
  check(
    "④ 页面提示含「无该操作权限」并跳回 /events",
    forbiddenInfo.path === "/events" &&
      forbiddenInfo.bodyText.includes("无该操作权限") &&
      !forbiddenInfo.hasDetailGrid,
    `path=${forbiddenInfo.path} hasMessage=${forbiddenInfo.bodyText.includes("无该操作权限")} hasGrid=${forbiddenInfo.hasDetailGrid}`,
  );
  check(
    "④ 跳回列表后不展示区域 1 事件 AL-20261216-9001，且无脚本异常",
    !forbiddenInfo.bodyText.includes("AL-20261216-9001") &&
      pageErrors.length === errCountBefore2,
    `bodyHas9001=${forbiddenInfo.bodyText.includes("AL-20261216-9001")} errors=${JSON.stringify(pageErrors.slice(errCountBefore2))}`,
  );
  check(
    "全程无未捕获页面脚本异常",
    pageErrors.length === 0,
    `pageErrors=${JSON.stringify(pageErrors)}`,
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
