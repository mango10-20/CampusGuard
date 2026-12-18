import { defineStore } from 'pinia'
import { login as loginApi, getMe as getMeApi, logout as logoutApi } from '@/api/auth'

const STORAGE_KEY = 'campusguard_auth'

/** 从 sessionStorage 恢复登录态；解析失败或格式不对按未登录处理 */
function loadStoredAuth() {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY)
    if (!raw) {
      // 旧版本把登录态放在 localStorage，新版只认当前标签的会话存储，清掉残留避免误导
      try {
        localStorage.removeItem(STORAGE_KEY)
      } catch (e) {
        // 存储不可用时忽略，登录态按未登录处理
      }
      return { token: '', user: null }
    }
    const parsed = JSON.parse(raw)
    return { token: parsed.token || '', user: parsed.user || null }
  } catch (e) {
    return { token: '', user: null }
  }
}

const stored = loadStoredAuth()

export const useAuthStore = defineStore('auth', {
  state: () => ({
    token: stored.token,
    user: stored.user
  }),
  getters: {
    isLoggedIn: (state) => Boolean(state.token),
    needSelectStaff: (state) => state.user?.needSelectStaff === true,
    hasPermission: (state) => (code) => {
      if (!code) return true
      return (state.user?.permissions || []).includes(code)
    }
  },
  actions: {
    /** token 与 user 一起持久化到 sessionStorage（键 campusguard_auth） */
    persist() {
      if (this.token && this.user) {
        sessionStorage.setItem(STORAGE_KEY, JSON.stringify({ token: this.token, user: this.user }))
      } else {
        sessionStorage.removeItem(STORAGE_KEY)
      }
    },
    setAuth(token, user) {
      this.token = token
      this.user = user
      this.persist()
    },
    async login(username, password) {
      const data = await loginApi(username, password)
      this.setAuth(data.token, data.user)
      return data.user
    },
    /** 刷新用户信息与权限点；401 由路由守卫统一处理，故关闭拦截器跳转 */
    async fetchMe() {
      const data = await getMeApi({ skipAuthRedirect: true })
      this.user = data.user
      this.persist()
      return data.user
    },
    /** 退出：接口失败也清理本地登录态 */
    async logout() {
      try {
        await logoutApi({ skipAuthRedirect: true })
      } catch (e) {
        // 后端不可用或 token 已失效时仍完成本地退出
      } finally {
        this.clear()
      }
    },
    clear() {
      this.token = ''
      this.user = null
      sessionStorage.removeItem(STORAGE_KEY)
    }
  }
})
