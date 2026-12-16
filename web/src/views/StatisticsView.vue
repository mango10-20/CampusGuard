<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { exportStatistics, getByArea, getByType, getOverview, getTrend } from '@/api/statistics'
import MetricCards from '@/components/MetricCards.vue'
import { useAuthStore } from '@/store/auth'
import { initAreaChart, initTrendChart, initTypeChart } from '@/utils/charts'

const auth = useAuthStore()

function toDateStr(date) {
  const pad = (n) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}

function defaultRange() {
  const end = new Date()
  const start = new Date()
  start.setDate(start.getDate() - 6)
  return [toDateStr(start), toDateStr(end)]
}

const [initStart, initEnd] = defaultRange()
const startDate = ref(initStart)
const endDate = ref(initEnd)

const loading = ref(false)
const exporting = ref(false)
const errorText = ref('')
const overview = ref(null)
const trendItems = ref([])
const typeItems = ref([])
const areaItems = ref([])

const canExport = computed(() => auth.hasPermission('stat:export'))
const trendTotal = computed(() => trendItems.value.reduce((sum, item) => sum + (item.total || 0), 0))

// 打印视图用的统计区间文本，与后端 xlsx 的 range_text 口径一致
const printRange = computed(() => {
  if (!startDate.value && !endDate.value) return '全部'
  if (startDate.value && endDate.value) return `${startDate.value} ~ ${endDate.value}`
  return startDate.value || endDate.value
})

// 比率/时长格式与 xlsx 一致：一位小数百分比，无数据显示 "-"
function printRate(value) {
  if (value === null || value === undefined) return '-'
  return `${(Number(value) * 100).toFixed(1)}%`
}

function printAvg(value) {
  if (value === null || value === undefined) return '-'
  return `${Number(value).toFixed(1)} 分钟`
}

// 打印前置：日期倒置、加载中或加载失败都不打开打印界面
const canPrint = computed(
  () => canExport.value && !loading.value && !errorText.value && startDate.value <= endDate.value
)

function handlePrint() {
  if (startDate.value > endDate.value) {
    ElMessage.warning('开始日期不能晚于结束日期')
    return
  }
  if (loading.value || errorText.value || !overview.value) return
  window.print()
}

const trendEl = ref(null)
const typeEl = ref(null)
const areaEl = ref(null)
let trendChart = null
let typeChart = null
let areaChart = null

function disposeCharts() {
  if (trendChart) { trendChart.dispose(); trendChart = null }
  if (typeChart) { typeChart.dispose(); typeChart = null }
  if (areaChart) { areaChart.dispose(); areaChart = null }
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
  if (areaItems.value.length > 0 && areaEl.value) {
    areaChart = initAreaChart(areaEl.value, areaItems.value)
  }
}

function handleResize() {
  ;[trendChart, typeChart, areaChart].forEach((chart) => {
    if (chart) chart.resize()
  })
}

async function loadData() {
  if (startDate.value > endDate.value) {
    ElMessage.warning('开始日期不能晚于结束日期')
    return
  }
  loading.value = true
  errorText.value = ''
  const params = { startDate: startDate.value, endDate: endDate.value }
  try {
    const [ov, tr, bt, ba] = await Promise.all([
      getOverview(params),
      getTrend(params),
      getByType(params),
      getByArea(params)
    ])
    overview.value = ov
    trendItems.value = tr.items || []
    typeItems.value = bt.items || []
    areaItems.value = ba.items || []
    await renderCharts()
  } catch (e) {
    errorText.value = '统计数据加载失败，请稍后重试'
  } finally {
    loading.value = false
  }
}

