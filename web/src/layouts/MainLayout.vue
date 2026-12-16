<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/store/auth'
import { useRealtimeStore } from '@/store/realtime'
import { MENU_ROUTES } from '@/router/menu'
import { ACCOUNT_TYPE_LABELS, areaName, roleNames } from '@/utils/dict'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const realtime = useRealtimeStore()

function badgeFor(item) {
  if (item.name === 'events') return realtime.pendingEventCount
  if (item.name === 'tasks') return realtime.taskUnreadCount
  return 0
}

onMounted(() => {
  if (auth.token) realtime.connect()
})
onBeforeUnmount(() => {
  realtime.disconnect()
})
watch(
  () => route.path,
  (p) => {
    if (p === '/tasks' || p.startsWith('/tasks/')) realtime.clearTaskUnread()
  },
  { immediate: true }
)

// 侧栏菜单：按当前账号权限点过滤，登录即可见的项 permission 为 null
const visibleMenus = computed(() =>
  MENU_ROUTES.filter((item) => !item.permission || auth.hasPermission(item.permission))
)

// 详情页（/events/:id、/tasks/:id 等）仍高亮对应的侧栏一级菜单
const activeMenu = computed(() => {
  const prefixMatch = MENU_ROUTES.find(
    (item) => item.path !== route.path && route.path.startsWith(`${item.path}/`)
  )
  return prefixMatch ? prefixMatch.path : route.path
})

const pageTitle = computed(() => route.meta.title || '')
const accountTypeLabel = computed(() => ACCOUNT_TYPE_LABELS[auth.user?.accountType] || '账号')
const roleText = computed(() => roleNames(auth.user?.roles))
const areaText = computed(() => areaName(auth.user?.areaId))

const loggingOut = ref(false)

async function handleLogout() {
  if (loggingOut.value) return
  loggingOut.value = true
  try {
    // 接口失败也会清理本地登录态（store 内部兜底）
    await auth.logout()
    router.replace('/login')
  } finally {
    loggingOut.value = false
  }
}

function goPassword() {
  router.push('/password')
}
</script>

<template>
  <el-container class="layout">
    <el-aside width="216px" class="layout-aside">
      <div class="brand">
        <div class="brand-mark">CG</div>
        <div class="brand-text">
          <div class="brand-name">CampusGuard</div>
          <div class="brand-sub">校园安全巡检系统</div>
        </div>
      </div>
      <el-menu :default-active="activeMenu" router class="layout-menu">
        <el-menu-item v-for="item in visibleMenus" :key="item.path" :index="item.path">
          <span class="menu-title">{{ item.title }}</span>
          <span
            v-if="badgeFor(item) > 0"
            class="menu-badge"
            :data-count="badgeFor(item)"
            :title="`${badgeFor(item)} 条未处理`"
          ></span>
        </el-menu-item>
      </el-menu>
    </el-aside>

    <el-container class="layout-body">
      <el-header class="layout-header">
        <div class="header-title">{{ pageTitle }}</div>
        <div class="header-right">
          <el-tag v-if="auth.needSelectStaff" type="warning" effect="plain" class="staff-tag">
            岗位账号 · 操作时需选择值守人<template v-if="areaText">（{{ areaText }}）</template>
          </el-tag>
          <div class="user-meta">
            <div class="user-name">
              {{ auth.user?.realName }}
              <span class="user-account">@{{ auth.user?.username }}</span>
            </div>
            <div class="user-sub">{{ accountTypeLabel }} · {{ roleText }}</div>
          </div>
          <el-button size="small" @click="goPassword">修改密码</el-button>
          <el-button size="small" :loading="loggingOut" @click="handleLogout">退出登录</el-button>
        </div>
      </el-header>

      <el-main class="layout-main">
        <router-view />
      </el-main>
    </el-container>
  </el-container>
</template>

<style scoped>
.layout {
  height: 100%;
}

.layout-aside {
  display: flex;
  flex-direction: column;
  background: #ffffff;
  border-right: 1px solid #e6ebf2;
}

.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 18px 16px;
  border-bottom: 1px solid #eef2f7;
}

.brand-mark {
  width: 34px;
  height: 34px;
  border-radius: 8px;
  background: #1f5eff;
  color: #ffffff;
  font-weight: 700;
  font-size: 14px;
  display: flex;
  align-items: center;
  justify-content: center;
  letter-spacing: 0.5px;
}

.brand-name {
  font-size: 15px;
  font-weight: 700;
  color: #16305c;
  line-height: 1.2;
}

.brand-sub {
  margin-top: 2px;
  font-size: 12px;
  color: #7b8aa3;
}

.layout-menu {
  border-right: none;
  padding: 8px;
}

.layout-menu :deep(.el-menu-item) {
  height: 42px;
  line-height: 42px;
  border-radius: 6px;
  margin-bottom: 4px;
  color: #334258;
  font-size: 14px;
}

.layout-menu :deep(.el-menu-item:hover) {
  background: #f2f6ff;
  color: #1f5eff;
}

.layout-menu :deep(.el-menu-item.is-active) {
  background: #e8f0ff;
  color: #1f5eff;
  font-weight: 600;
}

.menu-title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.menu-badge {
  min-width: 18px;
  height: 18px;
  padding: 0 4px;
  margin-left: 6px;
  border-radius: 9px;
  background: #f56c6c;
  color: #ffffff;
  font-size: 10px;
  font-weight: 600;
  line-height: 18px;
  text-align: center;
  flex-shrink: 0;
}

.menu-badge::after {
  content: attr(data-count);
}

.layout-body {
  min-width: 0;
  background: #f5f7fa;
}

.layout-header {
  height: 60px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 24px;
  background: #ffffff;
  border-bottom: 1px solid #e6ebf2;
}

.header-title {
  font-size: 16px;
  font-weight: 600;
  color: #16305c;
}

.header-right {
  display: flex;
  align-items: center;
  gap: 16px;
}

.staff-tag {
  max-width: 320px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.user-meta {
  text-align: right;
  line-height: 1.3;
}

.user-name {
  font-size: 14px;
  font-weight: 600;
  color: #1f2d3d;
}

.user-account {
  margin-left: 4px;
  font-weight: 400;
  color: #8a97ab;
  font-size: 12px;
}

.user-sub {
  font-size: 12px;
  color: #7b8aa3;
}

.layout-main {
  padding: 20px 24px;
  overflow: auto;
}
</style>
