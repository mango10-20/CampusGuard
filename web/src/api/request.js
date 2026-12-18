import axios from 'axios'

const STORAGE_KEY = 'campusguard_auth'

/** 统一业务错误：携带后端 code/message/data（docs/04 §1.2） */
export class ApiError extends Error {
  constructor({ code, message, data = null, httpStatus = 0 }) {
    super(message)
    this.name = 'ApiError'
    this.code = code
    this.data = data
    this.httpStatus = httpStatus
  }
}

const service = axios.create({
  baseURL: '/api/v1',
  timeout: 10000
})

// 请求拦截：自动携带 Authorization: Bearer <token>（登录接口无 token 时自然不带）
service.interceptors.request.use((config) => {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY)
    const token = raw ? JSON.parse(raw).token : ''
    if (token) {
      config.headers.Authorization = `Bearer ${token}`
    }
  } catch (e) {
    // 本地存储损坏按未登录处理，不阻断请求
  }
  return config
})

/** 组织响应配置：40101/40102 清登录态并跳 /login?redirect=当前路径（跳过标记由调用方显式关闭） */
function toApiError({ code, message, data, httpStatus, skipAuthRedirect }) {
  const error = new ApiError({ code, message, data, httpStatus })
  if (!skipAuthRedirect && (code === 40101 || code === 40102)) {
    // 延迟 import，避免 request 与 store/router 在模块初始化阶段循环依赖
    import('@/store/auth').then(({ useAuthStore }) => {
      useAuthStore().clear()
    })
    import('@/router').then(({ default: router }) => {
      const current = router.currentRoute.value
      if (current.path === '/login') return
      router.replace({ path: '/login', query: { redirect: current.fullPath } })
    })
  }
  return error
}

// 响应拦截：code=0 直接返回 data；否则抛 ApiError（rawResponse 用于文件下载，返回完整响应）
service.interceptors.response.use(
  (response) => {
    if (response.config?.rawResponse === true) {
      return response
    }
    const body = response.data
    if (body && body.code === 0) {
      return body.data
    }
    return Promise.reject(
      toApiError({
        code: body?.code ?? 50001,
        message: body?.message || '请求失败',
        data: body?.data ?? null,
        httpStatus: response.status,
        skipAuthRedirect: response.config?.skipAuthRedirect === true
      })
    )
  },
  async (error) => {
    const response = error.response
    if (!response) {
      // 无响应：网络断开或后端未启动
      return Promise.reject(
        new ApiError({ code: -1, message: '网络异常，请检查业务服务是否已启动', data: null, httpStatus: 0 })
      )
    }
    let body = response.data || {}
    // 文件下载（responseType=blob）失败时后端仍返回 JSON 错误，需解析出 message
    if (response.config?.rawResponse === true && typeof Blob !== 'undefined' && body instanceof Blob) {
      try {
        const parsed = JSON.parse(await body.text())
        if (parsed && typeof parsed === 'object') body = parsed
      } catch (e) {
        body = {}
      }
    }
    return Promise.reject(
      toApiError({
        code: body.code ?? 50001,
        message: body.message || `请求失败（HTTP ${response.status}）`,
        data: body.data ?? null,
        httpStatus: response.status,
        skipAuthRedirect: error.config?.skipAuthRedirect === true
      })
    )
  }
)

export default service
