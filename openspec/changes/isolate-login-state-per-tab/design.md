# Design

## Context

前端把登录态以 `{token, user}` 形式持久化在 `localStorage['campusguard_auth']`。`web/src/store/auth.js` 负责加载、写入和清理，`web/src/api/request.js` 的请求拦截器每请求读一次 token 塞进 `Authorization`。同源下所有标签页共享 `localStorage`，所以两个标签登不同账号时，store 内存态与拦截器读到的 token 来自不同账号，出现界面与接口权限不一致。后端 JWT 无状态，每个请求按 token 独立鉴权，本身支持多账号并发，不需要改。WebSocket 的 token 取自 auth store（`store/realtime.js`），随 store 走，也不需要单独改。

## Goals / Non-Goals

**Goals:**

- 同一浏览器多个标签页可各登各的账号，登录态与请求 token 互不覆盖。
- 改动集中在前端会话存储层，后端接口、JWT 结构、权限判定与数据库零改动。
- 现有单标签行为（刷新保持登录、退出清理、401 跳转）保持兼容，只换存储载体。

**Non-Goals:**

- 不做账号切换器或多账号管理界面。
- 不限制并发登录数量，不改变 token 8 小时有效期，不改变退出后端不吊销 token 的既有口径。
- 不改无痕窗口/多 profile 的可用性（它们仍然可用，只是不再是必需）。

## Decisions

- **用 `sessionStorage` 替换 `localStorage`，键名与值结构不变。** `sessionStorage` 按标签页隔离、刷新保留、关闭标签清除，正好匹配"同浏览器多账号"与"单标签刷新不掉登录"两个要求。键名 `campusguard_auth` 和 `{token, user}` 结构保持不变，减少测试与排障成本。
  - 备选 A：`localStorage` 存账号 map + 按标签记当前账号指针。指针仍要按标签隔离，绕回 `sessionStorage`，复杂度更高，弃用。
  - 备选 B：后端改为多会话/黑名单。后端本就按 token 独立鉴权，问题在前端共享存储，改后端是无收益的大改动，弃用。
  - 备选 C：继续用无痕窗口/多 profile。能隔离但不符合"一个浏览器直接开标签"的目标，且演示时易忘，弃用。
- **store 是唯一写入口，拦截器只读。** `auth.js` 的 `loadStoredAuth`、`persist`、`clear` 三处改为 `sessionStorage`；`request.js` 请求拦截器改为从 `sessionStorage` 读 token。401/40102 的清理仍调用 store 的 `clear()`，天然只清当前标签。
- **测试断言同步替换。** 写死 `localStorage.campusguard_auth` 的 UI 用例改为断言 `sessionStorage.campusguard_auth`；走查脚本里清登录态的 `localStorage.removeItem` / `localStorage.clear` 同步改为 `sessionStorage`；新增一条双标签隔离用例验证核心行为。
- **文档只改口径，不改接口契约。** `docs/04` 的接口与错误码不涉及前端存储，不改；`docs/10`、`docs/11` 中"单登录态、不要用两个标签"的说明改为"按标签隔离、可直接开两个标签"。
- **主规范里的存储表述同步修正。** `web-shell` 的失效处理/刷新恢复与 `web-password` 的改密清态/失败保持原本写死 `localStorage`，实施时补 delta 改为当前标签 `sessionStorage`，保证归档合并后主规范不与可达行为冲突。

## Risks / Trade-offs

- [关闭标签即丢登录态] → 这是 `sessionStorage` 的固有行为，也是隔离的前提；演示时保持标签打开即可，需要长期在线仍可用浏览器记住密码或多 profile。
- [旧 `localStorage` 残留] → 升级后旧键不再被读取，首次进入按未登录处理跳 `/login`；apply 阶段清理该键避免残留误导，无数据风险（token 可重新登录获取）。
- [测试漏改导致误判] → 用全量回归覆盖：所有 UI 用例断言改完后再跑 `run_all`，并新增双标签隔离用例做正向验证。
- [两个标签操作同一业务数据] → 本变更只隔离登录态，不解决业务并发写冲突；该类问题沿用既有 `eventKey` 幂等与 409 状态冲突口径，不在本次范围。

## Migration Plan

- 无需数据库迁移或后端发布：只改前端源码与测试、文档。
- 部署：前端重新构建或 Vite 热更新即可生效。
- 回滚：恢复 `web/src/store/auth.js` 与 `web/src/api/request.js` 的存储读写为 `localStorage`，测试与文档断言一并回滚。
