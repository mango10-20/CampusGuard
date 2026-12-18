import request from './request'

// 责任区域（/areas）
export function listAreas() {
  return request({ url: '/areas', method: 'get' })
}

export function createArea(payload) {
  return request({ url: '/areas', method: 'post', data: payload })
}

export function updateArea(id, payload) {
  return request({ url: `/areas/${id}`, method: 'put', data: payload })
}

export function deleteArea(id) {
  return request({ url: `/areas/${id}`, method: 'delete' })
}

// 摄像头（/cameras）
export function listCameras() {
  return request({ url: '/cameras', method: 'get' })
}

export function createCamera(payload) {
  return request({ url: '/cameras', method: 'post', data: payload })
}

export function updateCamera(id, payload) {
  return request({ url: `/cameras/${id}`, method: 'put', data: payload })
}

/** 启停分析开关：只改 camera.enabled，不改在线状态 */
export function toggleCameraStatus(id, enabled) {
  return request({ url: `/cameras/${id}/status`, method: 'patch', data: { enabled } })
}

// 检测范围（/cameras/{id}/regions、/regions）
export function listCameraRegions(cameraId) {
  return request({ url: `/cameras/${cameraId}/regions`, method: 'get' })
}

export function createRegion(payload) {
  return request({ url: '/regions', method: 'post', data: payload })
}

export function updateRegion(id, payload) {
  return request({ url: `/regions/${id}`, method: 'put', data: payload })
}

export function deleteRegion(id) {
  return request({ url: `/regions/${id}`, method: 'delete' })
}

// 检测规则（/rules）
export function listRules(params) {
  return request({ url: '/rules', method: 'get', params })
}

export function createRule(payload) {
  return request({ url: '/rules', method: 'post', data: payload })
}

export function updateRule(id, payload) {
  return request({ url: `/rules/${id}`, method: 'put', data: payload })
}

export function deleteRule(id) {
  return request({ url: `/rules/${id}`, method: 'delete' })
}

// 模型版本（/models）
export function listModels() {
  return request({ url: '/models', method: 'get' })
}

export function getActiveModels() {
  return request({ url: '/models/active', method: 'get' })
}

// 检测任务（2026-12-18 新增）：上传视频、启动、查询
/** 给摄像头上传本地视频，新建 pending 任务；单文件 multipart，字段 file */
export function uploadCameraVideo(cameraId, file) {
  const formData = new FormData()
  formData.append('file', file)
  return request({ url: `/cameras/${cameraId}/video`, method: 'post', data: formData, timeout: 60000 })
}

/** 启动 pending 任务，置 queued */
export function startDetectionTask(taskId) {
  return request({ url: `/detection-tasks/${taskId}/start`, method: 'post' })
}

/** 任务列表，可按 cameraId 过滤，创建时间倒序 */
export function listDetectionTasks(params) {
  return request({ url: '/detection-tasks', method: 'get', params })
}
