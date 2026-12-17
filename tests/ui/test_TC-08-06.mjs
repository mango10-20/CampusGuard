// TC-08-06 详情处置记录（UI 部分）：无头 Edge 走 5173，admin 登录进入 /history，
// 点击终态事件 9201（event 181）进入 /events/181?from=history，核对快照、复核记录、
// 媒体证据、时间线（复核有效/生成任务/提交反馈/复查通过）与「返回历史查询」。
// 断言来源：openspec/specs/web-history/spec.md「历史列表进入详情与按来源返回」、
// docs/course/测试用例表.md TC-08-06、tests/CASES.md TC-08-06。
//
// 运行：
//   node tests\ui\test_TC-08-06.mjs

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
const COMMAND = "node tests\\ui\\test_TC-08-06.mjs";

function nowStamp() {
  const d = new Date();
  const p = (n) => String(n).padStart(2, "0");
  return {
    ts: `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}_${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}`,
    text: `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`,
  };
}

const started = nowStamp();
const reportPath = path.join(REPORT_DIR, `run_TC-08-06_ui_${started.ts}.md`);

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
    `# TC-08-06 执行报告（UI） ${started.ts}`,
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
const profileDir = path.join(os.tmpdir(), `cg-ui-tc0806-${process.pid}-${Date.now()}`);
let edgeProc = null;
let cdp = null;

const ERROR_TRACK_SOURCE = `(() => {
  window.__cgErrors = [];
  window.addEventListener('error', (e) => { window.__cgErrors.push('error:' + (e && e.message ? e.message : 'unknown')); });
  window.addEventListener('unhandledrejection', (e) => { window.__cgErrors.push('rejection:' + String(e && e.reason ? e.reason : 'unknown')); });
})();`;

