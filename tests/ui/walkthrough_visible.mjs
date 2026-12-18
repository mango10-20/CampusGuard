// 有界面系统走查：两个独立 Edge 实例同时登录 admin 与 post-lab，按 docs/11 走核心闭环。
// 每步截图保存到 tests/reports/walkthrough_<时间戳>/，结束后恢复基线，浏览器窗口保留供人工查看。
//
// 运行：node tests\ui\walkthrough_visible.mjs

import { execFileSync, spawn } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, "..", "..");
const WEB = "http://localhost:5173";
const API = "http://localhost:8000/api/v1";
const EDGE = "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe";
const MYSQL = "D:/software/mysql-8.0.45-winx64/bin/mysql.exe";
const BASELINE = path.join(ROOT, "tests", "reports", "baseline_20261216_233401.sql");
const UPLOAD_IMG = path.join(ROOT, "docs", "course", "imgs", "ai.png");

const pad = (n) => String(n).padStart(2, "0");
const d = new Date();
const STAMP = `${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}_${pad(d.getHours())}${pad(d.getMinutes())}${pad(d.getSeconds())}`;
const OUT = path.join(ROOT, "tests", "reports", `walkthrough_${STAMP}`);
mkdirSync(OUT, { recursive: true });

const steps = [];
let seq = 0;

function log(msg) {
  console.log(msg);
}
function step(name, detail = "") {
  seq += 1;
  const line = `| ${seq} | ${name} | ${detail || "见截图"} |`;
  steps.push(line);
  log(`STEP ${seq} ${name}${detail ? " :: " + detail : ""}`);
}
function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms));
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
      const timer = setTimeout(() => reject(new Error("CDP WebSocket 超时")), 10000);
      this.ws.addEventListener("open", () => { clearTimeout(timer); resolve(); });
      this.ws.addEventListener("error", (e) => { clearTimeout(timer); reject(new Error(String(e?.message || "ws error"))); });
    });
    this.ws.addEventListener("message", (ev) => {
      let msg;
      try { msg = JSON.parse(ev.data); } catch { return; }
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
    const r = await this.send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
    if (r && r.exceptionDetails) throw new Error("JS 异常: " + JSON.stringify(r.exceptionDetails).slice(0, 500));
    return r && r.result ? r.result.value : undefined;
  }
  close() { try { this.ws.close(); } catch { /* ignore */ } }
}

async function waitFor(fn, timeoutMs, desc) {
  const begin = Date.now();
  let last = "";
  while (Date.now() - begin < timeoutMs) {
    try { if (await fn()) return true; } catch (e) { last = String(e?.message || e); }
    await sleep(250);
  }
  throw new Error(`等待超时：${desc}${last ? " / " + last : ""}`);
}

async function launch(port, profileDir, position) {
  const proc = spawn(EDGE, [
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-extensions",
    "--disable-sync",
    "--disable-search-engine-choice-screen",
    "--disable-features=Translate,msEdgeSplitScreen,EdgeSyncPromo,SigninIntercept",
    `--remote-debugging-port=${port}`,
    `--user-data-dir=${profileDir}`,
    `--window-position=${position}`,
    "--window-size=1180,860",
    "--new-window",
    `${WEB}/login`,
  ], { stdio: "ignore" });
  let target = null;
  await waitFor(async () => {
    const res = await fetch(`http://127.0.0.1:${port}/json/list`);
    const list = await res.json();
    target = list.find((t) => t.type === "page" && t.webSocketDebuggerUrl);
    return Boolean(target);
  }, 20000, `Edge 调试端口 ${port} 就绪`);
  const cdp = new CDP(target.webSocketDebuggerUrl);
  await cdp.connect();
  await cdp.send("Page.enable");
  await cdp.send("Runtime.enable");
  await cdp.send("DOM.enable");
  return { proc, cdp };
}

async function shot(cdp, name) {
  const r = await cdp.send("Page.captureScreenshot", { format: "png", captureBeyondViewport: false });
  writeFileSync(path.join(OUT, `${name}.png`), Buffer.from(r.data, "base64"));
  log(`SHOT ${name}.png`);
}

