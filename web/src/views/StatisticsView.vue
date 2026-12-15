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

@media (max-width: 1100px) {
  .chart-grid {
    grid-template-columns: 1fr;
  }
}
</style>
