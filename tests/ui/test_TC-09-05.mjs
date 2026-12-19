// TC-09-05 责任区域详情（UI）：操作列“详情”按钮打开只读弹窗，展示区域基本信息与人员/摄像头明细。
// 管理员可见电话与在职状态（includeDisabled=true），岗位账号只显示在岗姓名；加载失败可重试。
// 断言来源：openspec/changes/add-area-detail-view/specs/web-camera-config/spec.md。
//
// 运行：
//   node tests\ui\test_TC-09-05.mjs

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
const COMMAND = "node tests\\ui\\test_TC-09-05.mjs";

function nowStamp() {
  const d = new Date();
  const p = (n) => String(n).padStart(2, "0");
  return {
    ts: `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}_${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}`,
    text: `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`,
  };
}

const started = nowStamp();
const reportPath = path.join(REPORT_DIR, `run_TC-09-05_ui.md`);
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
    `# TC-09-05 执行报告（UI） ${started.ts}`,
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
  constructor(wsUrl, label) {
    this.wsUrl = wsUrl;
    this.label = label;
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
const profileDir = path.join(os.tmpdir(), `cg-ui-tc0905-${process.pid}-${Date.now()}`);
let edgeProc = null;
let cdp = null;
const staffRequests = [];

async function login(username, password) {
  await cdp.send("Page.navigate", { url: `${WEB}/login` });
  await waitFor(
    async () => (await cdp.eval(`document.readyState === 'complete' && location.hostname !== ''`)) === true,
    15000,
    `导航到站点（${username}）`,
  );
  // 同源下清掉上一次的登录态，重新加载页面让 Pinia 从空存储恢复
  await cdp.eval(`sessionStorage.clear()`);
  await cdp.send("Page.reload");
  await waitFor(
    async () =>
      (await cdp.eval(
        `document.readyState === 'complete' && !!document.querySelector('input[placeholder="请输入用户名"]') && !!document.querySelector('button.login-button')`,
      )) === true,
    15000,
    `登录页渲染（${username}）`,
  );
  const ok = await cdp.eval(`(() => {
    const setVal = (sel, v) => {
      const el = document.querySelector(sel);
      if (!el) return false;
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
      setter.call(el, v);
      el.dispatchEvent(new Event('input', { bubbles: true }));
      return true;
    };
    if (!setVal('input[placeholder="请输入用户名"]', '${username}')) return false;
    if (!setVal('input[placeholder="请输入密码"]', '${password}')) return false;
    document.querySelector('button.login-button')?.click();
    return true;
  })()`);
  if (!ok) throw new Error(`${username} 登录表单填写失败`);
  await waitFor(
    async () => (await cdp.eval(`location.pathname === '/dashboard'`)) === true,
    15000,
    `${username} 登录后跳转 /dashboard`,
  );
}

async function gotoAreas() {
  await cdp.send("Page.navigate", { url: `${WEB}/areas` });
  await waitFor(
    async () =>
      (await cdp.eval(
        `location.pathname === '/areas' && document.querySelectorAll('.el-table__body tbody tr').length === 6`,
      )) === true,
    15000,
    "/areas 渲染 6 行",
  );
  await sleep(300);
}

async function openDetail(areaName) {
  const clicked = await cdp.eval(`(() => {
    const tr = Array.from(document.querySelectorAll('.el-table__body tbody tr')).find(
      (row) => (row.querySelector('td:nth-child(2)')?.textContent || '').trim() === ${JSON.stringify(areaName)},
    );
    if (!tr) return false;
    const btn = Array.from(tr.querySelectorAll('button')).find((b) => (b.textContent || '').trim() === '详情');
    if (!btn) return false;
    btn.click();
    return true;
  })()`);
  if (!clicked) throw new Error(`点击「${areaName}」详情按钮失败`);
  await waitFor(
    async () => (await cdp.eval(`!!document.querySelector('.area-detail-dialog')`)) === true,
    10000,
    "详情弹窗打开",
  );
  await sleep(500);
}

const DETAIL_SNAPSHOT = `(() => {
  const dlg = document.querySelector('.area-detail-dialog');
  if (!dlg) return { open: false };
  const tables = Array.from(dlg.querySelectorAll('.el-table__body tbody tr'));
  const staffRows = dlg.querySelectorAll('.detail-section')[0]?.querySelectorAll('.el-table__body tbody tr') || [];
  const camRows = dlg.querySelectorAll('.detail-section')[1]?.querySelectorAll('.el-table__body tbody tr') || [];
  const headers = Array.from(dlg.querySelectorAll('.detail-section .el-table__header th .cell')).map((e) => (e.textContent || '').trim());
  return {
    open: true,
    title: (dlg.querySelector('.el-dialog__title')?.textContent || '').trim(),
    meta: (dlg.querySelector('.detail-meta')?.textContent || '').replace(/\\s+/g, ' ').trim(),
    staffCount: staffRows.length,
    staffText: Array.from(staffRows).map((r) => (r.textContent || '').replace(/\\s+/g, ' ').trim()),
    camCount: camRows.length,
    camText: Array.from(camRows).map((r) => (r.textContent || '').replace(/\\s+/g, ' ').trim()),
    headers,
    error: (dlg.querySelector('.detail-error')?.textContent || '').replace(/\\s+/g, ' ').trim(),
    buttonTexts: Array.from(dlg.querySelectorAll('button')).map((b) => (b.textContent || '').trim()).filter(Boolean),
    totalRows: tables.length,
  };
})()`;

async function closeDetail() {
  await cdp.eval(`(() => {
    const dlg = document.querySelector('.area-detail-dialog');
    const btn = dlg && Array.from(dlg.querySelectorAll('button')).find((b) => (b.textContent || '').trim() === '关闭');
    btn?.click();
    return true;
  })()`);
  await sleep(400);
}

async function main() {
  note("环境", `- 前端：${WEB}\n- Edge：${EDGE}\n- CDP 端口：${port}\n- 临时 profile：${profileDir}`);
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

  cdp = new CDP(target.webSocketDebuggerUrl, "单标签");
  await cdp.connect();
  await cdp.send("Page.enable");
  await cdp.send("Runtime.enable");
  await cdp.send("Network.enable");
  cdp.on("Network.requestWillBeSent", (p) => {
    if (p.request && p.request.url.includes("/api/v1/staff")) {
      staffRequests.push(p.request.url);
    }
  });

  // ---- ① 管理员：完整档案 ----
  await login("admin", "Admin@123");
  await gotoAreas();
  // 从列表读取教学楼行的摄像头数，详情断言按列表实际值（不写死）
  const listCameraCount = await cdp.eval(`(() => {
    const tr = Array.from(document.querySelectorAll('.el-table__body tbody tr')).find(
      (row) => (row.querySelector('td:nth-child(2)')?.textContent || '').trim() === '教学楼',
    );
    return tr ? Number((tr.querySelector('td:nth-child(7)')?.textContent || '').trim()) : -1;
  })()`);
  check("① 列表读取教学楼摄像头数为正数", Number.isInteger(listCameraCount) && listCameraCount >= 1, `count=${listCameraCount}`);
  const beforeAdmin = staffRequests.length;
  await openDetail("教学楼");
  const adminDetail = await cdp.eval(DETAIL_SNAPSHOT);
  note("① 管理员详情快照", "```json\n" + JSON.stringify(adminDetail, null, 2) + "\n```");
  check(
    "① 管理员详情弹窗显示区域编码、名称、岗位账号与派发状态",
    adminDetail.open &&
      adminDetail.meta.includes("AREA-TEACH") &&
      adminDetail.meta.includes("教学楼") &&
      adminDetail.meta.includes("教学楼保安亭") &&
      adminDetail.meta.includes("可派发"),
    `meta=${adminDetail.meta}`,
  );
  check(
    "① 管理员详情显示 3 名在岗人员含电话与在职状态",
    adminDetail.staffCount === 3 &&
      adminDetail.headers.includes("电话") &&
      adminDetail.headers.includes("在职状态") &&
      adminDetail.staffText.some((t) => t.includes("在职")),
    `staff=${JSON.stringify(adminDetail.staffText)} headers=${JSON.stringify(adminDetail.headers)}`,
  );
  check(
    `① 管理员详情摄像头数与列表一致（${listCameraCount} 路），含 CAM-01 编号与场景列`,
    adminDetail.camCount === listCameraCount &&
      adminDetail.camText.some((t) => t.includes("CAM-01")) &&
      adminDetail.headers.includes("场景"),
    `cameras=${JSON.stringify(adminDetail.camText)} listCount=${listCameraCount}`,
  );
  check(
    "① 详情弹窗只读：无新增/编辑/删除/启停/保存按钮",
    adminDetail.buttonTexts.length === 1 && adminDetail.buttonTexts[0] === "关闭",
    `buttons=${JSON.stringify(adminDetail.buttonTexts)}`,
  );
  const adminStaffUrls = staffRequests.slice(beforeAdmin);
  check(
    "① 管理员请求 /staff 带 includeDisabled=true",
    adminStaffUrls.length > 0 && adminStaffUrls.every((u) => u.includes("includeDisabled=true")),
    `urls=${JSON.stringify(adminStaffUrls)}`,
  );
  await closeDetail();

  // ---- ② 加载失败与重试（阻断 /cameras 模拟失败）----
  await cdp.send("Fetch.enable", {
    patterns: [{ urlPattern: "*/api/v1/cameras*", requestStage: "Request" }],
  });
  let blockedOnce = false;
  const onFetch = async (params) => {
    const requestId = params.requestId;
    if (!blockedOnce) {
      blockedOnce = true;
      const body = Buffer.from(
        JSON.stringify({ code: 500, message: "mock cameras failure", data: null }),
      ).toString("base64");
      try {
        await cdp.send("Fetch.fulfillRequest", {
          requestId,
          responseCode: 500,
          responseHeaders: [{ name: "Content-Type", value: "application/json" }],
          body,
        });
      } catch (e) {
        // 页面可能已关闭，忽略
      }
    } else {
      try {
        await cdp.send("Fetch.continueRequest", { requestId });
      } catch (e) {
        // ignore
      }
    }
  };
  cdp.on("Fetch.requestPaused", onFetch);
  await openDetail("教学楼");
  await waitFor(
    async () => (await cdp.eval(`!!document.querySelector('.area-detail-dialog .detail-error')`)) === true,
    10000,
    "加载失败错误提示出现",
  );
  const failedDetail = await cdp.eval(DETAIL_SNAPSHOT);
  check(
    "② 明细加载失败时弹窗保留并显示错误提示与重试入口",
    failedDetail.open && failedDetail.error.includes("加载失败") && failedDetail.buttonTexts.includes("重试"),
    `error=${failedDetail.error} buttons=${JSON.stringify(failedDetail.buttonTexts)}`,
  );
  await cdp.send("Fetch.disable");
  const retried = await cdp.eval(`(() => {
    const dlg = document.querySelector('.area-detail-dialog');
    const btn = dlg && Array.from(dlg.querySelectorAll('button')).find((b) => (b.textContent || '').trim() === '重试');
    btn?.click();
    return Boolean(btn);
  })()`);
  check("② 点击重试按钮", retried === true);
  await waitFor(
    async () =>
      (await cdp.eval(
        `(() => {
          const dlg = document.querySelector('.area-detail-dialog');
          if (!dlg) return false;
          const sections = dlg.querySelectorAll('.detail-section');
          const staff = sections[0]?.querySelectorAll('.el-table__body tbody tr').length || 0;
          const cams = sections[1]?.querySelectorAll('.el-table__body tbody tr').length || 0;
          return !dlg.querySelector('.detail-error') && staff === 3 && cams === ${listCameraCount};
        })()`,
      )) === true,
    10000,
    "重试后错误提示消失且明细恢复",
  );
  const retriedDetail = await cdp.eval(DETAIL_SNAPSHOT);
  check(
    "② 重试后明细正常显示且列表页不受影响",
    retriedDetail.staffCount === 3 && retriedDetail.camCount === listCameraCount && retriedDetail.error === "",
    `staff=${retriedDetail.staffCount} cameras=${retriedDetail.camCount} expected=${listCameraCount} error=${retriedDetail.error}`,
  );
  await closeDetail();

  // ---- ③ 岗位账号：只读、权限降级 ----
  await login("post-lab", "Post@123");
  await gotoAreas();
  const beforePost = staffRequests.length;
  await openDetail("教学楼");
  const postDetail = await cdp.eval(DETAIL_SNAPSHOT);
  note("③ 岗位账号详情快照", "```json\n" + JSON.stringify(postDetail, null, 2) + "\n```");
  check(
    "③ 岗位账号详情按钮可见且弹窗正常显示人员姓名与摄像头清单",
    postDetail.open && postDetail.staffCount === 3 && postDetail.camCount === listCameraCount,
    `open=${postDetail.open} staff=${postDetail.staffCount} cameras=${postDetail.camCount} expected=${listCameraCount}`,
  );
  check(
    "③ 岗位账号人员区不显示电话与在职状态",
    !postDetail.headers.includes("电话") && !postDetail.headers.includes("在职状态"),
    `headers=${JSON.stringify(postDetail.headers)}`,
  );
  check(
    "③ 岗位账号详情无写操作入口",
    postDetail.buttonTexts.length === 1 && postDetail.buttonTexts[0] === "关闭",
    `buttons=${JSON.stringify(postDetail.buttonTexts)}`,
  );
  const postStaffUrls = staffRequests.slice(beforePost);
  check(
    "③ 岗位账号请求 /staff 不带 includeDisabled=true",
    postStaffUrls.length > 0 && postStaffUrls.every((u) => !u.includes("includeDisabled=true")),
    `urls=${JSON.stringify(postStaffUrls)}`,
  );
  await closeDetail();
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
  writeReport();
  console.log(`REPORT=${reportPath}`);
  process.exit(failed > 0 ? 1 : 0);
}
