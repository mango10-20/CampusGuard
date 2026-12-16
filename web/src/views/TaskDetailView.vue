<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import {
  acceptTask,
  addTaskProgress,
  cancelTask,
  getTask,
  recheckTask,
  submitTaskFeedback,
  uploadFeedbackMedia
} from '@/api/tasks'
import StaffSelectDialog from '@/components/StaffSelectDialog.vue'
import { useAuthStore } from '@/store/auth'
import { useRealtimeStore } from '@/store/realtime'
import {
  EVENT_LEVEL_LABELS,
  PRIORITY_LABELS,
  PROGRESS_ACTION_LABELS
} from '@/utils/dict'
import { formatDateTime } from '@/utils/format'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const realtime = useRealtimeStore()

const loading = ref(false)
const errorText = ref('')
const notFound = ref(false)
const task = ref(null)

const submitting = ref(false)
const progressContent = ref('')
const feedbackContent = ref('')
const feedbackResult = ref('')
const feedbackFiles = ref([])
let feedbackFileSeed = 0
const recheckNote = ref('')

const cancelDialogVisible = ref(false)
const cancelReason = ref('')

const staffDialogVisible = ref(false)
const pendingAction = ref('')

const isAssignee = computed(() => Boolean(task.value) && auth.user?.id === task.value.assigneeId)
const canAccept = computed(
  () =>
    task.value?.status === 'pending_accept' &&
    isAssignee.value &&
    auth.hasPermission('task:handle')
)
const canHandle = computed(
  () =>
    task.value?.status === 'processing' &&
    isAssignee.value &&
    auth.hasPermission('task:handle')
)
const canRecheck = computed(
  () => task.value?.status === 'pending_recheck' && auth.hasPermission('task:recheck')
)
const canCancel = computed(
  () =>
    (task.value?.status === 'pending_accept' || task.value?.status === 'processing') &&
    auth.hasPermission('task:dispatch')
)
const uploadingCount = computed(() => feedbackFiles.value.filter((item) => item.status === 'uploading').length)
const mediaPaths = computed(() =>
  feedbackFiles.value.filter((item) => item.status === 'success' && item.path).map((item) => item.path)
)

// 没有可执行操作时展示当前状态提示
const noticeText = computed(() => {
  if (!task.value) return ''
  switch (task.value.status) {
    case 'pending_accept':
      return '等待负责人接单'
    case 'processing':
      return '等待负责人处理'
    case 'pending_recheck':
      return '等待管理员复查'
    case 'done':
      return '复查通过，任务已完成'
    case 'cancelled':
      return '任务已取消'
    default:
      return ''
  }
})
const showNotice = computed(() => {
  if (!task.value) return false
  if (task.value.status === 'pending_accept') return !canAccept.value
  if (task.value.status === 'processing') return !canHandle.value
  if (task.value.status === 'pending_recheck') return !canRecheck.value
  return true
})

async function loadTask() {
  loading.value = true
  errorText.value = ''
  try {
    task.value = await getTask(route.params.id)
    notFound.value = false
  } catch (e) {
    if (e?.code === 40401) {
      notFound.value = true
      task.value = null
    } else if (e?.code === 40301) {
      ElMessage.error(e.message || '无该操作权限')
      router.replace('/tasks')
    } else {
      errorText.value = e?.message || '任务详情加载失败，请稍后重试'
    }
  } finally {
    loading.value = false
  }
}

async function handleActionError(e) {
  if (e?.code === 40901) {
    ElMessage.warning(e.message || '该任务状态已变更')
    await loadTask()
  } else {
    ElMessage.error(e?.message || '操作失败，请稍后重试')
  }
}

function clickAccept() {
  if (!canAccept.value || submitting.value) return
  if (auth.needSelectStaff) {
    pendingAction.value = 'accept'
    staffDialogVisible.value = true
    return
  }
  doAccept(null)
}

async function doAccept(staffId) {
  if (submitting.value) return
  submitting.value = true
  try {
    const payload = {}
    if (staffId !== null && staffId !== undefined) payload.staffId = staffId
    await acceptTask(task.value.id, payload)
    ElMessage.success('已接单，任务进入处理中')
    await loadTask()
  } catch (e) {
    await handleActionError(e)
  } finally {
    submitting.value = false
  }
}

