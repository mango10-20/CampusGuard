import { createRouter, createWebHistory } from 'vue-router'
import { ElMessage } from 'element-plus'
import { MENU_ROUTES } from './menu'
import MainLayout from '@/layouts/MainLayout.vue'
import LoginView from '@/views/LoginView.vue'
import DashboardView from '@/views/DashboardView.vue'
import PlaceholderView from '@/views/PlaceholderView.vue'
import PasswordView from '@/views/PasswordView.vue'
import EventsView from '@/views/EventsView.vue'
import EventDetailView from '@/views/EventDetailView.vue'
import TasksView from '@/views/TasksView.vue'
import TaskDetailView from '@/views/TaskDetailView.vue'
import StatisticsView from '@/views/StatisticsView.vue'
import LogsView from '@/views/LogsView.vue'
import AreasView from '@/views/AreasView.vue'
import CamerasView from '@/views/CamerasView.vue'
import RulesView from '@/views/RulesView.vue'
import AccountsView from '@/views/AccountsView.vue'
import StaffView from '@/views/StaffView.vue'
import HistoryView from '@/views/HistoryView.vue'
import { useAuthStore } from '@/store/auth'

// 菜单表生成主布局子路由：未注册真实视图的菜单项落到占位视图
const VIEW_BY_NAME = {
  dashboard: DashboardView,
  events: EventsView,
  tasks: TasksView,
  statistics: StatisticsView,
  logs: LogsView,
  areas: AreasView,
  cameras: CamerasView,
  rules: RulesView,
  accounts: AccountsView,
  staff: StaffView,
  history: HistoryView
}
const menuChildren = MENU_ROUTES.map((item) => ({
  path: item.path.replace(/^\//, ''),
  name: item.name,
  component: VIEW_BY_NAME[item.name] || PlaceholderView,
  meta: { title: item.title, permission: item.permission }
}))

const routes = [
  { path: '/login', name: 'login', component: LoginView, meta: { public: true } },
  {
    path: '/',
    component: MainLayout,
    redirect: '/dashboard',
    children: [
      ...menuChildren,
      // 事件详情页（UC-03/04）：不进侧栏，需 event:view
      {
        path: 'events/:id',
        name: 'event-detail',
        component: EventDetailView,
        meta: { title: '事件详情', permission: 'event:view' }
      },
      // 任务详情页（UC-11/12）：不进侧栏，需 task:view
      {
        path: 'tasks/:id',
        name: 'task-detail',
        component: TaskDetailView,
        meta: { title: '任务详情', permission: 'task:view' }
      },
      // 修改密码页（UC-02）：登录即可访问，不进入侧栏菜单
      {
        path: 'password',
        name: 'password',
        component: PasswordView,
        meta: { title: '修改密码', permission: null }
      }
    ]
  },
  { path: '/:pathMatch(.*)*', redirect: '/dashboard' }
]

const router = createRouter({
  history: createWebHistory(),
  routes
})

// 每次页面加载只做一次 /auth/me 校验；登录成功时由登录页调用 markBootstrapped 跳过重复校验
let bootstrapped = false

export function markBootstrapped() {
  bootstrapped = true
}

router.beforeEach(async (to) => {
  const auth = useAuthStore()

  if (to.meta.public) {
    // 已登录访问 /login 直接回首页
    return auth.isLoggedIn ? { path: '/dashboard' } : true
  }

  if (!auth.isLoggedIn) {
    return { path: '/login', query: { redirect: to.fullPath } }
  }

  if (!bootstrapped) {
    try {
      // 刷新页面后回查账号与权限点；停用/失效的 token 在这里被拦下
      await auth.fetchMe()
      bootstrapped = true
    } catch (e) {
      auth.clear()
      return { path: '/login', query: { redirect: to.fullPath } }
    }
  }

  // 重置密码后 mustChangePwd=true：除 /password 外一律强制先去改密
  if (auth.user?.mustChangePwd && to.path !== '/password') {
    return { path: '/password', query: { forced: '1' } }
  }

  if (to.meta.permission && !auth.hasPermission(to.meta.permission)) {
    ElMessage.warning('无该页面访问权限')
    return { path: '/dashboard' }
  }

  return true
})

export default router
