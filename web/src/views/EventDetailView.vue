<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { getEvent, getEventTimeline, reviewEvent } from '@/api/events'
import { assignTask } from '@/api/tasks'
import { listUsers } from '@/api/users'
import StaffSelectDialog from '@/components/StaffSelectDialog.vue'
import { useAuthStore } from '@/store/auth'
import { useRealtimeStore } from '@/store/realtime'
import { ACCOUNT_TYPE_LABELS, areaName, DISPATCH_REASON_LABELS, EVENT_LEVEL_LABELS } from '@/utils/dict'
import { formatDateTime } from '@/utils/format'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const realtime = useRealtimeStore()

// 从历史事件查询进入时，返回按钮回到 /history；默认仍回事件列表
const fromHistory = computed(() => route.query.from === 'history')
function goBack() {
  router.push(fromHistory.value ? '/history' : '/events')
}

const loading = ref(false)
const errorText = ref('')
const notFound = ref(false)
const event = ref(null)
const media = ref([])
const clipMedia = computed(() =>
  media.value.filter((m) => m.mediaType === 'clip' || /\.mp4($|\?)/i.test(m.url || ''))
)
const otherMedia = computed(() => media.value.filter((m) => !clipMedia.value.includes(m)))
const reviews = ref([])
const timeline = ref([])

const note = ref('')
const submitting = ref(false)
const resultMessage = ref('')
const resultType = ref('success')

const staffDialogVisible = ref(false)
const pendingResult = ref('')

// 人工指派（仅 pending_dispatch + task:dispatch）
const assignCandidates = ref([])
const assignCandidatesLoaded = ref(false)
const assignLoading = ref(false)
const assignError = ref('')
const selectedAssignee = ref(null)
const assigning = ref(false)

const canReview = computed(
  () => Boolean(event.value) && event.value.status === 'pending' && auth.hasPermission('event:review')
)
const canManualAssign = computed(
  () =>
    Boolean(event.value) &&
    event.value.status === 'pending_dispatch' &&
    auth.hasPermission('task:dispatch')
)

const REVIEW_TYPE_LABELS = { initial: '首次复核', recheck: '复查' }
const REVIEW_RESULT_LABELS = { valid: '有效', invalid: '误报', pass: '通过', return: '退回' }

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

async function loadDetail() {
  loading.value = true
  errorText.value = ''
  try {
    const [detail, tl] = await Promise.all([getEvent(route.params.id), getEventTimeline(route.params.id)])
    event.value = detail
    media.value = detail.media || []
    reviews.value = detail.reviews || []
    timeline.value = tl.items || []
    notFound.value = false
    // 待派发事件进入详情时加载承接账号候选（仅具备 task:dispatch 的账号）
    if (canManualAssign.value && !assignCandidatesLoaded.value) {
      loadAssignCandidates()
    }
  } catch (e) {
    if (e?.code === 40401) {
      notFound.value = true
      event.value = null
    } else if (e?.code === 40301) {
      ElMessage.error(e.message || '无该操作权限')
      router.replace('/events')
    } else {
      errorText.value = e?.message || '事件详情加载失败，请稍后重试'
    }
  } finally {
    loading.value = false
  }
}

function startReview(result) {
  if (submitting.value) return
  if (auth.needSelectStaff) {
    // 岗位账号：先弹选人框，选定值守人后再提交
    pendingResult.value = result
    staffDialogVisible.value = true
    return
  }
  submitReview(result, null)
}

function onStaffConfirm(staff) {
  submitReview(pendingResult.value, staff.id)
}

function showReviewResult(data, result) {
  if (result === 'invalid') {
    resultType.value = 'info'
    resultMessage.value = '已判定为误报归档'
    return
  }
  const dispatch = data.dispatch || {}
  if (dispatch.dispatched) {
    resultType.value = 'success'
    resultMessage.value = `已派发：任务 ${dispatch.taskNo} · 承接 ${dispatch.assigneeName}（${dispatch.areaName}）· 截止 ${formatDateTime(dispatch.deadline)}`
  } else {
    resultType.value = 'warning'
    resultMessage.value = `已转待派发：${DISPATCH_REASON_LABELS[dispatch.reason] || dispatch.reason || '待管理员指派'}`
  }
}