async function submitProgress() {
  if (!canHandle.value || submitting.value) return
  const content = progressContent.value.trim()
  if (!content) {
    ElMessage.warning('请输入进度内容')
    return
  }
  submitting.value = true
  try {
    await addTaskProgress(task.value.id, { content })
    ElMessage.success('已追加进度')
    progressContent.value = ''
    await loadTask()
  } catch (e) {
    await handleActionError(e)
  } finally {
    submitting.value = false
  }
}

const ALLOWED_FEEDBACK_TYPES = ['image/jpeg', 'image/png', 'image/webp']
const MAX_FEEDBACK_SIZE = 5 * 1024 * 1024
const MAX_FEEDBACK_COUNT = 9

function isAllowedFeedbackFile(file) {
  const typeOk = ALLOWED_FEEDBACK_TYPES.includes(file.type)
  const extOk = /\.(jpe?g|png|webp)$/i.test(file.name || '')
  return typeOk || (!file.type && extOk)
}

function releaseFeedbackFile(item) {
  if (item?.url?.startsWith('blob:')) URL.revokeObjectURL(item.url)
}

async function onFeedbackFileChange(uploadFile) {
  const file = uploadFile?.raw
  if (!file) return
  if (!isAllowedFeedbackFile(file)) {
    ElMessage.warning('仅支持 JPG/PNG/WebP 图片')
    return
  }
  if (file.size > MAX_FEEDBACK_SIZE) {
    ElMessage.warning('单张附件不能超过 5MB')
    return
  }
  if (feedbackFiles.value.length >= MAX_FEEDBACK_COUNT) {
    ElMessage.warning('附件最多 9 个')
    return
  }
  const uid = `feedback-file-${++feedbackFileSeed}`
  feedbackFiles.value.push({
    uid,
    name: file.name,
    status: 'uploading',
    url: URL.createObjectURL(file),
    path: ''
  })
  try {
    const data = await uploadFeedbackMedia(task.value.id, file)
    const current = feedbackFiles.value.find((item) => item.uid === uid)
    if (!current) return
    releaseFeedbackFile(current)
    current.url = data.path
    current.path = data.path
    current.status = 'success'
  } catch (e) {
    const failed = feedbackFiles.value.find((item) => item.uid === uid)
    if (failed) releaseFeedbackFile(failed)
    feedbackFiles.value = feedbackFiles.value.filter((item) => item.uid !== uid)
    const tip = e?.message && e?.httpStatus && e.httpStatus < 500 ? e.message : '附件上传失败，请稍后重试'
    ElMessage.error(tip)
  }
}

function removeFeedbackFile(item) {
  releaseFeedbackFile(item)
  feedbackFiles.value = feedbackFiles.value.filter((entry) => entry.uid !== item.uid)
}

function clearFeedbackFiles() {
  feedbackFiles.value.forEach(releaseFeedbackFile)
  feedbackFiles.value = []
}

function clickFeedback() {
  if (!canHandle.value || submitting.value) return
  if (uploadingCount.value > 0) {
    ElMessage.warning('附件上传中，请稍候')
    return
  }
  if (!feedbackContent.value.trim()) {
    ElMessage.warning('请填写现场情况说明')
    return
  }
  if (auth.needSelectStaff) {
    pendingAction.value = 'feedback'
    staffDialogVisible.value = true
    return
  }
  doFeedback(null)
}

async function doFeedback(staffId) {
  if (submitting.value) return
  submitting.value = true
  try {
    const payload = { content: feedbackContent.value.trim() }
    const result = feedbackResult.value.trim()
    if (result) payload.result = result
    if (staffId !== null && staffId !== undefined) payload.staffId = staffId
    if (mediaPaths.value.length) payload.mediaPaths = mediaPaths.value
    await submitTaskFeedback(task.value.id, payload)
    ElMessage.success('已提交处置反馈，等待复查')
    feedbackContent.value = ''
    feedbackResult.value = ''
    clearFeedbackFiles()
    await loadTask()
  } catch (e) {
    await handleActionError(e)
  } finally {
    submitting.value = false
  }
}

