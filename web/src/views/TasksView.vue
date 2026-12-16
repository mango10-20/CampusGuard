<script setup>
import { onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { listTasks } from '@/api/tasks'
import { useRealtimeStore } from '@/store/realtime'
import { PRIORITY_LABELS, TASK_STATUS_OPTIONS } from '@/utils/dict'
import { formatDateTime } from '@/utils/format'

const router = useRouter()
const realtime = useRealtimeStore()

// 默认展示全部任务，按创建时间倒序（接口默认排序）
const filters = reactive({ status: '' })
const page = ref(1)
const size = ref(20)
const total = ref(0)
const loading = ref(false)
const errorMessage = ref('')
const items = ref([])

function buildParams() {
  const params = { page: page.value, size: size.value }
  if (filters.status) params.status = filters.status
  return params
}

async function loadTasks() {
  loading.value = true
  errorMessage.value = ''
  try {
    const data = await listTasks(buildParams())
    items.value = data.items || []
    total.value = data.total || 0
  } catch (e) {
    items.value = []
    total.value = 0
    errorMessage.value = '任务列表加载失败，请稍后重试'
  } finally {
    loading.value = false
  }
}

function handleSearch() {
  page.value = 1
  loadTasks()
}

function handlePageChange(nextPage) {
  page.value = nextPage
  loadTasks()
}

function goDetail(row) {
  router.push(`/tasks/${row.id}`)
}

function priorityTagType(priority) {
  if (priority === 'high') return 'danger'
  if (priority === 'mid') return 'warning'
  return 'info'
}

function statusTagType(status) {
  if (status === 'pending_accept') return 'warning'
  if (status === 'processing') return 'primary'
  if (status === 'pending_recheck') return 'warning'
  if (status === 'done') return 'success'
  return 'info'
}

watch(
  () => realtime.tasksRevision,
  () => {
    loadTasks()
  }
)

onMounted(loadTasks)
</script>

<template>
  <div class="tasks-page">
    <section class="panel">
      <el-form :inline="true" class="filter-form" @submit.prevent="handleSearch">
        <el-form-item label="状态">
          <el-select v-model="filters.status" style="width: 148px">
            <el-option label="全部" value="" />
            <el-option v-for="o in TASK_STATUS_OPTIONS" :key="o.value" :label="o.label" :value="o.value" />
          </el-select>
        </el-form-item>
        <el-form-item>
          <el-button type="primary" native-type="submit">查询</el-button>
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
        class="tasks-table"
        @row-click="goDetail"
      >
        <el-table-column prop="taskNo" label="任务编号" width="172" />
        <el-table-column prop="title" label="标题" min-width="220" show-overflow-tooltip />
        <el-table-column prop="eventNo" label="事件编号" width="168" />
        <el-table-column label="优先级" width="84">
          <template #default="{ row }">
            <el-tag :type="priorityTagType(row.priority)" size="small" effect="light">
              {{ PRIORITY_LABELS[row.priority] || row.priority }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="承接账号" width="128">
          <template #default="{ row }">{{ row.assigneeName || '-' }}</template>
        </el-table-column>
        <el-table-column label="处理人" width="90">
          <template #default="{ row }">{{ row.handlerStaffName || '-' }}</template>
        </el-table-column>
        <el-table-column label="截止时间" width="190">
          <template #default="{ row }">
            <span :class="{ 'overdue-text': row.overdue }">{{ formatDateTime(row.deadline) }}</span>
            <el-tag v-if="row.overdue" type="danger" size="small" class="overdue-tag">已超时</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="96">
          <template #default="{ row }">
            <el-tag :type="statusTagType(row.status)" size="small">{{ row.statusLabel }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="80" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click.stop="goDetail(row)">查看</el-button>
          </template>
        </el-table-column>
        <template #empty>
          <span class="empty-text">暂无任务</span>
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
.tasks-page {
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

.tasks-table {
  width: 100%;
}

.tasks-table :deep(.el-table__row) {
  cursor: pointer;
}

.overdue-text {
  color: #d93025;
  font-weight: 600;
}

.overdue-tag {
  margin-left: 6px;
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