async function loadAssignCandidates() {
  assignLoading.value = true
  assignError.value = ''
  try {
    const data = await listUsers({ status: 1, size: 100 })
    // 仅具备 task:handle 的启用账号可承接任务
    assignCandidates.value = (data.items || []).filter((u) => (u.permissions || []).includes('task:handle'))
  } catch (e) {
    assignCandidates.value = []
    assignError.value = '承接账号加载失败，请稍后重试'
  } finally {
    assignLoading.value = false
    assignCandidatesLoaded.value = true
  }
}

function buildCandidateLabel(u) {
  const typeLabel = ACCOUNT_TYPE_LABELS[u.accountType] || u.accountType
  const areaText = u.areaId ? ` / ${u.areaName || areaName(u.areaId)}` : ''
  return `${u.realName}（${u.username} · ${typeLabel}${areaText}）`
}

async function submitAssign() {
  if (!selectedAssignee.value || assigning.value || !event.value) return
  assigning.value = true
  try {
    const data = await assignTask({ eventId: event.value.id, assigneeId: selectedAssignee.value })
    ElMessage.success(`已指派：任务 ${data.taskNo} · 承接 ${data.assigneeName}`)
    selectedAssignee.value = null
    await loadDetail()
  } catch (e) {
    if (e?.code === 40901) {
      ElMessage.warning(e.message || '该事件不在待派发状态')
      await loadDetail()
    } else {
      ElMessage.error(e?.message || '人工指派失败，请稍后重试')
    }
  } finally {
    assigning.value = false
  }
}

async function submitReview(result, staffId) {
  if (submitting.value) return
  submitting.value = true
  try {
    const payload = { result }
    if (staffId !== null && staffId !== undefined) payload.staffId = staffId
    if (note.value.trim()) payload.note = note.value.trim()
    const data = await reviewEvent(route.params.id, payload)
    showReviewResult(data, result)
    note.value = ''
    await loadDetail()
  } catch (e) {
    if (e?.code === 40901) {
      ElMessage.warning(e.message || '该事件已被他人复核')
      await loadDetail()
    } else {
      ElMessage.error(e?.message || '复核操作失败，请稍后重试')
    }
  } finally {
    submitting.value = false
  }
}

watch(
  () => realtime.eventsRevision,
  () => {
    loadDetail()
  }
)

onMounted(loadDetail)
</script>

