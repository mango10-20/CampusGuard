// 初始字典（数据来源 docs/schema.sql 的初始数据）；区域管理切片接入 /areas 后改为接口获取
export const AREA_LABELS = {
  1: '教学楼',
  2: '实验楼',
  3: '宿舍区',
  4: '图书馆',
  5: '消防通道',
  6: '校门'
}

export const ACCOUNT_TYPE_LABELS = {
  personal: '个人账号',
  post: '岗位账号'
}

export const ROLE_LABELS = {
  admin: '系统管理员',
  guard: '安保人员',
  viewer: '普通查看'
}

export function areaName(areaId) {
  if (areaId === null || areaId === undefined) return ''
  return AREA_LABELS[areaId] || `区域 #${areaId}`
}

export function roleNames(roles) {
  return (roles || []).map((code) => ROLE_LABELS[code] || code).join(' / ')
}

// 事件类型 / 状态 / 等级 / 待派发原因（docs/05 §1，接口返回 eventLabel/statusLabel 但筛选与等级展示用本地字典）
export const EVENT_TYPE_LABELS = {
  fire: '明火',
  smoke: '烟雾',
  fall: '跌倒',
  intrusion: '禁区入侵',
  illegal_park: '违停',
  fire_lane: '通道占用'
}

export const EVENT_STATUS_LABELS = {
  pending: '待复核',
  pending_dispatch: '待派发',
  pending_accept: '待接收',
  processing: '处理中',
  pending_recheck: '待复查',
  archived: '已归档',
  false_alarm: '误报归档'
}

export const EVENT_LEVEL_LABELS = { high: '高', mid: '中', low: '低' }

export const DISPATCH_REASON_LABELS = {
  no_area: '摄像头未归属区域',
  area_disabled: '区域已停用',
  no_post_account: '区域无岗位账号'
}

export const EVENT_TYPE_OPTIONS = Object.entries(EVENT_TYPE_LABELS).map(([value, label]) => ({ value, label }))
export const EVENT_STATUS_OPTIONS = Object.entries(EVENT_STATUS_LABELS).map(([value, label]) => ({ value, label }))
export const EVENT_LEVEL_OPTIONS = Object.entries(EVENT_LEVEL_LABELS).map(([value, label]) => ({ value, label }))

// 任务状态 / 优先级 / 进度动作（docs/05 §2，接口也返回中文标签，筛选与展示用本地字典）
export const TASK_STATUS_LABELS = {
  pending_accept: '待接收',
  processing: '处理中',
  pending_recheck: '待复查',
  done: '已完成',
  cancelled: '已取消'
}
export const TASK_STATUS_OPTIONS = Object.entries(TASK_STATUS_LABELS).map(([value, label]) => ({ value, label }))
export const PRIORITY_LABELS = { high: '高', mid: '中', low: '低' }
export const PROGRESS_ACTION_LABELS = {
  create: '生成任务',
  accept: '接单',
  start: '开始处理',
  note: '进度备注',
  submit: '提交反馈',
  return: '复查退回',
  complete: '复查通过',
  cancel: '取消任务'
}

// 日志模块与动作中文名（与后端 /logs 返回的 moduleLabel/actionLabel 保持一致，用于筛选与兜底）
export const LOG_MODULE_LABELS = {
  auth: '登录认证',
  account: '账号管理',
  event: '事件复核',
  task: '处置任务',
  camera: '摄像头与规则',
  system: '系统'
}
export const LOG_MODULE_OPTIONS = Object.entries(LOG_MODULE_LABELS).map(([value, label]) => ({ value, label }))
export const LOG_ACTION_LABELS = {
  'auth.login': '登录',
  'auth.logout': '退出登录',
  'auth.password_change': '修改密码',
  'event.review': '事件复核',
  'event.history_query': '历史事件查询',
  'task.assign': '人工指派',
  'task.accept': '接单',
  'task.progress': '追加进度',
  'task.feedback': '提交处置反馈',
  'task.recheck': '复查',
  'task.cancel': '取消任务'
}

// 配置域字典（检测范围类型、模型类型与配置动作；与 docs/04 §4、后端 /logs 一致）
export const REGION_TYPE_LABELS = {
  forbidden: '禁入区',
  parking: '禁停区',
  fire_lane: '消防通道',
  monitor: '监控区'
}
export const REGION_TYPE_OPTIONS = Object.entries(REGION_TYPE_LABELS).map(([value, label]) => ({ value, label }))
export const MODEL_TYPE_LABELS = { general: '通用', special: '专项' }
export const MODEL_TYPE_OPTIONS = Object.entries(MODEL_TYPE_LABELS).map(([value, label]) => ({ value, label }))

// 配置域日志动作中文名（补齐后端 ACTION_LABELS 的 camera 模块动作）
Object.assign(LOG_ACTION_LABELS, {
  'area.create': '新增区域',
  'area.update': '修改区域',
  'area.delete': '删除区域',
  'camera.create': '新增摄像头',
  'camera.update': '修改摄像头',
  'camera.toggle': '启停分析',
  'region.create': '新增检测范围',
  'region.update': '修改检测范围',
  'region.delete': '删除检测范围',
  'rule.create': '新增规则',
  'rule.update': '修改规则',
  'rule.delete': '删除规则',
  // 账号与人员管理（与后端 logs.ACTION_LABELS 的 account 模块一致）
  'user.create': '新增账号',
  'user.update': '修改账号',
  'user.status': '启用/停用账号',
  'user.reset_password': '重置密码',
  'user.delete': '删除账号',
  'staff.create': '新增人员',
  'staff.update': '修改人员',
  'staff.status': '启用/停用人员'
})