function parseFilename(disposition) {
  if (!disposition) return ''
  const match = /filename\*?=(?:UTF-8'')?["']?([^;"']+)/i.exec(String(disposition))
  return match && match[1] ? decodeURIComponent(match[1].trim()) : ''
}

async function handleExport() {
  if (startDate.value > endDate.value) {
    ElMessage.warning('开始日期不能晚于结束日期')
    return
  }
  if (exporting.value) return
  exporting.value = true
  try {
    const response = await exportStatistics({ startDate: startDate.value, endDate: endDate.value })
    const headers = response.headers || {}
    const disposition = headers['content-disposition'] || headers['Content-Disposition'] || ''
    const fallback = `statistics_${startDate.value.replace(/-/g, '')}_${endDate.value.replace(/-/g, '')}.xlsx`
    const filename = parseFilename(disposition) || fallback
    const blob = new Blob([response.data])
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = filename
    document.body.appendChild(link)
    link.click()
    document.body.removeChild(link)
    URL.revokeObjectURL(url)
    ElMessage.success('报表已导出')
  } catch (e) {
    ElMessage.error(e?.message || '导出失败，请稍后重试')
  } finally {
    exporting.value = false
  }
}

onMounted(() => {
  window.addEventListener('resize', handleResize)
  loadData()
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', handleResize)
  disposeCharts()
})
</script>

<template>
  <div class="stats-page" v-loading="loading">
    <section class="panel filter-panel">
      <el-form :inline="true" class="filter-form" @submit.prevent="loadData">
        <el-form-item label="开始日期">
          <el-date-picker
            v-model="startDate"
            type="date"
            value-format="YYYY-MM-DD"
            format="YYYY-MM-DD"
            :clearable="false"
            placeholder="开始日期"
            style="width: 148px"
          />
        </el-form-item>
        <el-form-item label="结束日期">
          <el-date-picker
            v-model="endDate"
            type="date"
            value-format="YYYY-MM-DD"
            format="YYYY-MM-DD"
            :clearable="false"
            placeholder="结束日期"
            style="width: 148px"
          />
        </el-form-item>
        <el-form-item>
          <el-button type="primary" native-type="submit">查询</el-button>
          <el-button v-if="canExport" :loading="exporting" :disabled="exporting" @click="handleExport">
            导出报表
          </el-button>
          <el-button v-if="canExport" :disabled="loading || !!errorText" @click="handlePrint">
            打印报表
          </el-button>
        </el-form-item>
      </el-form>
    </section>

    <el-alert
      v-if="errorText"
      :title="errorText"
      type="error"
      show-icon
      :closable="false"
      class="list-error"
    />

    <MetricCards :overview="overview" />

    <section class="panel chart-panel">
      <div class="panel-title">事件趋势</div>
      <div v-if="trendTotal === 0" class="empty-text">暂无趋势数据</div>
      <div v-else ref="trendEl" class="chart-box trend-chart"></div>
    </section>

    <div class="chart-grid">
      <section class="panel chart-panel">
        <div class="panel-title">事件类型分布</div>
        <div v-if="typeItems.length === 0" class="empty-text">暂无事件数据</div>
        <div v-else ref="typeEl" class="chart-box"></div>
      </section>
      <section class="panel chart-panel">
        <div class="panel-title">区域分布</div>
        <div v-if="areaItems.length === 0" class="empty-text">暂无事件数据</div>
        <div v-else ref="areaEl" class="chart-box"></div>
      </section>
    </div>

    <!-- 打印专用视图：屏幕隐藏，浏览器打印时由 @media print 显示；复用已加载数据，不发新请求 -->
    <section v-if="overview" class="print-report">
      <h1>校园安全事件统计报表</h1>
      <p class="print-range">统计区间：{{ printRange }}</p>

      <h2>总览</h2>
      <table>
        <tbody>
          <tr><th>指标</th><th>数值</th></tr>
          <tr><td>统计区间</td><td>{{ printRange }}</td></tr>
          <tr><td>事件总数</td><td>{{ overview.totalEvents ?? 0 }}</td></tr>
          <tr><td>已复核事件数</td><td>{{ overview.reviewedEvents ?? 0 }}</td></tr>
          <tr><td>复核有效事件数</td><td>{{ overview.validEvents ?? 0 }}</td></tr>
          <tr><td>已归档事件数</td><td>{{ overview.archivedEvents ?? 0 }}</td></tr>
          <tr><td>复核有效率</td><td>{{ printRate(overview.reviewValidRate) }}</td></tr>
          <tr><td>闭环率</td><td>{{ printRate(overview.closedRate) }}</td></tr>
          <tr><td>已完成任务数</td><td>{{ overview.doneTaskCount ?? 0 }}</td></tr>
          <tr><td>平均处置时长（分钟）</td><td>{{ printAvg(overview.avgDisposalMinutes) }}</td></tr>
        </tbody>
      </table>

      <h2>按日趋势</h2>
      <table>
        <thead>
          <tr><th>日期</th><th>事件总数</th><th>复核有效</th><th>已归档</th></tr>
        </thead>
        <tbody>
          <tr v-for="item in trendItems" :key="item.date">
            <td>{{ item.date }}</td>
            <td>{{ item.total }}</td>
            <td>{{ item.valid }}</td>
            <td>{{ item.archived }}</td>
          </tr>
          <tr v-if="trendItems.length === 0"><td colspan="4" class="print-empty">暂无数据</td></tr>
        </tbody>
      </table>

      <h2>按类型分布</h2>
      <table>
        <thead>
          <tr><th>事件类型</th><th>事件类型码</th><th>事件数</th><th>占比</th></tr>
        </thead>
        <tbody>
          <tr v-for="item in typeItems" :key="item.eventType">
            <td>{{ item.eventLabel }}</td>
            <td>{{ item.eventType }}</td>
            <td>{{ item.count }}</td>
            <td>{{ printRate(item.ratio) }}</td>
          </tr>
          <tr v-if="typeItems.length === 0"><td colspan="4" class="print-empty">暂无数据</td></tr>
        </tbody>
      </table>

      <h2>按区域分布</h2>
      <table>
        <thead>
          <tr><th>责任区域</th><th>区域ID</th><th>事件数</th><th>占比</th></tr>
        </thead>
        <tbody>
          <tr v-for="item in areaItems" :key="item.areaId ?? 'none'">
            <td>{{ item.areaName }}</td>
            <td>{{ item.areaId ?? '-' }}</td>
            <td>{{ item.count }}</td>
            <td>{{ printRate(item.ratio) }}</td>
          </tr>
          <tr v-if="areaItems.length === 0"><td colspan="4" class="print-empty">暂无数据</td></tr>
        </tbody>
      </table>
    </section>
  </div>
</template>

<style scoped>
.stats-page {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.panel {
  background: #ffffff;
  border: 1px solid #e6ebf2;
  border-radius: 10px;
  padding: 16px 20px;
}

.filter-form :deep(.el-form-item) {
  margin-bottom: 0;
}

.list-error {
  margin-bottom: 0;
}

.panel-title {
  font-size: 15px;
  font-weight: 600;
  color: #16305c;
  margin-bottom: 10px;
}

.chart-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.chart-panel {
  padding-bottom: 18px;
}

.chart-box {
  width: 100%;
  height: 260px;
}

.trend-chart {
  height: 280px;
}

.empty-text {
  height: 160px;
  display: flex;
  align-items: center;
  justify-content: center;
  color: #7b8aa3;
  font-size: 13px;
}

/* 打印报表区块：屏幕上不占位，打印时由全局 @media print 显示 */
.print-report {
  display: none;
}

@media (max-width: 1100px) {
  .chart-grid {
    grid-template-columns: 1fr;
  }
}
</style>