<template>
  <div class="detail-page">
    <div class="detail-toolbar">
      <el-button size="small" @click="goBack">{{ fromHistory ? '← 返回历史查询' : '← 返回列表' }}</el-button>
    </div>

    <el-alert v-if="errorText" :title="errorText" type="error" show-icon :closable="false" />

    <section v-else-if="notFound" class="panel">
      <el-empty description="资源不存在">
        <el-button type="primary" @click="goBack">{{ fromHistory ? '返回历史查询' : '返回列表' }}</el-button>
      </el-empty>
    </section>

    <template v-else-if="event">
      <el-alert
        v-if="resultMessage"
        :title="resultMessage"
        :type="resultType"
        show-icon
        :closable="false"
        class="result-alert"
      />

      <section class="panel">
        <div class="panel-head">
          <div class="panel-title">{{ event.eventNo }}</div>
          <div class="panel-tags">
            <el-tag :type="levelTagType(event.eventLevel)" effect="light">
              {{ EVENT_LEVEL_LABELS[event.eventLevel] || event.eventLevel }}风险
            </el-tag>
            <el-tag :type="statusTagType(event.status)">{{ event.statusLabel }}</el-tag>
          </div>
        </div>

        <div class="detail-grid">
          <div class="snapshot-box">
            <el-image v-if="event.snapshotUrl" :src="event.snapshotUrl" fit="contain" class="snapshot">
              <template #error>
                <div class="snapshot-fallback">截图加载失败</div>
              </template>
            </el-image>
            <div v-else class="snapshot-fallback">暂无截图</div>
          </div>
          <el-descriptions :column="2" border>
            <el-descriptions-item label="摄像头">{{ event.cameraName || '-' }}</el-descriptions-item>
            <el-descriptions-item label="所属区域">{{ event.regionName || '-' }}</el-descriptions-item>
            <el-descriptions-item label="事件类型">{{ event.eventLabel }}</el-descriptions-item>
            <el-descriptions-item label="风险等级">{{ EVENT_LEVEL_LABELS[event.eventLevel] || event.eventLevel }}</el-descriptions-item>
            <el-descriptions-item label="开始时间">{{ formatDateTime(event.startTime) }}</el-descriptions-item>
            <el-descriptions-item label="结束时间">{{ formatDateTime(event.endTime) }}</el-descriptions-item>
            <el-descriptions-item label="持续时长">{{ event.durationSec }} 秒</el-descriptions-item>
            <el-descriptions-item label="置信度">{{ event.confidence ?? '-' }}</el-descriptions-item>
            <el-descriptions-item label="状态">{{ event.statusLabel }}</el-descriptions-item>
            <el-descriptions-item label="复核人">{{ event.reviewer || '-' }}</el-descriptions-item>
            <el-descriptions-item label="事件 ID">{{ event.id }}</el-descriptions-item>
            <el-descriptions-item label="跟踪编号">{{ event.targetId || '-' }}</el-descriptions-item>
          </el-descriptions>
        </div>
      </section>

      <section v-if="canManualAssign" class="panel assign-panel">
        <div class="panel-title">人工指派</div>
        <div class="panel-sub">待派发事件由管理员指派承接账号，指派成功后生成处置任务并进入待接收</div>
        <div class="assign-row">
          <el-select
            v-model="selectedAssignee"
            placeholder="选择承接账号"
            :loading="assignLoading"
            filterable
            style="width: 340px"
          >
            <el-option
              v-for="u in assignCandidates"
              :key="u.id"
              :label="buildCandidateLabel(u)"
              :value="u.id"
            />
          </el-select>
          <el-button
            type="primary"
            :loading="assigning"
            :disabled="!selectedAssignee || assigning || Boolean(assignError) || assignCandidates.length === 0"
            @click="submitAssign"
          >
            指派
          </el-button>
        </div>
        <div v-if="assignError" class="assign-hint assign-error">{{ assignError }}</div>
        <div v-else-if="assignCandidatesLoaded && !assignLoading && assignCandidates.length === 0" class="assign-hint">
          暂无可指派的账号
        </div>
      </section>

      <section v-if="canReview" class="panel review-panel">
        <div class="panel-title">人工复核</div>
        <div class="panel-sub">
          {{ auth.needSelectStaff ? '岗位账号：提交前需在弹窗选择当班值守人' : '个人账号：系统将自动记录当前账号绑定的操作人' }}
        </div>
        <el-input
          v-model="note"
          type="textarea"
          :rows="3"
          maxlength="500"
          show-word-limit
          placeholder="复核意见（选填，最多 500 字）"
          class="note-input"
        />
        <div class="review-actions">
          <el-button type="primary" :loading="submitting" :disabled="submitting" @click="startReview('valid')">
            复核有效
          </el-button>
          <el-button type="danger" plain :loading="submitting" :disabled="submitting" @click="startReview('invalid')">
            复核无效
          </el-button>
        </div>
      </section>

      <section v-if="media.length" class="panel">
        <div class="panel-title">媒体证据</div>
        <div v-if="clipMedia.length" class="clip-list">
          <div v-for="item in clipMedia" :key="`video-${item.id}`" class="clip-item">
            <video :src="item.url" controls preload="metadata" class="clip-player"></video>
            <div class="clip-caption">
              <span class="media-type">{{ item.mediaType }}</span>
              <span>+{{ item.offsetSec }}s</span>
              <a :href="item.url" target="_blank" rel="noopener" class="media-link">新窗口打开</a>
            </div>
          </div>
        </div>
        <ul v-if="otherMedia.length" class="media-list">
          <li v-for="item in otherMedia" :key="item.id" class="media-item">
            <span class="media-type">{{ item.mediaType }}</span>
            <a :href="item.url" target="_blank" rel="noopener" class="media-link">{{ item.path }}</a>
            <span class="media-offset">+{{ item.offsetSec }}s</span>
          </li>
        </ul>
      </section>

      <section class="panel">
        <div class="panel-title">复核记录</div>
        <el-table v-if="reviews.length" :data="reviews" size="small">
          <el-table-column label="时间" width="166">
            <template #default="{ row }">{{ formatDateTime(row.reviewedAt) }}</template>
          </el-table-column>
          <el-table-column label="类型" width="96">
            <template #default="{ row }">{{ REVIEW_TYPE_LABELS[row.reviewType] || row.reviewType }}</template>
          </el-table-column>
          <el-table-column label="结果" width="88">
            <template #default="{ row }">{{ REVIEW_RESULT_LABELS[row.result] || row.result }}</template>
          </el-table-column>
          <el-table-column label="复核账号" width="130">
            <template #default="{ row }">{{ row.reviewerName || '-' }}</template>
          </el-table-column>
          <el-table-column label="值守人" width="96">
            <template #default="{ row }">{{ row.staffName || '-' }}</template>
          </el-table-column>
          <el-table-column label="意见" min-width="160">
            <template #default="{ row }">{{ row.note || '-' }}</template>
          </el-table-column>
        </el-table>
        <div v-else class="empty-text">暂无复核记录</div>
      </section>

      <section class="panel">
        <div class="panel-title">时间线</div>
        <el-timeline v-if="timeline.length" class="detail-timeline">
          <el-timeline-item
            v-for="(item, idx) in timeline"
            :key="idx"
            :timestamp="formatDateTime(item.time)"
            placement="top"
            :type="item.type === 'review' ? 'primary' : item.type === 'task' ? 'success' : 'info'"
          >
            <div class="tl-title">{{ item.title }}</div>
            <div v-if="item.content" class="tl-content">{{ item.content }}</div>
          </el-timeline-item>
        </el-timeline>
        <div v-else class="empty-text">暂无记录</div>
      </section>
    </template>

    <StaffSelectDialog
      v-model="staffDialogVisible"
      :area-id="auth.user?.areaId ?? null"
      title="选择当班值守人"
      @confirm="onStaffConfirm"
    />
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
}