function clickRecheck(result) {
  if (!canRecheck.value || submitting.value) return
  if (result === 'return' && !recheckNote.value.trim()) {
    ElMessage.warning('退回时必须填写复查意见')
    return
  }
  if (auth.needSelectStaff) {
    pendingAction.value = result === 'pass' ? 'recheck-pass' : 'recheck-return'
    staffDialogVisible.value = true
    return
  }
  doRecheck(result, null)
}

async function doRecheck(result, staffId) {
  if (submitting.value) return
  submitting.value = true
  try {
    const payload = { result }
    const note = recheckNote.value.trim()
    if (note) payload.note = note
    if (staffId !== null && staffId !== undefined) payload.staffId = staffId
    await recheckTask(task.value.id, payload)
    ElMessage.success(result === 'pass' ? '复查通过，事件已归档' : '已退回，任务回到处理中')
    recheckNote.value = ''
    await loadTask()
  } catch (e) {
    await handleActionError(e)
  } finally {
    submitting.value = false
  }
}

function clickCancel() {
  if (!canCancel.value || submitting.value) return
  cancelReason.value = ''
  cancelDialogVisible.value = true
}

async function confirmCancel() {
  if (submitting.value) return
  const reason = cancelReason.value.trim()
  if (!reason) {
    ElMessage.warning('请填写取消原因')
    return
  }
  submitting.value = true
  try {
    await cancelTask(task.value.id, { reason })
    ElMessage.success('任务已取消，事件已回到待派发')
    cancelDialogVisible.value = false
    cancelReason.value = ''
    await loadTask()
  } catch (e) {
    if (e?.code === 40901) cancelDialogVisible.value = false
    await handleActionError(e)
  } finally {
    submitting.value = false
  }
}

