<script setup>
import { onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { listEvents } from '@/api/events'
import { EVENT_LEVEL_LABELS, EVENT_TYPE_OPTIONS } from '@/utils/dict'
import { formatDateTime } from '@/utils/format'

const router = useRouter()

// 历史事件查询只允许终态：已归档 / 误报归档
const HISTORY_STATUS_OPTIONS = [
  { value: '', label: '全部终态' },
  { value: 'archived', label: '已归档' },
  { value: 'false_alarm', label: '误报归档' }
]

const filters = reactive({
  status: '',
  eventType: '',
  keyword: '',
  startDate: '',
  endDate: ''
})
const page = ref(1)
const size = ref(20)
const total = ref(0)
const loading = ref(false)
const errorMessage = ref('')
const items = ref([])

function buildParams() {
  const params = { terminal: true, page: page.value, size: size.value }
  if (filters.status) params.status = filters.status
  if (filters.eventType) params.eventType = filters.eventType
  if (filters.keyword && filters.keyword.trim()) params.keyword = filters.keyword.trim()
  if (filters.startDate) params.startTime = `${filters.startDate}T00:00:00`
  if (filters.endDate) params.endTime = `${filters.endDate}T23:59:59`
  return params
}

async function loadEvents() {
  loading.value = true
  errorMessage.value = ''
  try {
    const data = await listEvents(buildParams())
    items.value = data.items || []
    total.value = data.total || 0
  } catch (e) {
    items.value = []
    total.value = 0
    errorMessage.value = '查询超时，请缩小查询范围后重试'
  } finally {
    loading.value = false
  }
}

function handleSearch() {
  // 起始日期晚于结束日期时仅提示，不发起请求也不清空当前结果
  if (filters.startDate && filters.endDate && filters.startDate > filters.endDate) {
    ElMessage.warning('起始日期不能晚于结束日期')
    return
  }
  page.value = 1
  loadEvents()
}

function handleReset() {
  filters.status = ''
  filters.eventType = ''
  filters.keyword = ''
  filters.startDate = ''
  filters.endDate = ''
  page.value = 1
  loadEvents()
}

function handlePageChange(nextPage) {
  page.value = nextPage
  loadEvents()
}

function goDetail(row) {
  router.push({ path: `/events/${row.id}`, query: { from: 'history' } })
}

function levelTagType(level) {
  if (level === 'high') return 'danger'
  if (level === 'mid') return 'warning'
  return 'info'
}

function statusTagType(status) {
  if (status === 'archived') return 'success'
  return 'info'
}

onMounted(loadEvents)
</script>

<template>
  <div class="history-page">
    <section class="panel">
      <el-form :inline="true" class="filter-form" @submit.prevent="handleSearch">
        <el-form-item label="起始日期">
          <el-date-picker
            v-model="filters.startDate"
            type="date"
            value-format="YYYY-MM-DD"
            placeholder="起始日期"
            clearable
            style="width: 150px"
          />
        </el-form-item>
        <el-form-item label="结束日期">
          <el-date-picker
            v-model="filters.endDate"
            type="date"
            value-format="YYYY-MM-DD"
            placeholder="结束日期"
            clearable
            style="width: 150px"
          />
        </el-form-item>
        <el-form-item label="类型">
          <el-select v-model="filters.eventType" placeholder="全部" clearable style="width: 136px">
            <el-option v-for="o in EVENT_TYPE_OPTIONS" :key="o.value" :label="o.label" :value="o.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="状态">
          <el-select v-model="filters.status" style="width: 132px">
            <el-option v-for="o in HISTORY_STATUS_OPTIONS" :key="o.value" :label="o.label" :value="o.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="关键字">
          <el-input
            v-model="filters.keyword"
            placeholder="事件编号 / 摄像头"
            clearable
            style="width: 190px"
            @keyup.enter="handleSearch"
          />
        </el-form-item>
        <el-form-item>
          <el-button type="primary" native-type="submit">查询</el-button>
          <el-button @click="handleReset">重置</el-button>
        </el-form-item>
      </el-form>
    </section>

    <el-alert
      v-if="errorMessage"
      :title="errorMessage"
      type="error"
      show-icon
      :closable="false"
      class="list-error"
    />

    <section class="panel table-panel">
      <el-table
        v-loading="loading"
        :data="items"
        row-key="id"
        class="history-table"
        @row-click="goDetail"
      >
        <el-table-column label="缩略图" width="92">
          <template #default="{ row }">
            <el-image v-if="row.snapshotUrl" :src="row.snapshotUrl" fit="cover" class="thumb">
              <template #error>
                <div class="thumb-fallback">无图</div>
              </template>
            </el-image>
            <div v-else class="thumb-fallback">无图</div>
          </template>
        </el-table-column>
        <el-table-column prop="eventNo" label="事件编号" min-width="168" />
        <el-table-column prop="cameraName" label="摄像头 / 地点" min-width="188" show-overflow-tooltip />
        <el-table-column label="类型" width="96">
          <template #default="{ row }">{{ row.eventLabel }}</template>
        </el-table-column>
        <el-table-column label="等级" width="76">
          <template #default="{ row }">
            <el-tag :type="levelTagType(row.eventLevel)" size="small" effect="light">
              {{ EVENT_LEVEL_LABELS[row.eventLevel] || row.eventLevel }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="发生时间" width="166">
          <template #default="{ row }">{{ formatDateTime(row.startTime) }}</template>
        </el-table-column>
        <el-table-column label="持续" width="72">
          <template #default="{ row }">{{ row.durationSec }}s</template>
        </el-table-column>
        <el-table-column label="状态" width="96">
          <template #default="{ row }">
            <el-tag :type="statusTagType(row.status)" size="small">{{ row.statusLabel }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="处置结果" min-width="180" show-overflow-tooltip>
          <template #default="{ row }">{{ row.disposalResult || '-' }}</template>
        </el-table-column>
        <el-table-column label="复核人" width="88">
          <template #default="{ row }">{{ row.reviewer || '-' }}</template>
        </el-table-column>
        <el-table-column label="操作" width="80" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click.stop="goDetail(row)">查看</el-button>
          </template>
        </el-table-column>
        <template #empty>
          <span class="empty-text">未找到符合条件的事件记录</span>
        </template>
      </el-table>
      <div class="pager">
        <el-pagination
          background
          layout="total, prev, pager, next"
          :total="total"
          :page-size="size"
          :current-page="page"
          @current-change="handlePageChange"
        />
      </div>
    </section>
  </div>
</template>

<style scoped>
.history-page {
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

.table-panel {
  padding: 12px 16px 16px;
}

.history-table {
  width: 100%;
}

.history-table :deep(.el-table__row) {
  cursor: pointer;
}

.thumb {
  width: 60px;
  height: 38px;
  border-radius: 4px;
  display: block;
}

.thumb-fallback {
  width: 60px;
  height: 38px;
  border-radius: 4px;
  background: #f0f4fa;
  color: #94a3b8;
  font-size: 12px;
  display: flex;
  align-items: center;
  justify-content: center;
}

.empty-text {
  color: #7b8aa3;
  font-size: 13px;
}

.pager {
  display: flex;
  justify-content: flex-end;
  margin-top: 12px;
}
</style>
