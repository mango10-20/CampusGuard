<script setup>
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import RegionDialog from '@/components/RegionDialog.vue'
import {
  createCamera, listAreas, listCameras, listDetectionTasks,
  startDetectionTask, toggleCameraStatus, updateCamera, uploadCameraVideo
} from '@/api/config'
import { useAuthStore } from '@/store/auth'
import { formatDateTime } from '@/utils/format'

const auth = useAuthStore()
const canManage = computed(() => auth.hasPermission('camera:manage'))

const loading = ref(false)
const errorMessage = ref('')
const items = ref([])
const areas = ref([])
const areasError = ref('')
const togglingId = ref(null)

const dialogVisible = ref(false)
const dialogTitle = ref('新增摄像头')
const editingId = ref(null)
const submitting = ref(false)
const formError = ref('')
const formRef = ref(null)
const form = reactive({
  code: '',
  name: '',
  areaId: 0,
  scene: '',
  sourceType: 1,
  sourcePath: '',
  detectPath: '',
  fpsOriginal: 25
})

const formRules = {
  code: [
    { required: true, message: '请输入摄像头编号', trigger: 'blur' },
    { max: 32, message: '摄像头编号最多 32 个字符', trigger: 'blur' }
  ],
  name: [
    { required: true, message: '请输入摄像头名称', trigger: 'blur' },
    { max: 64, message: '摄像头名称最多 64 个字符', trigger: 'blur' }
  ],
  scene: [{ max: 32, message: '场景类型最多 32 个字符', trigger: 'blur' }],
  sourcePath: [{ max: 255, message: '原始素材路径最多 255 个字符', trigger: 'blur' }],
  detectPath: [{ max: 255, message: '检测版素材路径最多 255 个字符', trigger: 'blur' }]
}

const regionDialogVisible = ref(false)
const regionCamera = ref(null)

// 检测任务：每路最近一次状态 + 轮询
const taskByCamera = reactive({})   // cameraId -> 最近一条任务
const uploadingId = ref(null)       // 正在上传的摄像头 id
const startingId = ref(null)        // 正在启动的摄像头 id
const STATUS_LABEL = {
  pending: '等待', queued: '排队中', running: '检测中', done: '完成', failed: '失败'
}
let taskPollTimer = null

async function loadLatestTasks() {
  try {
    const tasks = (await listDetectionTasks()) || []
    // 后端按创建时间倒序，每个摄像头第一条即最新任务
    for (const t of tasks) {
      if (taskByCamera[t.cameraId] === undefined || taskByCamera[t.cameraId].taskId < t.taskId) {
        taskByCamera[t.cameraId] = t
      }
    }
    // 轮询不回退：若某摄像头任务列表更新，按最新 status 覆盖显示
    for (const t of tasks) {
      if (taskByCamera[t.cameraId]?.taskId === t.taskId) taskByCamera[t.cameraId] = t
    }
  } catch (e) {
    // 轮询失败保留上次显示值，不打断摄像头列表
  }
}

function taskSummary(cameraId) {
  const t = taskByCamera[cameraId]
  if (!t) return '未检测'
  const label = STATUS_LABEL[t.status] || t.status
  if (t.status === 'done') return `完成 · 检出 ${t.eventCount} 条`
  if (t.status === 'failed') return `失败${t.errorMessage ? ' · ' + t.errorMessage : ''}`
  return label
}

async function handleUploadRequest(row, options) {
  if (!canManage.value) return
  uploadingId.value = row.id
  try {
    const data = await uploadCameraVideo(row.id, options.file)
    taskByCamera[row.id] = {
      cameraId: row.id, taskId: data.taskId, status: data.status || 'pending',
      eventCount: 0, errorMessage: null
    }
    ElMessage.success('视频已上传，点「启动检测」开始')
    options.onSuccess?.(data)
  } catch (e) {
    ElMessage.error(e?.message || '上传失败')
    options.onError?.(e)
  } finally {
    uploadingId.value = null
  }
}