function onStaffConfirm(staff) {
  const action = pendingAction.value
  pendingAction.value = ''
  if (action === 'accept') doAccept(staff.id)
  else if (action === 'feedback') doFeedback(staff.id)
  else if (action === 'recheck-pass') doRecheck('pass', staff.id)
  else if (action === 'recheck-return') doRecheck('return', staff.id)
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

function goEvent() {
  if (task.value?.event) router.push(`/events/${task.value.event.id}`)
}

watch(
  () => [realtime.tasksRevision, realtime.eventsRevision],
  () => {
    loadTask()
  }
)

onMounted(loadTask)
</script>

<template>
  <div class="detail-page">
    <div class="detail-toolbar">
      <el-button size="small" @click="router.push('/tasks')">← 返回列表</el-button>
    </div>

    <el-alert v-if="errorText" :title="errorText" type="error" show-icon :closable="false" />

    <section v-else-if="notFound" class="panel">
      <el-empty description="资源不存在">
        <el-button type="primary" @click="router.push('/tasks')">返回任务中心</el-button>
      </el-empty>
    </section>

    <template v-else-if="task">
      <section class="panel">
        <div class="panel-head">
          <div class="panel-title">{{ task.taskNo }} · {{ task.title }}</div>
          <div class="panel-tags">
            <el-tag :type="priorityTagType(task.priority)" effect="light">
              {{ PRIORITY_LABELS[task.priority] || task.priority }}优先级
            </el-tag>
            <el-tag :type="statusTagType(task.status)">{{ task.statusLabel }}</el-tag>
            <el-tag v-if="task.overdue" type="danger" effect="dark">已超时</el-tag>
          </div>
        </div>

        <el-descriptions :column="2" border>
          <el-descriptions-item label="任务编号">{{ task.taskNo }}</el-descriptions-item>
          <el-descriptions-item label="事件编号">{{ task.eventNo }}</el-descriptions-item>
          <el-descriptions-item label="承接账号">{{ task.assigneeName || '-' }}</el-descriptions-item>
          <el-descriptions-item label="派发账号">{{ task.assignerName || '-' }}</el-descriptions-item>
          <el-descriptions-item label="实际处理人">{{ task.handlerStaffName || '-' }}</el-descriptions-item>
          <el-descriptions-item label="截止时间">{{ formatDateTime(task.deadline) }}</el-descriptions-item>
          <el-descriptions-item label="创建时间">{{ formatDateTime(task.createdAt) }}</el-descriptions-item>
          <el-descriptions-item label="接单时间">{{ formatDateTime(task.acceptedAt) }}</el-descriptions-item>
          <el-descriptions-item label="提交时间">{{ formatDateTime(task.submittedAt) }}</el-descriptions-item>
          <el-descriptions-item label="完成时间">{{ formatDateTime(task.finishedAt) }}</el-descriptions-item>
        </el-descriptions>

        <div class="task-content">
          <span class="field-label">任务内容：</span>{{ task.content || '-' }}
        </div>
      </section>

      <el-alert
        v-if="showNotice"
        :title="noticeText"
        type="info"
        show-icon
        :closable="false"
      />

      <section v-if="canAccept" class="panel action-panel">
        <div class="panel-title">接单</div>
        <div class="panel-sub">
          {{ auth.needSelectStaff ? '岗位账号：接单前需在弹窗选择当班值守人' : '个人账号：系统将自动记录当前账号绑定的操作人' }}
        </div>
        <el-button type="primary" :loading="submitting" :disabled="submitting" @click="clickAccept">
          接单
        </el-button>
      </section>

      <section v-if="canHandle" class="panel action-panel">
        <div class="panel-title">追加进度</div>
        <div class="panel-sub">进度备注沿用接单时登记的实际处理人</div>
        <el-input
          v-model="progressContent"
          type="textarea"
          :rows="2"
          maxlength="500"
          show-word-limit
          placeholder="填写进度备注（必填，最多 500 字）"
          class="form-input"
        />
        <el-button
          type="primary"
          plain
          :loading="submitting"
          :disabled="submitting"
          @click="submitProgress"
        >
          追加进度
        </el-button>
      </section>

      <section v-if="canHandle" class="panel action-panel">
        <div class="panel-title">提交处置反馈</div>
        <div class="panel-sub">提交后任务与事件进入待复查，等待管理员复查</div>
        <el-input
          v-model="feedbackContent"
          type="textarea"
          :rows="3"
          maxlength="2000"
          show-word-limit
          placeholder="现场情况说明（必填，最多 2000 字）"
          class="form-input"
        />
        <el-input
          v-model="feedbackResult"
          maxlength="64"
          placeholder="处置结果（选填，如：已现场处置）"
          class="form-input"
        />
        <div class="upload-block">
          <div class="upload-row">
            <el-upload
              class="feedback-upload"
              :show-file-list="false"
              :auto-upload="false"
              multiple
              accept="image/jpeg,image/png,image/webp"
              :on-change="onFeedbackFileChange"
            >
              <el-button :disabled="submitting">选择图片</el-button>
            </el-upload>
            <span class="upload-hint">选填，最多 9 张，支持 JPG/PNG/WebP，单张不超过 5MB</span>
          </div>
          <div v-if="feedbackFiles.length" class="upload-list">
            <div v-for="item in feedbackFiles" :key="item.uid" class="upload-item">
              <img v-if="item.url" :src="item.url" class="upload-thumb" :alt="item.name" />
              <div class="upload-meta">
                <span class="upload-name">{{ item.name }}</span>
                <div class="upload-actions">
                  <span v-if="item.status === 'uploading'" class="upload-status">上传中…</span>
                  <el-button v-else link type="danger" size="small" @click="removeFeedbackFile(item)">
                    移除
                  </el-button>
                </div>
              </div>
            </div>
          </div>
        </div>
        <el-button
          type="primary"
          :loading="submitting"
          :disabled="submitting"
          @click="clickFeedback"
        >
          提交反馈
        </el-button>
      </section>

      <section v-if="canRecheck" class="panel action-panel">
        <div class="panel-title">复查</div>
        <div class="panel-sub">
          {{ auth.needSelectStaff ? '岗位账号：提交前需选择当班值守人' : '复查通过后事件归档；退回后任务回到处理中' }}
        </div>
        <el-input
          v-model="recheckNote"
          type="textarea"
          :rows="3"
          maxlength="500"
          show-word-limit
          placeholder="复查意见（退回时必填，最多 500 字）"
          class="form-input"
        />
        <div class="action-buttons">
          <el-button
            type="primary"
            :loading="submitting"
            :disabled="submitting"
            @click="clickRecheck('pass')"
          >
            复查通过
          </el-button>
          <el-button
            type="danger"
            plain
            :loading="submitting"
            :disabled="submitting"
            @click="clickRecheck('return')"
          >
            退回
          </el-button>
        </div>
      </section>

      <section v-if="canCancel" class="panel action-panel">
        <div class="panel-title">取消任务</div>
        <div class="panel-sub">取消后任务标记为已取消，事件回到待派发，可由管理员重新指派</div>
        <el-button type="danger" plain :disabled="submitting" @click="clickCancel">
          取消任务
        </el-button>
      </section>

      <section class="panel">
        <div class="panel-title">关联事件</div>
        <div class="event-summary">
          <div class="snapshot-box">
            <el-image v-if="task.event?.snapshotUrl" :src="task.event.snapshotUrl" fit="contain" class="snapshot">
              <template #error>
                <div class="snapshot-fallback">截图加载失败</div>
              </template>
            </el-image>
            <div v-else class="snapshot-fallback">暂无截图</div>
          </div>
          <div class="event-info">
            <el-descriptions :column="1" border>
              <el-descriptions-item label="事件编号">{{ task.event?.eventNo || '-' }}</el-descriptions-item>
              <el-descriptions-item label="事件类型">{{ task.event?.eventLabel || '-' }}</el-descriptions-item>
              <el-descriptions-item label="事件等级">
                {{ EVENT_LEVEL_LABELS[task.event?.eventLevel] || task.event?.eventLevel || '-' }}
              </el-descriptions-item>
              <el-descriptions-item label="摄像头">{{ task.event?.cameraName || '-' }}</el-descriptions-item>
              <el-descriptions-item label="所属区域">{{ task.event?.regionName || '-' }}</el-descriptions-item>
              <el-descriptions-item label="事件状态">{{ task.event?.eventStatusLabel || '-' }}</el-descriptions-item>
            </el-descriptions>
            <el-button size="small" type="primary" plain class="event-link" @click="goEvent">
              查看事件详情
            </el-button>
          </div>
        </div>
      </section>

      <section class="panel">
        <div class="panel-title">处置反馈</div>
        <el-table v-if="task.feedbacks?.length" :data="task.feedbacks" size="small">
          <el-table-column label="时间" width="166">
            <template #default="{ row }">{{ formatDateTime(row.createdAt) }}</template>
          </el-table-column>
          <el-table-column label="提交账号" width="126">
            <template #default="{ row }">{{ row.submitterName || '-' }}</template>
          </el-table-column>
          <el-table-column label="值守人" width="90">
            <template #default="{ row }">{{ row.staffName || '-' }}</template>
          </el-table-column>
          <el-table-column label="处置结果" width="130">
            <template #default="{ row }">{{ row.result || '-' }}</template>
          </el-table-column>
          <el-table-column label="现场情况说明" min-width="220">
            <template #default="{ row }">{{ row.content }}</template>
          </el-table-column>
          <el-table-column label="附件" width="120">
            <template #default="{ row }">
              <template v-if="row.mediaPaths?.length">
                <a
                  v-for="(path, idx) in row.mediaPaths"
                  :key="idx"
                  :href="path"
                  target="_blank"
                  rel="noopener"
                  class="media-link"
                >
                  附件{{ idx + 1 }}
                </a>
              </template>
              <span v-else>-</span>
            </template>
          </el-table-column>
        </el-table>
        <div v-else class="empty-text">暂无处置反馈</div>
      </section>

      <section class="panel">
        <div class="panel-title">进度流水</div>
        <el-table v-if="task.progress?.length" :data="task.progress" size="small">
          <el-table-column label="时间" width="166">
            <template #default="{ row }">{{ formatDateTime(row.createdAt) }}</template>
          </el-table-column>
          <el-table-column label="动作" width="96">
            <template #default="{ row }">{{ PROGRESS_ACTION_LABELS[row.action] || row.actionLabel || row.action }}</template>
          </el-table-column>
          <el-table-column label="操作账号" width="126">
            <template #default="{ row }">{{ row.operatorName || '-' }}</template>
          </el-table-column>
          <el-table-column label="值守人" width="90">
            <template #default="{ row }">{{ row.staffName || '-' }}</template>
          </el-table-column>
          <el-table-column label="状态变化" width="150">
            <template #default="{ row }">
              <template v-if="row.toStatus">
                {{ row.fromStatusLabel || '-' }} → {{ row.toStatusLabel || row.toStatus }}
              </template>
              <span v-else>-</span>
            </template>
          </el-table-column>
          <el-table-column label="内容" min-width="200">
            <template #default="{ row }">{{ row.content || '-' }}</template>
          </el-table-column>
        </el-table>
        <div v-else class="empty-text">暂无进度记录</div>
      </section>
    </template>

    <StaffSelectDialog
      v-model="staffDialogVisible"
      :area-id="auth.user?.areaId ?? null"
      title="选择当班值守人"
      @confirm="onStaffConfirm"
    />

    <el-dialog v-model="cancelDialogVisible" title="取消任务" width="460px" append-to-body>
      <el-input
        v-model="cancelReason"
        type="textarea"
        :rows="3"
        maxlength="200"
        show-word-limit
        placeholder="取消原因（必填，最多 200 字）"
      />
      <template #footer>
        <el-button @click="cancelDialogVisible = false">返回</el-button>
        <el-button type="danger" :loading="submitting" @click="confirmCancel">确认取消</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.detail-page {
  display: flex;
  flex-direction: column;
  gap: 14px;
  max-width: 1100px;
}

.detail-toolbar {
  display: flex;
  justify-content: flex-start;
}

.panel {
  background: #ffffff;
  border: 1px solid #e6ebf2;
  border-radius: 10px;
  padding: 18px 22px;
}

.panel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 14px;
}

