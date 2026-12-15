import request from './request'

/** 任务列表：params 支持 status/assigneeId/eventId/page/size */
export function listTasks(params) {
  return request({ url: '/tasks', method: 'get', params })
}

/** 任务详情：含 event 摘要、progress 进度流水与 feedbacks 处置反馈 */
export function getTask(id) {
  return request({ url: `/tasks/${id}`, method: 'get' })
}

/** 人工指派（仅待派发事件）：payload 为 { eventId, assigneeId } */
export function assignTask(payload) {
  return request({ url: '/tasks', method: 'post', data: payload })
}

/** 接单：payload 为 { staffId? }（岗位账号必填） */
export function acceptTask(id, payload = {}) {
  return request({ url: `/tasks/${id}/accept`, method: 'post', data: payload })
}

/** 追加进度备注：payload 为 { content } */
export function addTaskProgress(id, payload) {
  return request({ url: `/tasks/${id}/progress`, method: 'post', data: payload })
}

/** 提交处置反馈：payload 为 { staffId?, content, result?, mediaPaths? } */
export function submitTaskFeedback(id, payload) {
  return request({ url: `/tasks/${id}/feedback`, method: 'post', data: payload })
}

/** 复查：payload 为 { staffId?, result: 'pass'|'return', note? } */
export function recheckTask(id, payload) {
  return request({ url: `/tasks/${id}/recheck`, method: 'post', data: payload })
}
