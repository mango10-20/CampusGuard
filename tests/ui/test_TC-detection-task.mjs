// TC-detection-task：摄像头页上传视频、启动检测、最近检测状态与权限边界（真实浏览器 UI）。
// 覆盖 OpenSpec detection-task / web-camera-config；打真实 :5173 / :8000。
// 运行：node tests/ui/test_TC-detection-task.mjs

import { spawn } from 'node:child_process'
import { existsSync, writeFileSync, rmSync } from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..')
const WEB = 'http://localhost:5173'
const API = 'http://127.0.0.1:8000/api/v1'
const EDGE = 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe'
const PORT = 9700 + Math.floor(Math.random() * 200)
const PROFILE = path.join(os.tmpdir(), `cg-ui-dettask-${process.pid}-${Date.now()}`)
const reportPath = path.join(ROOT, 'tests', 'reports', 'run_TC-detection-task.md')

const rows = []
let passed = 0
let failed = 0
function check(name, cond, detail = '') {
  const ok = Boolean(cond)
  ok ? passed++ : failed++
  rows.push([name, ok ? 'PASS' : 'FAIL', String(detail)])
  console.log(`${ok ? 'PASS' : 'FAIL'} ${name}${detail ? ' ' + detail : ''}`)
  return ok
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
async function waitFor(fn, timeout, desc) {
  const start = Date.now()
  while (Date.now() - start < timeout) {
    try { if (await fn()) return true } catch (e) { /* retry */ }
    await sleep(200)
  }
  throw new Error(`等待超时：${desc}`)
}

class CDP {
  constructor(wsUrl) { this.wsUrl = wsUrl; this.seq = 0; this.pending = new Map(); this.handlers = new Map() }
  on(method, fn) { if (!this.handlers.has(method)) this.handlers.set(method, []); this.handlers.get(method).push(fn) }
  async connect() {
    this.ws = new WebSocket(this.wsUrl)
    await new Promise((res, rej) => { this.ws.addEventListener('open', res, { once: true }); this.ws.addEventListener('error', rej, { once: true }) })
    this.ws.addEventListener('message', (ev) => {
      const msg = JSON.parse(ev.data)
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id); this.pending.delete(msg.id)
        msg.error ? reject(new Error(msg.error.message)) : resolve(msg.result); return
      }
      if (msg.method && this.handlers.has(msg.method)) for (const fn of this.handlers.get(msg.method)) fn(msg.params || {})
    })
  }
  send(method, params = {}) {
    const id = ++this.seq
    return new Promise((resolve, reject) => { this.pending.set(id, { resolve, reject }); this.ws.send(JSON.stringify({ id, method, params })) })
  }
  async eval(expression) {
    const r = await this.send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true })
    if (r.exceptionDetails) throw new Error(JSON.stringify(r.exceptionDetails).slice(0, 400))
    return r.result?.value
  }
  close() { try { this.ws.close() } catch (e) {} }
}

async function apiJson(url, options) {
  const res = await fetch(url, options)
  const text = await res.text()
  try { return { status: res.status, json: JSON.parse(text) } } catch (e) { return { status: res.status, json: { raw: text } } }
}
async function login(username, password) {
  const r = await apiJson(`${API}/auth/login`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ username, password }) })
  return r.json?.data?.token || ''
}
async function clickText(cdp, text, scope = 'document') {
  return cdp.eval(`(() => { const b = Array.from(${scope}.querySelectorAll('button')).find(x => x.innerText.trim() === ${JSON.stringify(text)}); if (!b) return false; b.click(); return true })()`)
}

let edge = null, cdp = null, adminToken = '', postedTaskId = null
const smallMp4 = path.join(ROOT, 'tests', 'reports', '_ui_small.mp4')