.panel-title {
  font-size: 15px;
  font-weight: 600;
  color: #16305c;
  margin-bottom: 10px;
}

.panel-head .panel-title {
  margin-bottom: 0;
}

.panel-sub {
  margin: -4px 0 12px;
  font-size: 13px;
  color: #7b8aa3;
}

.panel-tags {
  display: flex;
  gap: 8px;
  flex-shrink: 0;
}

.task-content {
  margin-top: 14px;
  font-size: 13px;
  color: #334258;
  line-height: 1.6;
}

.field-label {
  color: #7b8aa3;
}

.form-input {
  margin-bottom: 12px;
}

.upload-block {
  margin-bottom: 12px;
}

.upload-row {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 8px;
}

.upload-hint {
  font-size: 12px;
  color: #7b8aa3;
}

.upload-list {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
}

.upload-item {
  width: 118px;
  border: 1px solid #e6ebf2;
  border-radius: 8px;
  padding: 6px;
  background: #f8fbff;
}

.upload-thumb {
  width: 104px;
  height: 72px;
  object-fit: cover;
  border-radius: 6px;
  display: block;
  background: #eef3fa;
}

.upload-meta {
  margin-top: 6px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.upload-name {
  font-size: 12px;
  color: #334258;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.upload-actions {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 12px;
}

.upload-status {
  color: #7b8aa3;
}

.action-buttons {
  display: flex;
  gap: 10px;
}

.event-summary {
  display: grid;
  grid-template-columns: 300px 1fr;
  gap: 18px;
  align-items: start;
}

.snapshot {
  width: 100%;
  aspect-ratio: 16 / 9;
  border-radius: 8px;
  background: #0f2744;
  display: block;
}

.snapshot-fallback {
  width: 100%;
  aspect-ratio: 16 / 9;
  border-radius: 8px;
  background: #f0f4fa;
  color: #94a3b8;
  font-size: 13px;
  display: flex;
  align-items: center;
  justify-content: center;
}

.event-link {
  margin-top: 12px;
}

.media-link {
  color: #1f5eff;
  margin-right: 8px;
}

.empty-text {
  font-size: 13px;
  color: #7b8aa3;
  padding: 6px 0;
}
</style>
