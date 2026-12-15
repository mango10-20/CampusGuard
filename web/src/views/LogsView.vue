<script setup>
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { listLogs } from '@/api/logs'
import { listUsers } from '@/api/users'
import { LOG_ACTION_LABELS, LOG_MODULE_LABELS, LOG_MODULE_OPTIONS } from '@/utils/dict'
import { formatDateTime } from '@/utils/format'

const filters = reactive({ module: '', userId: '', startDate: '', endDate: '' })
const users = ref([])
const page = ref(1)
const size = ref(20)
const total = ref(0)
const loading = ref(false)
const errorMessage = ref('')
const items = ref([])

function buildParams() {
  const params = { page: page.value, size: size.value }
  if (filters.module) params.module = filters.module
  if (filters.userId !== '' && filters.userId !== null && filters.userId !== undefined) {
    params.userId = filters.userId
  }
  if (filters.startDate) params.start = `${filters.startDate}T00:00:00`
  if (filters.endDate) params.end = `${filters.endDate}T23:59:59`
  return params
}

async function loadLogs() {
  loading.value = true
  errorMessage.value = ''
  try {
    const data = await listLogs(buildParams())
    items.value = data.items || []
    total.value = data.total || 0
  } catch (e) {
    items.value = []
    total.value = 0
    errorMessage.value = '日志列表加载失败，请稍后重试'
  } finally {
    loading.value = false
  }
}

async function loadUsers() {
  try {
    const data = await listUsers({ size: 100 })
    users.value = data.items || []
  } catch (e) {
    // 操作人下拉加载失败不影响日志列表查询
    users.value = []
  }
}

function handleSearch() {
  if (filters.startDate && filters.endDate && filters.startDate > filters.endDate) {
    ElMessage.warning('开始日期不能晚于结束日期')
    return
  }
  page.value = 1
  loadLogs()
}

function handleReset() {
  filters.module = ''
  filters.userId = ''
  filters.startDate = ''
  filters.endDate = ''
  page.value = 1
  loadLogs()
}

function handlePageChange(nextPage) {
  page.value = nextPage
  loadLogs()
}

function formatDetail(detail) {
  if (detail === null || detail === undefined) return '无详情'
  if (typeof detail === 'string') return detail
  try {
    return JSON.stringify(detail, null, 2)
  } catch (e) {
    return String(detail)
  }
}

function moduleLabel(row) {
  return row.moduleLabel || LOG_MODULE_LABELS[row.module] || row.module
}

function actionLabel(row) {
  return row.actionLabel || LOG_ACTION_LABELS[row.action] || row.action
}

function targetText(row) {
  if (!row.targetType) return '-'
  return `${row.targetType}#${row.targetId ?? ''}`
}

onMounted(() => {
  loadUsers()
  loadLogs()
})
</script>

<template>
  <div class="logs-page">
    <section class="panel">
      <el-form :inline="true" class="filter-form" @submit.prevent="handleSearch">
        <el-form-item label="模块">
          <el-select v-model="filters.module" placeholder="全部" clearable style="width: 150px">
            <el-option v-for="o in LOG_MODULE_OPTIONS" :key="o.value" :label="o.label" :value="o.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="操作人">
          <el-select v-model="filters.userId" placeholder="全部" clearable filterable style="width: 170px">
            <el-option
              v-for="u in users"
              :key="u.id"
              :label="`${u.realName}（${u.username}）`"
              :value="u.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="开始日期">
          <el-date-picker
            v-model="filters.startDate"
            type="date"
            value-format="YYYY-MM-DD"
            format="YYYY-MM-DD"
            placeholder="开始日期"
            style="width: 140px"
          />
        </el-form-item>
        <el-form-item label="结束日期">
          <el-date-picker
            v-model="filters.endDate"
            type="date"
            value-format="YYYY-MM-DD"
            format="YYYY-MM-DD"
            placeholder="结束日期"
            style="width: 140px"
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
      <el-table v-loading="loading" :data="items" row-key="id" class="logs-table">
        <el-table-column type="expand" width="44">
          <template #default="{ row }">
            <div class="log-detail-wrap">
              <div class="log-detail-title">日志详情</div>
              <pre class="log-detail">{{ formatDetail(row.detail) }}</pre>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="时间" width="168">
          <template #default="{ row }">{{ formatDateTime(row.createdAt) }}</template>
        </el-table-column>
        <el-table-column label="操作人" width="120">
          <template #default="{ row }">{{ row.userName || '-' }}</template>
        </el-table-column>
        <el-table-column label="模块" width="110">
          <template #default="{ row }">{{ moduleLabel(row) }}</template>
        </el-table-column>
        <el-table-column label="动作" min-width="150">
          <template #default="{ row }">
            <div class="action-cell">
              <span>{{ actionLabel(row) }}</span>
              <span class="action-code">{{ row.action }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="对象" width="120">
          <template #default="{ row }">{{ targetText(row) }}</template>
        </el-table-column>
        <el-table-column label="IP" width="130">
          <template #default="{ row }">{{ row.ip || '-' }}</template>
        </el-table-column>
        <el-table-column label="结果" width="80">
          <template #default="{ row }">
            <el-tag :type="row.success === 1 ? 'success' : 'danger'" size="small">
              {{ row.success === 1 ? '成功' : '失败' }}
            </el-tag>
          </template>
        </el-table-column>
        <template #empty>
          <span class="empty-text">暂无日志</span>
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
.logs-page {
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

.logs-table {
  width: 100%;
}

.action-cell {
  display: flex;
  flex-direction: column;
  line-height: 1.35;
}

.action-code {
  font-size: 12px;
  color: #8a97ab;
}

.log-detail-wrap {
  padding: 6px 16px 10px 56px;
}

.log-detail-title {
  font-size: 13px;
  font-weight: 600;
  color: #334258;
  margin-bottom: 6px;
}

.log-detail {
  margin: 0;
  padding: 10px 12px;
  background: #f5f7fa;
  border-radius: 6px;
  font-size: 12px;
  line-height: 1.6;
  color: #334258;
  white-space: pre-wrap;
  word-break: break-all;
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