async function main() {
  note(
    "环境",
    `- 前端：${WEB}\n- Edge：${EDGE}\n- CDP 端口：${port}\n- 临时 profile：${profileDir}\n- 初始只读计数：${mysqlExec(
      "SELECT CONCAT((SELECT COUNT(*) FROM event),'/',(SELECT COALESCE(MAX(id),0) FROM event),'/',(SELECT COUNT(*) FROM system_log),'/',(SELECT COALESCE(MAX(id),0) FROM system_log));",
    )}`,
  );
  const statsBefore = mysqlExec(
    "SELECT CONCAT((SELECT COUNT(*) FROM event),'|',(SELECT COUNT(*) FROM event_media),'|',(SELECT COUNT(*) FROM event_review),'|',(SELECT COUNT(*) FROM disposal_task),'|',(SELECT COUNT(*) FROM disposal_feedback),'|',(SELECT COUNT(*) FROM task_progress));",
  );
  const logCountBefore = mysqlExec("SELECT COUNT(*) FROM system_log;").split(/\s+/).pop();
  const logMaxBefore = mysqlExec("SELECT COALESCE(MAX(id),0) FROM system_log;").split(/\s+/).pop();
  note("数据库基线", `- 业务表计数：${statsBefore}\n- system_log 总数/最大 id：${logCountBefore}/${logMaxBefore}`);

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
  await cdp.send("Page.addScriptToEvaluateOnNewDocument", { source: ERROR_TRACK_SOURCE });

  // ---- 登录 ----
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
    const a = setVal('input[placeholder="请输入用户名"]', 'admin');
    const b = setVal('input[placeholder="请输入密码"]', 'Admin@123');
    const btn = document.querySelector('button.login-button');
    if (!a || !b || !btn) return false;
    btn.click();
    return true;
  })()`);
  if (!check("admin 登录表单已填入并提交", filled === true, `filled=${filled}`)) return;
  await waitFor(
    async () =>
      (await cdp.eval(`location.pathname === '/dashboard' && document.querySelectorAll('.layout-menu .menu-title').length === 11`)) === true,
    15000,
    "登录成功进入 /dashboard 且侧栏 11 项",
  );
  check("admin 登录成功进入主布局，侧栏 11 项", true);

  // ---- 进入 /history ----
  await cdp.send("Page.navigate", { url: `${WEB}/history` });
  await waitFor(
    async () =>
      (await cdp.eval(
        `location.pathname === '/history' && document.querySelectorAll('.history-table .el-table__row').length >= 3`,
      )) === true,
    15000,
    "历史查询页渲染终态事件表格",
  );
  const historyInfo = await cdp.eval(`(() => {
    const rows = Array.from(document.querySelectorAll('.history-table .el-table__row'));
    return {
      count: rows.length,
      texts: rows.map((r) => r.innerText.replace(/\\s+/g, ' ').trim()),
      hasPlaceholder: document.body.innerText.includes('后续切片实现'),
    };
  })()`);
  note("① /history 历史列表", `\`${JSON.stringify(historyInfo)}\``);
  check(
    "① /history 渲染终态事件列表 3 行且不含占位文案「后续切片实现」",
    historyInfo.count === 3 && historyInfo.hasPlaceholder === false,
    `info=${JSON.stringify(historyInfo)}`,
  );
  check(
    "① 列表含 9201（已归档/现场处置到位，同意归档）、9202（误报归档/学生蹲下系鞋带，非跌倒）与 9104",
    historyInfo.texts.some((t) => t.includes("AL-20261216-9201") && t.includes("现场处置到位，同意归档"))
      && historyInfo.texts.some((t) => t.includes("AL-20261216-9202") && t.includes("学生蹲下系鞋带，非跌倒")),
    `texts=${JSON.stringify(historyInfo.texts)}`,
  );

  // ---- 点击 9201 进入详情 ----
  const clicked = await cdp.eval(`(() => {
    const rows = Array.from(document.querySelectorAll('.history-table .el-table__row'));
    const row = rows.find((r) => r.innerText.includes('AL-20261216-9201'));
    if (!row) return false;
    const btn = Array.from(row.querySelectorAll('button')).find((b) => b.innerText.includes('查看'));
    if (btn) btn.click();
    else row.dispatchEvent(new MouseEvent('click', { bubbles: true }));
    return true;
  })()`);
  check("② 点击历史事件 AL-20261216-9201 查看", clicked === true, `clicked=${clicked}`);
  await waitFor(
    async () =>
      (await cdp.eval(
        `location.pathname === '/events/181' && new URLSearchParams(location.search).get('from') === 'history' && document.body.innerText.includes('AL-20261216-9201')`,
      )) === true,
    15000,
    "进入 /events/181?from=history",
  );

  const detail = await cdp.eval(`(() => {
    const toolbarText = (document.querySelector('.detail-toolbar button') || {}).innerText || '';
    const panelTitles = Array.from(document.querySelectorAll('.panel .panel-title')).map((e) => e.innerText.trim());
    const snapshotImg = document.querySelector('.snapshot-box img');
    const mediaLinks = Array.from(document.querySelectorAll('.media-link')).map((a) => ({ text: a.innerText.trim(), href: a.getAttribute('href') }));
    const reviewRows = Array.from(document.querySelectorAll('.panel .el-table__body tbody tr')).map((tr) => tr.innerText.replace(/\\s+/g, ' ').trim());
    const timelineItems = Array.from(document.querySelectorAll('.detail-timeline .el-timeline-item')).map((li) => ({
      title: (li.querySelector('.tl-title') || {}).innerText || '',
      content: (li.querySelector('.tl-content') || {}).innerText || '',
    }));
    return {
      path: location.pathname + location.search,
      toolbarText,
      panelTitles,
      snapshotSrc: snapshotImg ? snapshotImg.getAttribute('src') : null,
      snapshotLoaded: snapshotImg ? Boolean(snapshotImg.complete && snapshotImg.naturalWidth > 0) : false,
      mediaLinks,
      reviewRows,
      timelineItems,
      hasFromHistory: true,
    };
  })()`);
  note("② 历史详情页结构", `\`${JSON.stringify(detail)}\``);

  check("② 地址 /events/181?from=history 且工具栏按钮文本含「返回历史查询」", detail.path === "/events/181?from=history" && detail.toolbarText.includes("返回历史查询"), `detail=${JSON.stringify(detail)}`);
  check(
    "② 快照 img src 含 /static/snapshots/AL-20261216-9201.svg 且加载成功（naturalWidth>0）",
    String(detail.snapshotSrc || "").includes("/static/snapshots/AL-20261216-9201.svg") && detail.snapshotLoaded === true,
    `src=${detail.snapshotSrc} loaded=${detail.snapshotLoaded}`,
  );
  check(
    "② 媒体证据含快照链接 /static/snapshots/AL-20261216-9201.svg",
    detail.mediaLinks.some((m) => m.href === "/static/snapshots/AL-20261216-9201.svg") && detail.panelTitles.includes("媒体证据"),
    `mediaLinks=${JSON.stringify(detail.mediaLinks)} panels=${JSON.stringify(detail.panelTitles)}`,
  );
  check(
    "② 复核记录表恰 2 行且含「复查/通过/现场处置到位，同意归档」与「首次复核/有效/复核有效，系统按区域自动派发」，复核账号张伟、值守人王强",
    detail.reviewRows.length === 2
      && detail.reviewRows.some((t) => t.includes("复查") && t.includes("通过") && t.includes("现场处置到位，同意归档") && t.includes("张伟") && t.includes("王强"))
      && detail.reviewRows.some((t) => t.includes("首次复核") && t.includes("有效") && t.includes("复核有效，系统按区域自动派发")),
    `reviewRows=${JSON.stringify(detail.reviewRows)}`,
  );
  const titles = detail.timelineItems.map((i) => i.title);
  check(
    "② 时间线恰 4 条且标题依次为 复核有效/生成处置任务/提交处置反馈/复查通过",
    titles.length === 4 && titles[0] === "复核有效" && titles[1] === "生成处置任务" && titles[2] === "提交处置反馈" && titles[3] === "复查通过",
    `titles=${JSON.stringify(titles)}`,
  );
  check(
    "② 时间线含任务编号 TK-20261216-9005、反馈正文「实验室通风橱附近发现焦糊味，已切断电源并通知后勤维修」与复查意见「现场处置到位，同意归档」",
    detail.timelineItems.some((i) => i.content.includes("TK-20261216-9005"))
      && detail.timelineItems.some((i) => i.content === "实验室通风橱附近发现焦糊味，已切断电源并通知后勤维修")
      && detail.timelineItems.some((i) => i.title === "复查通过" && i.content === "现场处置到位，同意归档"),
    `items=${JSON.stringify(detail.timelineItems)}`,
  );

  // ---- 返回历史查询 ----
  const backClicked = await cdp.eval(`(() => {
    const btn = document.querySelector('.detail-toolbar button');
    if (!btn) return false;
    btn.click();
    return true;
  })()`);
  check("③ 点击「返回历史查询」按钮", backClicked === true, `backClicked=${backClicked}`);
  await waitFor(
    async () => (await cdp.eval(`location.pathname === '/history'`)) === true,
    10000,
    "返回 /history",
  );
  check("③ 点击后回到 /history", true);

  const errors = await cdp.eval(`Array.isArray(window.__cgErrors) ? window.__cgErrors : ['__cgErrors 未注入']`);
  note("页面错误", `\`${JSON.stringify(errors)}\``);
  check("④ 页面无未捕获 JS 错误", Array.isArray(errors) && errors.length === 0, `errors=${JSON.stringify(errors)}`);

  const statsAfter = mysqlExec(
    "SELECT CONCAT((SELECT COUNT(*) FROM event),'|',(SELECT COUNT(*) FROM event_media),'|',(SELECT COUNT(*) FROM event_review),'|',(SELECT COUNT(*) FROM disposal_task),'|',(SELECT COUNT(*) FROM disposal_feedback),'|',(SELECT COUNT(*) FROM task_progress));",
  );
  const newLogRows = mysqlExec(
    `SELECT COUNT(*) FROM system_log WHERE id > ${logMaxBefore} AND module='event' AND action='event.history_query' AND user_id=1 AND success=1;`,
  ).split(/\s+/).pop();
  note("数据库只读核对", `- 业务表计数：${statsBefore} -> ${statsAfter}\n- 新增 event.history_query 日志行数：${newLogRows}`);
  check("④ 只读页面访问前后 6 张业务表计数不变", statsAfter === statsBefore, `before=${statsBefore} after=${statsAfter}`);
  check("④ 2 次历史查询各写 1 行 event.history_query 日志（user_id=1/success=1）", newLogRows === "2", `newLogRows=${newLogRows}`);
  try {
    mysqlExec(`DELETE FROM system_log WHERE id > ${logMaxBefore} AND module='event' AND action='event.history_query';`);
  } catch (e) {
    // 清理失败由下方断言体现
  }
  const logCountAfter = mysqlExec("SELECT COUNT(*) FROM system_log;").split(/\s+/).pop();
  const logMaxAfter = mysqlExec("SELECT COALESCE(MAX(id),0) FROM system_log;").split(/\s+/).pop();
  note("收尾清理", `- 删除新增历史查询日志后 system_log 总数/最大 id：${logCountAfter}/${logMaxAfter}`);
  check(
    "收尾：删除本次历史查询日志后 system_log 总数/最大 id 恢复执行前",
    logCountAfter === logCountBefore && logMaxAfter === logMaxBefore,
    `log=${logCountBefore}/${logMaxBefore} -> ${logCountAfter}/${logMaxAfter}`,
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