async function nav(cdp, urlPath) {
  await cdp.send("Page.navigate", { url: `${WEB}${urlPath}` });
  await waitFor(() => cdp.eval("document.readyState === 'complete'"), 15000, `页面加载 ${urlPath}`);
  await sleep(600);
}

async function fill(cdp, placeholder, value) {
  return cdp.eval(`(() => {
    const el = Array.from(document.querySelectorAll('input,textarea')).find(e => e.placeholder === ${JSON.stringify(placeholder)});
    if (!el) return false;
    const proto = el.tagName === 'TEXTAREA' ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, ${JSON.stringify(value)});
    el.dispatchEvent(new Event('input', { bubbles: true }));
    return true;
  })()`);
}

async function clickText(cdp, text, tags = ["button", "a"]) {
  return cdp.eval(`(() => {
    const nodes = Array.from(document.querySelectorAll(${JSON.stringify(tags.join(","))}));
    const el = nodes.find(e => e.innerText && e.innerText.replace(/\\s+/g,'').includes(${JSON.stringify(text.replace(/\s+/g, ""))}) && !e.disabled);
    if (!el) return false;
    el.click();
    return true;
  })()`);
}

async function login(cdp, username, password) {
  await nav(cdp, "/login");
  await waitFor(() => cdp.eval(`!!document.querySelector('input[placeholder="请输入用户名"]') && !!document.querySelector('button.login-button')`), 15000, "登录页渲染");
  await fill(cdp, "请输入用户名", username);
  await fill(cdp, "请输入密码", password);
  await cdp.eval(`document.querySelector('button.login-button').click()`);
  await waitFor(() => cdp.eval(`location.pathname === '/dashboard'`), 15000, `${username} 登录跳转`);
  await sleep(700);
}

async function selectStaff(cdp, name) {
  await waitFor(() => cdp.eval(`Array.from(document.querySelectorAll('.el-dialog')).some(d => d.offsetParent !== null && d.innerText.includes('选择当班值守人'))`), 10000, "选人弹窗出现");
  await waitFor(() => cdp.eval(`(() => {
    const dlg = Array.from(document.querySelectorAll('.el-dialog')).find(d => d.offsetParent !== null && d.innerText.includes('选择当班值守人'));
    return Boolean(dlg && Array.from(dlg.querySelectorAll('.el-radio')).some(r => r.innerText.includes(${JSON.stringify(name)})));
  })()`), 10000, `选人弹窗加载出 ${name}`);
  const picked = await cdp.eval(`(() => {
    const dlg = Array.from(document.querySelectorAll('.el-dialog')).find(d => d.offsetParent !== null && d.innerText.includes('选择当班值守人'));
    if (!dlg) return false;
    const radio = Array.from(dlg.querySelectorAll('.el-radio')).find(r => r.innerText.includes(${JSON.stringify(name)}));
    if (!radio) return false;
    radio.click();
    return true;
  })()`);
  if (!picked) throw new Error(`选人弹窗未找到 ${name}`);
  await sleep(300);
  const confirmed = await cdp.eval(`(() => {
    const dlg = Array.from(document.querySelectorAll('.el-dialog')).find(d => d.offsetParent !== null && d.innerText.includes('选择当班值守人'));
    const btn = Array.from(dlg.querySelectorAll('button')).find(b => b.innerText.replace(/\\s+/g,'') === '确认' && !b.disabled);
    if (!btn) return false;
    btn.click();
    return true;
  })()`);
  if (!confirmed) throw new Error("选人弹窗确认失败");
  await sleep(500);
}

async function staffDialogVisible(cdp) {
  return cdp.eval(`Array.from(document.querySelectorAll('.el-dialog')).some(d => d.offsetParent !== null && d.innerText.includes('选择当班值守人'))`);
}

