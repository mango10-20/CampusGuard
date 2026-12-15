import request from './request'

/** 在岗人员列表（复核/接单等动作选人下拉数据源）：可按区域过滤 */
export function getStaff(areaId) {
  const params = {}
  if (areaId !== null && areaId !== undefined) params.areaId = areaId
  return request({ url: '/staff', method: 'get', params })
}