.detail-grid {
  display: grid;
  grid-template-columns: 320px 1fr;
  gap: 18px;
  align-items: start;
}

.snapshot-box {
  width: 100%;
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

.note-input {
  margin-bottom: 12px;
}

.review-actions {
  display: flex;
  gap: 10px;
}

.assign-row {
  display: flex;
  align-items: center;
  gap: 10px;
}

.assign-hint {
  margin-top: 10px;
  font-size: 13px;
  color: #7b8aa3;
}

.assign-error {
  color: #d93025;
}

.media-list {
  margin: 0;
  padding: 0;
  list-style: none;
}

.media-item {
  display: flex;
  align-items: center;
  gap: 12px;
  font-size: 13px;
  padding: 4px 0;
}

.media-type {
  padding: 1px 8px;
  border-radius: 4px;
  background: #eef4ff;
  color: #1f5eff;
  font-size: 12px;
}

.media-link {
  color: #1f5eff;
}

.media-offset {
  color: #7b8aa3;
}

.clip-list {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.clip-item {
  padding-bottom: 8px;
  border-bottom: 1px solid #edf1f7;
}

.clip-player {
  display: block;
  width: 100%;
  max-width: 720px;
  background: #000;
  border-radius: 6px;
}

.clip-caption {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 6px;
  font-size: 12px;
  color: #7b8aa3;
}

.detail-timeline {
  padding-left: 4px;
  margin-top: 6px;
}

.tl-title {
  font-size: 14px;
  font-weight: 600;
  color: #1f2d3d;
}

.tl-content {
  margin-top: 3px;
  font-size: 13px;
  color: #55657a;
  word-break: break-all;
}

.empty-text {
  font-size: 13px;
  color: #7b8aa3;
  padding: 6px 0;
}
</style>