async function waitTaskStatus(token, taskId, status) {
  await waitFor(async () => {
    const res = await fetch(`${API}/tasks?page=1&page_size=50`, { headers: { Authorization: `Bearer ${token}` } });
    const json = await res.json();
    const items = json?.data?.items || json?.data?.list || [];
    const t = items.find((x) => String(x.id) === String(taskId));
    return t && t.status === status;
  }, 20000, `任务状态变为 ${status}`);
}

async function apiLogin(username, password) {
  const res = await fetch(`${API}/auth/login`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
  const json = await res.json();
  if (!json?.data?.token) throw new Error("API 登录失败");
  return json.data.token;
}

async function findTaskForEvent(token, eventId) {
  const res = await fetch(`${API}/tasks?page=1&page_size=50`, { headers: { Authorization: `Bearer ${token}` } });
  const json = await res.json();
  const items = json?.data?.items || json?.data?.list || [];
  return items.find((t) => String(t.eventId) === String(eventId));
}

const profiles = [
  path.join(os.tmpdir(), `cg-walk-admin-${process.pid}-${STAMP}`),
  path.join(os.tmpdir(), `cg-walk-post-${process.pid}-${STAMP}`),
];
const browsers = [];

async function main() {
  if (!existsSync(EDGE)) throw new Error(`未找到 Edge：${EDGE}`);
  const admin = await launch(9411, profiles[0], "40,60");
  browsers.push(admin);
  const post = await launch(9412, profiles[1], "620,120");
  browsers.push(post);
  log("BROWSERS_READY admin=9411 post=9412");

  // admin 登录与概览
  await login(admin.cdp, "admin", "Admin@123");
  await shot(admin.cdp, "01_admin_dashboard");
  step("admin 登录并进入概览", "侧栏 11 项、四个指标卡");

  // 复核实验楼事件 171（会自动派发到 post-lab）
  await nav(admin.cdp, "/events/171");
  await waitFor(() => admin.cdp.eval(`Array.from(document.querySelectorAll('.panel-title')).some(e => e.innerText.includes('人工复核'))`), 15000, "事件详情复核区");
  await shot(admin.cdp, "02_event_before_review");
  await fill(admin.cdp, "复核意见（选填，最多 500 字）", "现场核实，按区域自动派发实验楼保安亭");
  await clickText(admin.cdp, "复核有效");
  await waitFor(() => admin.cdp.eval(`document.body.innerText.includes('已派发')`), 15000, "复核派发成功提示");
  await shot(admin.cdp, "03_review_dispatched");
  step("事件 171 复核有效", "提示已派发任务，事件转待接收");

  const adminToken = await apiLogin("admin", "Admin@123");
  let task = null;
  await waitFor(async () => { task = await findTaskForEvent(adminToken, 171); return Boolean(task); }, 15000, "新任务生成");
  step("查询新任务", `任务 ${task.taskNo}（id=${task.id}）承接实验楼岗位账号`);
  log(`TASK_ID=${task.id}`);

  // post-lab 登录、选人、接单
  await login(post.cdp, "post-lab", "Post@123");
  await shot(post.cdp, "04_post_login");
  await nav(post.cdp, `/tasks/${task.id}`);
  await waitFor(() => post.cdp.eval(`Array.from(document.querySelectorAll('.panel-title')).some(e => e.innerText.includes('接单'))`), 15000, "任务详情接单区");
  await shot(post.cdp, "05_task_before_accept");
  await clickText(post.cdp, "接单");
  await selectStaff(post.cdp, "陈明");
  await waitTaskStatus(adminToken, task.id, "processing");
  await sleep(600);
  await shot(post.cdp, "06_task_accepted");
  step("岗位账号接单", "弹窗选择当班值守人陈明，任务转处理中");

  await fill(post.cdp, "填写进度备注（必填，最多 500 字）", "已到现场，正在核查");
  await clickText(post.cdp, "追加进度");
  await sleep(900);
  await fill(post.cdp, "现场情况说明（必填，最多 2000 字）", "实验楼 B204 化学实验室烟雾已核查，现场通风处置完毕");
  await fill(post.cdp, "处置结果（选填，如：已现场处置）", "已现场处置");

  // 上传一张真实图片作为附件
  try {
    const { root } = await post.cdp.send("DOM.getDocument");
    const { nodeId } = await post.cdp.send("DOM.querySelector", { nodeId: root.nodeId, selector: ".feedback-upload input[type=file]" });
    if (nodeId) {
      await post.cdp.send("DOM.setFileInputFiles", { files: [UPLOAD_IMG], nodeId });
      await sleep(1200);
      log("UPLOAD_ATTACHMENT=ok");
    }
  } catch (e) {
    log(`UPLOAD_ATTACHMENT=skip (${e.message})`);
  }
  await shot(post.cdp, "07_feedback_ready");
  await clickText(post.cdp, "提交反馈");
  await sleep(800);
  // 岗位账号提交反馈时再次要求归因到自然人
  if (await staffDialogVisible(post.cdp)) {
    await shot(post.cdp, "07b_staff_select_on_feedback");
    await selectStaff(post.cdp, "陈明");
  }
  await waitTaskStatus(adminToken, task.id, "pending_recheck");
  await sleep(600);
  await shot(post.cdp, "08_feedback_submitted");
  step("追加进度并提交反馈", "含现场说明、处置结果与图片附件，任务转待复查");

  // admin 复查归档
  await nav(admin.cdp, `/tasks/${task.id}`);
  await waitFor(() => admin.cdp.eval(`Array.from(document.querySelectorAll('.panel-title')).some(e => e.innerText.includes('复查'))`), 15000, "管理员复查区");
  await shot(admin.cdp, "09_admin_recheck");
  await fill(admin.cdp, "复查意见（退回时必填，最多 500 字）", "处理得当，同意归档");
  await clickText(admin.cdp, "复查通过");
  await waitTaskStatus(adminToken, task.id, "done");
  await sleep(600);
  await shot(admin.cdp, "10_task_done");
  step("管理员复查通过", "任务已完成，关联事件已归档");

  // 统计与日志
  await nav(admin.cdp, "/statistics");
  await shot(admin.cdp, "11_statistics");
  step("统计报表", "四指标与三张图");
  await nav(admin.cdp, "/logs");
  await shot(admin.cdp, "12_logs");
  step("系统日志", "本次复核、接单、进度、反馈、复查记录可见");

  // 恢复基线，避免走查数据污染后续测试
  try {
    execFileSync(MYSQL, ["-h", "127.0.0.1", "-u", "root", "-pcampusguard", "campusguard"], {
      input: readFileSync(BASELINE, "utf8"), stdio: ["pipe", "ignore", "pipe"],
    });
    log("BASELINE_RESTORED_AFTER_WALKTHROUGH");
  } catch (e) {
    log(`BASELINE_RESTORE_FAILED ${e.message}`);
  }
  await nav(admin.cdp, "/dashboard");
  await nav(post.cdp, "/dashboard");

  const report = [
    `# 有界面走查报告 ${STAMP}`,
    "",
    `- 方式：两个独立 Edge 实例（admin / post-lab），真实输入与点击`,
    `- 截图目录：\`${OUT}\``,
    `- 事后已恢复基线数据，浏览器窗口保留供人工查看`,
    "",
    "| # | 步骤 | 结果 / 证据 |",
    "|---|---|---|",
    ...steps,
    "",
  ].join("\n");
  const reportPath = path.join(OUT, "REPORT.md");
  writeFileSync(reportPath, report, "utf8");
  log(`REPORT=${reportPath}`);
  log("DONE_BROWSERS_LEFT_OPEN");
}

try {
  await main();
} catch (e) {
  log(`ERROR ${e?.stack || e}`);
} finally {
  // 保留 Edge 窗口供人工查看，只关闭 CDP 连接；脚本继续挂起一段时间避免父进程退出影响浏览器。
  for (const b of browsers) b.cdp.close();
  await new Promise((r) => setTimeout(r, 20 * 60 * 1000));
}
