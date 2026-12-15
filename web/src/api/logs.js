import request from './request'

/** 操作日志列表：params 支持 module/userId/start/end/page/size */
export function listLogs(params) {
  return request({ url: '/logs', method: 'get', params })
}
