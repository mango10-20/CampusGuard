import request from './request'

/** 登录（公开接口）：成功返回 { token, expiresIn, user } */
export function login(username, password) {
  return request({ url: '/auth/login', method: 'post', data: { username, password } })
}

/** 当前用户与权限点；options 可传 skipAuthRedirect 由调用方（路由守卫）自行处理 401 */
export function getMe(options = {}) {
  return request({ url: '/auth/me', method: 'get', ...options })
}

/** 退出登录：写 system_log */
export function logout(options = {}) {
  return request({ url: '/auth/logout', method: 'post', ...options })
}

/** 修改自己的密码（本切片暂未接入页面，留给个人中心/账号切片） */
export function changePassword(oldPassword, newPassword) {
  return request({ url: '/auth/password', method: 'post', data: { oldPassword, newPassword } })
}
