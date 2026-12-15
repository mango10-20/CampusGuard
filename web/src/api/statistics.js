import request from './request'

/** 统计总览：params 为 { startDate?, endDate? }（YYYY-MM-DD） */
export function getOverview(params) {
  return request({ url: '/statistics/overview', method: 'get', params })
}

/** 按日趋势：params 为 { startDate?, endDate? }（不传统计接口默认最近 7 天） */
export function getTrend(params) {
  return request({ url: '/statistics/trend', method: 'get', params })
}

/** 按事件类型分布 */
export function getByType(params) {
  return request({ url: '/statistics/by-type', method: 'get', params })
}

/** 按责任区域分布 */
export function getByArea(params) {
  return request({ url: '/statistics/by-area', method: 'get', params })
}

/** 导出统计报表 xlsx：返回完整 axios 响应（含 data Blob 与 headers 文件名） */
export function exportStatistics(params) {
  return request({
    url: '/statistics/export',
    method: 'get',
    params: { format: 'xlsx', ...params },
    responseType: 'blob',
    rawResponse: true
  })
}