async function handleStart(row) {
  if (!canManage.value || startingId.value) return
  const latest = taskByCamera[row.id]
  if (!latest || latest.taskId == null) {
    ElMessage.warning('请先给该摄像头上传视频')
    return
  }
  if (latest.status === 'queued' || latest.status === 'running') {
    ElMessage.warning('该摄像头已有任务在队列或检测中')
    return
  }
  if (latest.status === 'done' || latest.status === 'failed' || latest.status !== 'pending') {
    ElMessage.warning('当前任务不能重复启动，请先上传新视频')
    return
  }
  startingId.value = row.id
  try {
    const data = await startDetectionTask(latest.taskId)
    taskByCamera[row.id] = { ...taskByCamera[row.id], status: data.status || 'queued' }
    ElMessage.success('已加入检测队列')
  } catch (e) {
    if (e?.code === 40901) ElMessage.warning('该任务已启动或状态不允许')
    else ElMessage.error(e?.message || '启动失败')
  } finally {
    startingId.value = null
  }
}

async function loadCameras() {
  loading.value = true
  errorMessage.value = ''
  try {
    items.value = (await listCameras()) || []
  } catch (e) {
    items.value = []
    errorMessage.value = `摄像头列表加载失败：${e?.message || '请稍后重试'}`
  } finally {
    loading.value = false
  }
}

async function loadAreas() {
  areasError.value = ''
  try {
    areas.value = (await listAreas()) || []
  } catch (e) {
    areas.value = []
    areasError.value = `区域列表加载失败：${e?.message || '仅可选择未归属区域'}`
  }
}

function openCreate() {
  editingId.value = null
  dialogTitle.value = '新增摄像头'
  form.code = ''
  form.name = ''
  form.areaId = 0
  form.scene = ''
  form.sourceType = 1
  form.sourcePath = ''
  form.detectPath = ''
  form.fpsOriginal = 25
  formError.value = ''
  dialogVisible.value = true
  formRef.value?.clearValidate?.()
  if (!areas.value.length) loadAreas()
}

function openEdit(row) {
  editingId.value = row.id
  dialogTitle.value = '编辑摄像头'
  form.code = row.code
  form.name = row.name
  form.areaId = row.areaId ?? 0
  form.scene = row.scene || ''
  form.sourceType = row.sourceType ?? 1
  form.sourcePath = row.sourcePath || ''
  form.detectPath = row.detectPath || ''
  form.fpsOriginal = row.fpsOriginal ?? 25
  formError.value = ''
  dialogVisible.value = true
  formRef.value?.clearValidate?.()
  if (!areas.value.length) loadAreas()
}

async function submitForm() {
  if (!formRef.value) return
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) return
  submitting.value = true
  formError.value = ''
  const payload = {
    code: form.code.trim(),
    name: form.name.trim(),
    areaId: form.areaId === 0 ? null : form.areaId,
    scene: form.scene.trim() || null,
    sourceType: form.sourceType,
    sourcePath: form.sourcePath.trim() || null,
    detectPath: form.detectPath.trim() || null,
    fpsOriginal: Number(form.fpsOriginal)
  }
  try {
    const saved = editingId.value ? await updateCamera(editingId.value, payload) : await createCamera(payload)
    dialogVisible.value = false
    await loadCameras()
    if (saved?.dispatchWarning) {
      ElMessage.warning(saved.dispatchWarning)
    } else {
      ElMessage.success('保存成功')
    }
  } catch (e) {
    formError.value = e?.message || '保存失败'
  } finally {
    submitting.value = false
  }
}

async function handleToggle(row, val) {
  if (!canManage.value || togglingId.value) return
  const target = val ? 1 : 0
  togglingId.value = row.id
  try {
    const updated = await toggleCameraStatus(row.id, target)
    row.enabled = updated.enabled
    ElMessage.success(target === 1 ? '已启用分析' : '已停用分析')
  } catch (e) {
    ElMessage.error(e?.message || '切换失败')
  } finally {
    togglingId.value = null
  }
}

