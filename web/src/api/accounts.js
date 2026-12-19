import request from './request'

// 账号管理（/users、/roles）
export function listAccounts(params) {
  return request({ url: '/users', method: 'get', params })
}

export function getAccount(id) {
  return request({ url: `/users/${id}`, method: 'get' })
}

export function createAccount(payload) {
  return request({ url: '/users', method: 'post', data: payload })
}

export function updateAccount(id, payload) {
  return request({ url: `/users/${id}`, method: 'put', data: payload })
}

export function updateAccountStatus(id, status) {
  return request({ url: `/users/${id}/status`, method: 'patch', data: { status } })
}

/** 重置密码：不传 password 时使用后端默认初始密码 Campus@123，并置 mustChangePwd=true */
export function resetAccountPassword(id, payload = {}) {
  return request({ url: `/users/${id}/reset-password`, method: 'post', data: payload })
}

export function deleteAccount(id) {
  return request({ url: `/users/${id}`, method: 'delete' })
}

export function listRoles() {
  return request({ url: '/roles', method: 'get' })
}

// 在岗人员列表（/staff）：登录即可，只返回 enabled=1 的 {id,name}，可按 areaId 过滤
export function listStaff(params = {}) {
  return request({ url: '/staff', method: 'get', params })
}

// 人员档案（/staff）：管理列表强制带 includeDisabled=true，含离职人员
export function listStaffManage(params = {}) {
  return request({ url: '/staff', method: 'get', params: { ...params, includeDisabled: true } })
}

export function createStaff(payload) {
  return request({ url: '/staff', method: 'post', data: payload })
}

export function updateStaff(id, payload) {
  return request({ url: `/staff/${id}`, method: 'put', data: payload })
}

export function updateStaffStatus(id, enabled) {
  return request({ url: `/staff/${id}/status`, method: 'patch', data: { enabled } })
}
