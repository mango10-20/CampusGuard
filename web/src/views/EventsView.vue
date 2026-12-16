<script setup>
import { onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { listEvents } from '@/api/events'
import { useRealtimeStore } from '@/store/realtime'
import {
  EVENT_LEVEL_LABELS,
  EVENT_LEVEL_OPTIONS,
  EVENT_STATUS_OPTIONS,
  EVENT_TYPE_OPTIONS
} from '@/utils/dict'
import { formatDateTime } from '@/utils/format'

const router = useRouter()
const realtime = useRealtimeStore()

// 默认展示待复核事件（UC-03）
const filters = reactive({ status: 'pending', eventType: '', level: '', keyword: '', dateRange: [] })
const page = ref(1)
const size = ref(20)
const total = ref(0)
const loading = ref(false)
const errorMessage = ref('')
const items = ref([])

function buildParams() {
  const params = { page: page.value, size: size.value }
  if (filters.status) params.status = filters.status
  if (filters.eventType) params.eventType = filters.eventType
  if (filters.level) params.level = filters.level
  if (filters.keyword && filters.keyword.trim()) params.keyword = filters.keyword.trim()
  if (Array.isArray(filters.dateRange) && filters.dateRange.length === 2) {
    params.startTime = filters.dateRange[0]
    params.endTime = filters.dateRange[1]
  }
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
    errorMessage.value = `告警列表加载失败：${e?.message || '请刷新重试'}`
  } finally {
    loading.value = false
  }
}

function handleSearch() {
  page.value = 1
  loadEvents()
}

function handleReset() {
  filters.status = 'pending'
  filters.eventType = ''
  filters.level = ''
  filters.keyword = ''
  filters.dateRange = []
  page.value = 1
  loadEvents()
}

function handlePageChange(nextPage) {
  page.value = nextPage
  loadEvents()
}

function goDetail(row) {
  router.push(`/events/${row.id}`)
}

function levelTagType(level) {
  if (level === 'high') return 'danger'
  if (level === 'mid') return 'warning'
  return 'info'
}

function statusTagType(status) {
  if (status === 'pending') return 'warning'
  if (status === 'pending_dispatch') return 'danger'
  if (status === 'pending_accept' || status === 'processing') return 'primary'
  if (status === 'pending_recheck') return 'warning'
  if (status === 'archived') return 'success'
  return 'info'
}

watch(
  () => realtime.eventsRevision,
  () => {
    loadEvents()
  }
)

onMounted(loadEvents)
</script>

<template>
  <div class="events-page">
    <section class="panel">
      <el-form :inline="true" class="filter-form" @submit.prevent="handleSearch">
        <el-form-item label="状态">
          <el-select v-model="filters.status" style="width: 136px">
            <el-option label="全部" value="" />
            <el-option v-for="o in EVENT_STATUS_OPTIONS" :key="o.value" :label="o.label" :value="o.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="类型">
          <el-select v-model="filters.eventType" placeholder="全部" clearable style="width: 136px">
            <el-option v-for="o in EVENT_TYPE_OPTIONS" :key="o.value" :label="o.label" :value="o.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="等级">
          <el-select v-model="filters.level" placeholder="全部" clearable style="width: 100px">
            <el-option v-for="o in EVENT_LEVEL_OPTIONS" :key="o.value" :label="o.label" :value="o.value" />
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
        <el-form-item label="时间">
          <el-date-picker
            v-model="filters.dateRange"
            type="datetimerange"
            value-format="YYYY-MM-DDTHH:mm:ss"
            range-separator="至"
            start-placeholder="开始时间"
            end-placeholder="结束时间"
            :unlink-panels="true"
            style="width: 360px"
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
        class="events-table"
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
        <el-table-column label="开始时间" width="166">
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
        <el-table-column label="复核人" width="88">
          <template #default="{ row }">{{ row.reviewer || '-' }}</template>
        </el-table-column>
        <el-table-column label="操作" width="80" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click.stop="goDetail(row)">查看</el-button>
          </template>
        </el-table-column>
        <template #empty>
          <span class="empty-text">暂无符合条件的告警</span>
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
.events-page {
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

.events-table {
  width: 100%;
}

.events-table :deep(.el-table__row) {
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
