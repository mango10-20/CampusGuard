<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { getByType, getOverview, getTrend } from '@/api/statistics'
import MetricCards from '@/components/MetricCards.vue'
import { useAuthStore } from '@/store/auth'
import { initTrendChart, initTypeChart } from '@/utils/charts'
import { ACCOUNT_TYPE_LABELS, areaName, roleNames } from '@/utils/dict'

const router = useRouter()
const auth = useAuthStore()

const user = computed(() => auth.user || {})
const accountTypeLabel = computed(() => ACCOUNT_TYPE_LABELS[user.value.accountType] || '-')
const roleText = computed(() => roleNames(user.value.roles) || '-')
const areaText = computed(() => (user.value.areaId != null ? areaName(user.value.areaId) : '-'))
const staffText = computed(() => (user.value.staffId != null ? `#${user.value.staffId}` : '未绑定（操作时选择值守人）'))
const permissionCount = computed(() => (user.value.permissions || []).length)

function toDateStr(date) {
  const pad = (n) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}

function defaultRange() {
  const end = new Date()
  const start = new Date()
  start.setDate(start.getDate() - 6)
  return { startDate: toDateStr(start), endDate: toDateStr(end) }
}

const overview = ref(null)
const trendItems = ref([])
const typeItems = ref([])
const overviewError = ref('')

const trendTotal = computed(() => trendItems.value.reduce((sum, item) => sum + (item.total || 0), 0))

const trendEl = ref(null)
const typeEl = ref(null)
let trendChart = null
let typeChart = null

function disposeCharts() {
  if (trendChart) { trendChart.dispose(); trendChart = null }
  if (typeChart) { typeChart.dispose(); typeChart = null }
}

async function renderCharts() {
  await nextTick()
  disposeCharts()
  if (trendTotal.value > 0 && trendEl.value) {
    trendChart = initTrendChart(trendEl.value, trendItems.value)
  }
  if (typeItems.value.length > 0 && typeEl.value) {
    typeChart = initTypeChart(typeEl.value, typeItems.value)
  }
}

function handleResize() {
  if (trendChart) trendChart.resize()
  if (typeChart) typeChart.resize()
}

async function loadOverview() {
  overviewError.value = ''
  const params = defaultRange()
  try {
    const [ov, tr, bt] = await Promise.all([getOverview(params), getTrend(params), getByType(params)])
    overview.value = ov
    trendItems.value = tr.items || []
    typeItems.value = bt.items || []
    await renderCharts()
  } catch (e) {
    overviewError.value = '概览数据加载失败，请稍后重试'
  }
}

function goStatistics() {
  router.push('/statistics')
}

onMounted(() => {
  window.addEventListener('resize', handleResize)
  loadOverview()
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', handleResize)
  disposeCharts()
})
</script>

<template>
  <div class="dashboard">
    <section class="panel welcome-panel">
      <div class="welcome-head">
        <div class="welcome-title">欢迎回来，{{ user.realName }}</div>
        <div class="welcome-sub">当前为 CampusGuard 前端骨架版本，登录与权限菜单已可用。</div>
      </div>

      <el-alert
        v-if="auth.needSelectStaff"
        type="warning"
        :closable="false"
        show-icon
        class="staff-alert"
        title="岗位账号：复核、接单、提交反馈、复查时需选择当班值守人"
      />

      <el-descriptions :column="2" border class="user-desc">
        <el-descriptions-item label="登录账号">{{ user.username }}</el-descriptions-item>
        <el-descriptions-item label="姓名 / 岗位名">{{ user.realName }}</el-descriptions-item>
        <el-descriptions-item label="账号类型">{{ accountTypeLabel }}</el-descriptions-item>
        <el-descriptions-item label="角色">{{ roleText }}</el-descriptions-item>
        <el-descriptions-item label="所属区域">{{ areaText }}</el-descriptions-item>
        <el-descriptions-item label="绑定人员">{{ staffText }}</el-descriptions-item>
        <el-descriptions-item label="权限点数量">{{ permissionCount }}</el-descriptions-item>
        <el-descriptions-item label="部门">{{ user.dept || '-' }}</el-descriptions-item>
      </el-descriptions>
    </section>

    <section class="panel overview-panel">
      <div class="overview-head">
        <div class="panel-title">安全态势概览</div>
        <el-button size="small" type="primary" plain @click="goStatistics">查看完整统计</el-button>
      </div>

      <el-alert
        v-if="overviewError"
        :title="overviewError"
        type="error"
        show-icon
        :closable="false"
        class="overview-error"
      />

      <MetricCards :overview="overview" />

      <div class="overview-charts">
        <div class="chart-panel">
          <div class="chart-title">事件趋势</div>
          <div v-if="trendTotal === 0" class="empty-text">暂无趋势数据</div>
          <div v-else ref="trendEl" class="chart-box"></div>
        </div>
        <div class="chart-panel">
          <div class="chart-title">事件类型分布</div>
          <div v-if="typeItems.length === 0" class="empty-text">暂无事件数据</div>
          <div v-else ref="typeEl" class="chart-box"></div>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.dashboard {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.panel {
  background: #ffffff;
  border: 1px solid #e6ebf2;
  border-radius: 10px;
  padding: 20px 24px;
}

.welcome-head {
  margin-bottom: 16px;
}

.welcome-title {
  font-size: 18px;
  font-weight: 600;
  color: #16305c;
}

.welcome-sub {
  margin-top: 4px;
  font-size: 13px;
  color: #7b8aa3;
}

.staff-alert {
  margin-bottom: 16px;
}

.user-desc {
  margin-top: 4px;
}

.overview-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}

.panel-title {
  font-size: 15px;
  font-weight: 600;
  color: #16305c;
  margin-bottom: 8px;
}

.overview-head .panel-title {
  margin-bottom: 0;
}

.overview-error {
  margin-bottom: 12px;
}

.overview-charts {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
  margin-top: 14px;
}

.chart-panel {
  border: 1px solid #eef2f7;
  border-radius: 8px;
  padding: 14px 16px;
}

.chart-title {
  font-size: 14px;
  font-weight: 600;
  color: #334258;
  margin-bottom: 8px;
}

.chart-box {
  width: 100%;
  height: 240px;
}

.empty-text {
  height: 150px;
  display: flex;
  align-items: center;
  justify-content: center;
  color: #7b8aa3;
  font-size: 13px;
}

@media (max-width: 1100px) {
  .overview-charts {
    grid-template-columns: 1fr;
  }
}
</style>