async function main() {
  adminToken = await login('admin', 'Admin@123')
  if (!check('admin 登录成功', Boolean(adminToken))) return
  // 造一个最小 mp4 文件用于上传
  const { writeFileSync: wf } = await import('node:fs')
  wf(smallMp4, Buffer.concat([Buffer.from('00000018ftypmp42', 'hex'), Buffer.alloc(100)]))
  if (!check('Edge 可执行文件存在', existsSync(EDGE), EDGE)) return

  edge = spawn(EDGE, ['--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check',
    '--disable-extensions', `--remote-debugging-port=${PORT}`, `--user-data-dir=${PROFILE}`,
    '--window-size=1440,900', 'about:blank'], { stdio: 'ignore' })
  let target = null
  await waitFor(async () => {
    const res = await fetch(`http://127.0.0.1:${PORT}/json/list`)
    const list = await res.json()
    target = list.find((t) => t.type === 'page' && t.webSocketDebuggerUrl?.startsWith('ws://'))
    return Boolean(target)
  }, 15000, '获取 CDP page')
  cdp = new CDP(target.webSocketDebuggerUrl)
  await cdp.connect()
  await cdp.send('Page.enable'); await cdp.send('Runtime.enable'); await cdp.send('DOM.enable')

  const calls = []
  cdp.on('Network.requestWillBeSent', (p) => {
    const url = p.request?.url || ''
    if ((url.includes('/video') || url.includes('/start')) && ['POST'].includes(p.request?.method)) {
      calls.push({ method: p.request.method, url })
    }
  })
  await cdp.send('Network.enable')

  // 管理员登录（前端）
  await cdp.send('Page.navigate', { url: `${WEB}/login` })
  await waitFor(() => cdp.eval(`!!document.querySelector('button.login-button')`), 15000, '登录页')
  await cdp.eval(`(() => { const s=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set; const a=document.querySelector('input[placeholder="请输入用户名"]'); s.call(a,'admin'); a.dispatchEvent(new Event('input',{bubbles:true})); const b=document.querySelector('input[placeholder="请输入密码"]'); s.call(b,'Admin@123'); b.dispatchEvent(new Event('input',{bubbles:true})); return true })()`)
  await cdp.eval(`document.querySelector('button.login-button').click()`)
  await waitFor(() => cdp.eval(`location.pathname === '/dashboard'`), 15000, '登录跳转')

  // 摄像头页
  await cdp.send('Page.navigate', { url: `${WEB}/cameras` })
  await waitFor(() => cdp.eval(`document.body.innerText.includes('摄像头管理') && document.body.innerText.includes('添加本地视频')`), 15000, '摄像头页与按钮')
  check('管理员看到添加本地视频与启动检测按钮', await cdp.eval(`document.body.innerText.includes('添加本地视频') && document.body.innerText.includes('启动检测')`))
  check('摄像头行显示最近检测列', await cdp.eval(`document.body.innerText.includes('最近检测')`))

  // 用 CDP 设置第一行隐藏的 file input
  const setOk = await cdp.eval(`(() => {
    const inp = document.querySelector('.el-table__body-wrapper input[type=file]');
    if (!inp) return false;
    window.__dettask_input = inp;
    return true;
  })()`)
  check('找到摄像头上传文件输入框', setOk === true)
  if (setOk) {
    const { nodeId } = await cdp.send('DOM.querySelector', { nodeId: (await cdp.send('DOM.getDocument')).root.nodeId, selector: '.el-table__body-wrapper input[type=file]' })
    await cdp.send('DOM.setFileInputFiles', { files: [smallMp4], nodeId })
    await sleep(2500)
    await waitFor(() => cdp.eval(`document.body.innerText.includes('视频已上传')`), 12000, '上传成功提示')
    check('上传成功有提示', await cdp.eval(`document.body.innerText.includes('视频已上传')`))
    check('POST /cameras/{id}/video 已发出', calls.some((c) => c.url.includes('/video')))
    await waitFor(() => cdp.eval(`document.body.innerText.includes('等待') || document.body.innerText.includes('排队中')`), 8000, '最近检测状态变为等待')
    // 点启动
    check('点击启动检测按钮', await clickText(cdp, '启动检测') === true)
    await waitFor(() => cdp.eval(`document.body.innerText.includes('已加入检测队列')`), 12000, '启动成功提示')
    check('启动后有「已加入检测队列」提示', await cdp.eval(`document.body.innerText.includes('已加入检测队列')`))
    check('POST /detection-tasks/{id}/start 已发出', calls.some((c) => c.url.includes('/start')))
  }

  // 岗位账号只读：同一标签清登录态后登录 post-lab（标签间登录态隔离，这里串行复用同一 CDP 连接）
  const guardToken = await login('post-lab', 'Post@123')
  check('岗位账号登录成功', Boolean(guardToken))
  await cdp.eval(`sessionStorage.removeItem('campusguard_auth')`)
  await cdp.send('Page.navigate', { url: `${WEB}/login` })
  await waitFor(() => cdp.eval(`!!document.querySelector('button.login-button')`), 15000, '岗位登录页')
  await cdp.eval(`(() => { const s=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set; const a=document.querySelector('input[placeholder="请输入用户名"]'); s.call(a,'post-lab'); a.dispatchEvent(new Event('input',{bubbles:true})); const b=document.querySelector('input[placeholder="请输入密码"]'); s.call(b,'Post@123'); b.dispatchEvent(new Event('input',{bubbles:true})); return true })()`)
  await cdp.eval(`document.querySelector('button.login-button').click()`)
  await waitFor(() => cdp.eval(`location.pathname === '/dashboard'`), 15000, '岗位登录跳转')
  await cdp.send('Page.navigate', { url: `${WEB}/cameras` })
  await waitFor(() => cdp.eval(`document.body.innerText.includes('摄像头管理')`), 15000, '岗位摄像头页')
  check('岗位账号看不到添加本地视频按钮', await cdp.eval(`!document.body.innerText.includes('添加本地视频') && !document.body.innerText.includes('启动检测')`))
  // 岗位账号直接请求任务列表只读成功
  const guarded = await apiJson(`${API}/detection-tasks`, { headers: { Authorization: `Bearer ${guardToken}` } })
  check('岗位账号读取任务列表成功（只读）', guarded.status === 200 && guarded.json?.code === 0)
}

try {
  await main()
} catch (e) {
  check('执行未抛异常', false, `${e?.name || 'Error'}: ${e?.message || e}`)
  console.error(e?.stack || String(e))
} finally {
  if (cdp) cdp.close()
  if (edge && !edge.killed) edge.kill()
  await sleep(400)
  try { rmSync(PROFILE, { recursive: true, force: true }) } catch (e) {}
  try { rmSync(smallMp4, { force: true }) } catch (e) {}
  const lines = ['# TC-detection-task UI 测试报告', '', '| 检查 | 结果 | 说明 |', '|---|---|---|']
  rows.forEach(([n, r, d]) => lines.push(`| ${n} | ${r} | ${String(d).replace(/\|/g, '\\|')} |`))
  lines.push('', `结果：${passed} PASS / ${failed} FAIL`)
  writeFileSync(reportPath, lines.join('\n') + '\n', 'utf-8')
  console.log(`REPORT=${reportPath}`)
  process.exit(failed > 0 ? 1 : 0)
}
