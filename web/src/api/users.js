import request from './request'

/** 账号列表（只读，需 account:view）：params 支持 keyword/role/status/accountType/page/size */
export function listUsers(params) {
  return request({ url: '/users', method: 'get', params })
}
