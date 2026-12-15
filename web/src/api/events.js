import request from './request'

/** 事件列表：params 支持 status/eventType/level/cameraId/startTime/endTime/keyword/page/size */
export function listEvents(params) {
  return request({ url: '/events', method: 'get', params })
}

/** 事件详情：含 media 与 reviews */
export function getEvent(id) {
  return request({ url: `/events/${id}`, method: 'get' })
}

/** 事件时间线：复核、任务、反馈按时间升序合并 */
export function getEventTimeline(id) {
  return request({ url: `/events/${id}/timeline`, method: 'get' })
}

/** 人工复核：payload 为 { result: 'valid'|'invalid', staffId?, note? } */
export function reviewEvent(id, payload) {
  return request({ url: `/events/${id}/review`, method: 'post', data: payload })
}