function openRegions(row) {
  regionCamera.value = row
  regionDialogVisible.value = true
}

onMounted(() => {
  loadCameras()
  loadAreas()
  loadLatestTasks()
  taskPollTimer = setInterval(loadLatestTasks, 3000)
})

onUnmounted(() => {
  if (taskPollTimer) clearInterval(taskPollTimer)
})
</script>

<template>
  <div class="cameras-page">
    <div class="page-head">
      <div>
        <h2 class="page-title">摄像头管理</h2>
        <p class="page-sub">维护摄像头档案与检测范围；在线状态由心跳更新，分析开关控制该路是否参与检测。</p>
      </div>
      <el-button v-if="canManage" type="primary" @click="openCreate">新增摄像头</el-button>
    </div>

    <el-alert
      v-if="errorMessage"
      :title="errorMessage"
      type="error"
      show-icon
      :closable="false"
      class="list-error"
    >
      <template #default>
        <el-button link type="primary" @click="loadCameras">重试</el-button>
      </template>
    </el-alert>

    <section class="panel table-panel">
      <el-table v-loading="loading" :data="items" row-key="id" class="cameras-table" empty-text="暂无摄像头">
        <el-table-column label="缩略图" width="112">
          <template #default="{ row }">
            <el-image v-if="row.thumbUrl" :src="row.thumbUrl" fit="cover" class="cam-thumb">
              <template #error>
                <div class="thumb-placeholder">暂无缩略图</div>
              </template>
            </el-image>
            <div v-else class="thumb-placeholder">暂无缩略图</div>
          </template>
        </el-table-column>
        <el-table-column prop="code" label="编号" width="100" />
        <el-table-column prop="name" label="名称" min-width="190" show-overflow-tooltip />
        <el-table-column label="所属区域" width="130">
          <template #default="{ row }">
            <span v-if="row.areaName">{{ row.areaName }}</span>
            <span v-else class="danger-text">未归属区域</span>
          </template>
        </el-table-column>
        <el-table-column label="场景" width="90">
          <template #default="{ row }">{{ row.scene || '-' }}</template>
        </el-table-column>
        <el-table-column label="素材路径" min-width="210">
          <template #default="{ row }">
            <div class="path-line">原始：{{ row.sourcePath || '-' }}</div>
            <div class="path-line">检测：{{ row.detectPath || '-' }}</div>
          </template>
        </el-table-column>
        <el-table-column label="在线状态" width="150">
          <template #default="{ row }">
            <el-tag :type="row.status === 1 ? 'success' : 'info'" size="small">
              {{ row.status === 1 ? '在线' : '离线' }}
            </el-tag>
            <div class="heartbeat">{{ formatDateTime(row.lastHeartbeat) }}</div>
          </template>
        </el-table-column>
        <el-table-column label="最近检测" width="130">
          <template #default="{ row }">
            <span :class="taskByCamera[row.id]?.status === 'done' ? 'task-done' : 'task-idle'">
              {{ taskSummary(row.id) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="分析开关" width="96">
          <template #default="{ row }">
            <el-switch
              :model-value="row.enabled === 1"
              :disabled="!canManage || togglingId === row.id"
              :loading="togglingId === row.id"
              @change="(val) => handleToggle(row, val)"
            />
          </template>
        </el-table-column>
        <el-table-column label="操作" width="180" fixed="right">
          <template #default="{ row }">
            <div class="action-buttons">
              <el-button link type="primary" size="small" @click="openRegions(row)">检测范围</el-button>
              <el-button v-if="canManage" link type="primary" size="small" @click="openEdit(row)">编辑</el-button>
              <el-upload
                v-if="canManage"
                :show-file-list="false"
                :http-request="(options) => handleUploadRequest(row, options)"
                accept=".mp4,.avi,.mov"
              >
                <el-button link type="primary" size="small" :loading="uploadingId === row.id">添加本地视频</el-button>
              </el-upload>
              <el-button v-if="canManage" link type="success" size="small" :loading="startingId === row.id" @click="handleStart(row)">启动检测</el-button>
            </div>
          </template>
        </el-table-column>
      </el-table>
    </section>

    <el-dialog v-model="dialogVisible" :title="dialogTitle" width="560px" :close-on-click-modal="false">
      <el-alert v-if="formError" :title="formError" type="error" show-icon :closable="false" class="dialog-error" />
      <el-alert v-if="areasError" :title="areasError" type="warning" show-icon :closable="false" class="dialog-error" />
      <el-form ref="formRef" :model="form" :rules="formRules" label-width="118px">
        <el-form-item label="摄像头编号" prop="code">
          <el-input v-model="form.code" maxlength="32" placeholder="如 CAM-01" />
        </el-form-item>
        <el-form-item label="名称" prop="name">
          <el-input v-model="form.name" maxlength="64" placeholder="安装位置名称" />
        </el-form-item>
        <el-form-item label="所属区域">
          <el-select v-model="form.areaId" style="width: 100%">
            <el-option label="未归属区域" :value="0" />
            <el-option v-for="a in areas" :key="a.id" :label="a.name" :value="a.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="场景类型" prop="scene">
          <el-input v-model="form.scene" maxlength="32" placeholder="如 corridor / lab" />
        </el-form-item>
        <el-form-item label="素材来源">
          <el-select v-model="form.sourceType" style="width: 180px">
            <el-option label="本地视频" :value="1" />
            <el-option label="RTSP" :value="2" />
          </el-select>
        </el-form-item>
        <el-form-item label="原始素材路径" prop="sourcePath">
          <el-input v-model="form.sourcePath" maxlength="255" placeholder="出证据用的原始视频路径" />
        </el-form-item>
        <el-form-item label="检测版素材路径" prop="detectPath">
          <el-input v-model="form.detectPath" maxlength="255" placeholder="480p/5fps 检测版素材路径" />
        </el-form-item>
        <el-form-item label="原始帧率">
          <el-input-number v-model="form.fpsOriginal" :min="1" :max="120" :step="1" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitForm">保存</el-button>
      </template>
    </el-dialog>

    <RegionDialog v-model="regionDialogVisible" :camera="regionCamera" :can-manage="canManage" />
  </div>
</template>

<style scoped>
.cameras-page {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.page-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}
.page-title {
  margin: 0;
  font-size: 20px;
  font-weight: 600;
  color: #16233a;
}
.page-sub {
  margin: 6px 0 0;
  font-size: 13px;
  color: #7b8aa3;
}
.panel {
  background: #ffffff;
  border: 1px solid #e8eef6;
  border-radius: 10px;
  padding: 14px;
}
.table-panel {
  padding: 6px 12px 12px;
}
.list-error,
.dialog-error {
  margin-bottom: 12px;
}
.cam-thumb {
  width: 88px;
  height: 50px;
  border-radius: 4px;
  display: block;
  background: #f1f5fa;
}
.thumb-placeholder {
  width: 88px;
  height: 50px;
  border-radius: 4px;
  background: #eef3f9;
  border: 1px dashed #cfdae8;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 11px;
  color: #93a4bd;
}
.action-buttons {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 2px 6px;
}
.action-buttons .el-button {
  margin: 0;
}
.path-line {
  font-size: 12px;
  color: #52627a;
  line-height: 1.5;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.heartbeat {
  margin-top: 3px;
  font-size: 11px;
  color: #93a4bd;
}
.danger-text {
  color: #d03050;
  font-weight: 500;
}
.task-done {
  color: #17a56b;
  font-weight: 500;
  font-size: 12px;
}
.task-idle {
  color: #7b8aa3;
  font-size: 12px;
}
</style>
