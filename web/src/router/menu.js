// 菜单与路由的单一数据源：路由表、侧栏渲染、权限校验都读这里
// 权限点字符串与 docs/05 §7、schema.sql 中 role.permissions 保持一致
export const MENU_ROUTES = [
  { path: '/dashboard', name: 'dashboard', title: '安全态势概览', permission: null },
  { path: '/events', name: 'events', title: '事件列表', permission: 'event:view' },
  { path: '/tasks', name: 'tasks', title: '任务中心', permission: 'task:view' },
  { path: '/history', name: 'history', title: '历史事件查询', permission: 'event:view' },
  { path: '/statistics', name: 'statistics', title: '统计报表', permission: 'stat:view' },
  { path: '/accounts', name: 'accounts', title: '账号管理', permission: 'account:view' },
  { path: '/areas', name: 'areas', title: '责任区域管理', permission: 'camera:view' },
  { path: '/staff', name: 'staff', title: '人员档案', permission: 'account:view' },
  { path: '/cameras', name: 'cameras', title: '摄像头管理', permission: 'camera:view' },
  { path: '/rules', name: 'rules', title: '检测规则配置', permission: 'rule:view' },
  { path: '/logs', name: 'logs', title: '系统日志', permission: 'log:view' }
]

export const PLACEHOLDER_DESC = '该页面将在后续切片实现'
