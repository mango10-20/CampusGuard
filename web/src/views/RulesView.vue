<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  createRule,
  deleteRule,
  listCameraRegions,
  listCameras,
  listModels,
  listRules,
  updateRule
} from '@/api/config'
import { useAuthStore } from '@/store/auth'
import {
  EVENT_LEVEL_OPTIONS,
  EVENT_TYPE_OPTIONS,
  MODEL_TYPE_LABELS
} from '@/utils/dict'
import { formatDateTime } from '@/utils/format'

const auth = useAuthStore()
const canManage = computed(() => auth.hasPermission('rule:manage'))

const PRESENCE_TYPES = ['fire', 'smoke', 'fall']
const STATE_TYPES = ['intrusion', 'illegal_park', 'fire_lane']

// 各事件类型推荐默认参数（与 docs/05 §4 初始数据一致，仅用于前端填充默认值）
const RULE_PRESETS = {
  fire: {
    modelType: 'special',
    classNames: ['fire', 'flame'],
    confThreshold: 0.35,
    confirmFrames: 3,
    minDurationSec: 2,
    maxGapFrames: 3,
    stationaryThresholdPx: 0,
    cooldownSec: 60,
    level: 'high'
  },
  smoke: {
    modelType: 'special',
    classNames: ['smoke'],
    confThreshold: 0.4,
    confirmFrames: 5,
    minDurationSec: 3,
    maxGapFrames: 4,
    stationaryThresholdPx: 0,
    cooldownSec: 90,
    level: 'high'
  },
  fall: {
    modelType: 'special',
    classNames: ['fall'],
    confThreshold: 0.45,
    confirmFrames: 4,
    minDurationSec: 2,
    maxGapFrames: 3,
    stationaryThresholdPx: 0,
    cooldownSec: 60,
    level: 'mid'
  },
  intrusion: {
    modelType: 'general',
    classNames: ['person'],
    confThreshold: 0.45,
    confirmFrames: 0,
    minDurationSec: 3,
    maxGapFrames: 5,
    stationaryThresholdPx: 0,
    cooldownSec: 120,
    level: 'high'
  },
  illegal_park: {
    modelType: 'general',
    classNames: ['car', 'truck', 'bus'],
    confThreshold: 0.5,
    confirmFrames: 0,
    minDurationSec: 180,
    maxGapFrames: 15,
    stationaryThresholdPx: 15,
    cooldownSec: 300,
    level: 'mid'
  },
  fire_lane: {
    modelType: 'general',
    classNames: ['car', 'truck', 'bus'],
    confThreshold: 0.5,
    confirmFrames: 0,
    minDurationSec: 120,
    maxGapFrames: 15,
    stationaryThresholdPx: 10,
    cooldownSec: 300,
    level: 'high'
  }
}

const filters = reactive({ cameraId: '', eventType: '' })
const loading = ref(false)
const errorMessage = ref('')
const items = ref([])
const cameras = ref([])
const models = ref([])

const dialogVisible = ref(false)
const dialogTitle = ref('新增规则')
const editingId = ref(null)
const submitting = ref(false)
const formError = ref('')
const paramsTouched = ref(false)
const regions = ref([])

const form = reactive({
  cameraId: null,
  regionId: 0,
  eventType: '',
  modelType: '',
  classNames: [],
  confThreshold: 0.4,
  confirmFrames: 0,
  minDurationSec: 3,
  maxGapFrames: 3,
  stationaryThresholdPx: 0,
  cooldownSec: 120,
  activeStart: '',
  activeEnd: '',
  level: 'high',
  enabled: true
})

const isPresence = computed(() => PRESENCE_TYPES.includes(form.eventType))
const isState = computed(() => STATE_TYPES.includes(form.eventType))

// 命中类别选项：对应类型启用模型的 classes，排除历史遗留类 cloud
const classOptions = computed(() => {
  const names = []
  for (const model of models.value) {
    if (model.isActive !== 1 || model.modelType !== form.modelType) continue
    for (const className of model.classes || []) {
      if (className === 'cloud') continue
      if (!names.includes(className)) names.push(className)
    }
  }
  return names
})

function buildFilterParams() {
  const params = {}
  if (filters.cameraId !== '') params.cameraId = filters.cameraId
  if (filters.eventType) params.eventType = filters.eventType
  return params
}

async function loadRules() {
  loading.value = true
  errorMessage.value = ''
  try {
    items.value = (await listRules(buildFilterParams())) || []
  } catch (e) {
    items.value = []
    errorMessage.value = `规则列表加载失败：${e?.message || '请稍后重试'}`
  } finally {
    loading.value = false
  }
}

async function loadCameras() {
  try {
    cameras.value = (await listCameras()) || []
  } catch (e) {
    cameras.value = []
  }
}

async function loadModels() {
  try {
    models.value = (await listModels()) || []
  } catch (e) {
    models.value = []
    ElMessage.error(e?.message || '模型版本加载失败')
  }
}

function handleSearch() {
  loadRules()
}

function handleReset() {
  filters.cameraId = ''
  filters.eventType = ''
  loadRules()
}

function onParamsTouched() {
  paramsTouched.value = true
}

function onEventTypeChange() {
  const preset = RULE_PRESETS[form.eventType]
  if (!preset) {
    form.modelType = ''
    return
  }
  form.modelType = preset.modelType
  if (!paramsTouched.value) {
    form.classNames = [...preset.classNames]
    form.confThreshold = preset.confThreshold
    form.confirmFrames = preset.confirmFrames
    form.minDurationSec = preset.minDurationSec
    form.maxGapFrames = preset.maxGapFrames
    form.stationaryThresholdPx = preset.stationaryThresholdPx
    form.cooldownSec = preset.cooldownSec
    form.level = preset.level
  } else {
    const allowed = classOptions.value
    form.classNames = form.classNames.filter((name) => allowed.includes(name))
  }
  // 两套确认机制互斥：存在即事件静止阈值固定 0；跟踪类连续确认帧固定 0
  if (isPresence.value) {
    form.stationaryThresholdPx = 0
  }
  if (isState.value) {
    form.confirmFrames = 0
  }
}

async function loadRegions(cameraId) {
  if (!cameraId) {
    regions.value = []
    return
  }
  try {
    regions.value = (await listCameraRegions(cameraId)) || []
  } catch (e) {
    regions.value = []
  }
}

function handleCameraChange(cameraId) {
  form.regionId = 0
  loadRegions(cameraId)
}

async function openCreate() {
  editingId.value = null
  dialogTitle.value = '新增规则'
  paramsTouched.value = false
  Object.assign(form, {
    cameraId: null,
    regionId: 0,
    eventType: '',
    modelType: '',
    classNames: [],
    confThreshold: 0.4,
    confirmFrames: 0,
    minDurationSec: 3,
    maxGapFrames: 3,
    stationaryThresholdPx: 0,
    cooldownSec: 120,
    activeStart: '',
    activeEnd: '',
    level: 'high',
    enabled: true
  })
  regions.value = []
  formError.value = ''
  dialogVisible.value = true
}

async function openEdit(row) {
  editingId.value = row.id
  dialogTitle.value = '编辑规则'
  paramsTouched.value = true
  Object.assign(form, {
    cameraId: row.cameraId,
    regionId: row.regionId ?? 0,
    eventType: row.eventType,
    modelType: row.modelType || RULE_PRESETS[row.eventType]?.modelType || '',
    classNames: [...(row.classNames || [])],
    confThreshold: row.confThreshold,
    confirmFrames: row.confirmFrames,
    minDurationSec: row.minDurationSec,
    maxGapFrames: row.maxGapFrames,
    stationaryThresholdPx: row.stationaryThresholdPx,
    cooldownSec: row.cooldownSec,
    activeStart: row.activeStart || '',
    activeEnd: row.activeEnd || '',
    level: row.levelRules?.default || 'high',
    enabled: row.enabled === 1
  })
  await loadRegions(row.cameraId)
  formError.value = ''
  dialogVisible.value = true
}

function validateForm() {
  if (form.cameraId === null || form.cameraId === '') return '请选择摄像头'
  if (!form.eventType) return '请选择事件类型'
  const preset = RULE_PRESETS[form.eventType]
  if (!preset || form.modelType !== preset.modelType) return '模型类型与事件类型不匹配'
  if (!Array.isArray(form.classNames) || !form.classNames.length) return '请至少选择一个命中类别'
  const allowed = classOptions.value
  if (form.classNames.some((name) => !allowed.includes(name))) return '命中类别不属于该模型'
  const num = (value) => (typeof value === 'number' && Number.isFinite(value) ? value : NaN)
  const conf = num(form.confThreshold)
  if (!(conf >= 0 && conf <= 1)) return '置信度阈值需在 0–1 之间'
  const confirmFrames = num(form.confirmFrames)
  if (!(confirmFrames >= 0 && confirmFrames <= 100)) return '连续确认帧数需在 0–100 之间'
  const minDuration = num(form.minDurationSec)
  if (!(minDuration >= 0 && minDuration <= 3600)) return '最短持续秒数需在 0–3600 之间'
  const maxGap = num(form.maxGapFrames)
  if (!(maxGap >= 0 && maxGap <= 100)) return '允许中断帧数需在 0–100 之间'
  const stationary = num(form.stationaryThresholdPx)
  if (!(stationary >= 0 && stationary <= 200)) return '静止阈值需在 0–200 之间'
  const cooldown = num(form.cooldownSec)
  if (!(cooldown >= 0 && cooldown <= 86400)) return '冷却时间需在 0–86400 之间'
  if (['illegal_park', 'fire_lane'].includes(form.eventType) && stationary <= 0) {
    return '违停/通道占用规则的静止阈值必须大于 0'
  }
  if ((form.activeStart && !form.activeEnd) || (!form.activeStart && form.activeEnd)) {
    return '请同时填写生效开始与结束时间'
  }
  if (form.activeStart && form.activeEnd && form.activeStart >= form.activeEnd) {
    return '生效开始时间需早于结束时间'
  }
  return ''
}

async function submitForm() {
  const message = validateForm()
  if (message) {
    formError.value = message
    return
  }
  submitting.value = true
  formError.value = ''
  const payload = {
    cameraId: form.cameraId,
    regionId: form.regionId === 0 ? null : form.regionId,
    eventType: form.eventType,
    modelType: form.modelType,
    classNames: [...form.classNames],
    confThreshold: Number(form.confThreshold),
    confirmFrames: Number(form.confirmFrames),
    minDurationSec: Number(form.minDurationSec),
    maxGapFrames: Number(form.maxGapFrames),
    stationaryThresholdPx: Number(form.stationaryThresholdPx),
    cooldownSec: Number(form.cooldownSec),
    activeStart: form.activeStart || null,
    activeEnd: form.activeEnd || null,
    levelRules: { default: form.level },
    enabled: form.enabled ? 1 : 0
  }
  try {
    if (editingId.value) {
      await updateRule(editingId.value, payload)
    } else {
      await createRule(payload)
    }
    ElMessage.success('保存成功')
    dialogVisible.value = false
    await loadRules()
  } catch (e) {
    formError.value = e?.message || '保存失败'
  } finally {
    submitting.value = false
  }
}

function handleDelete(row) {
  ElMessageBox.confirm(`确定删除该检测规则（${row.eventLabel} · ${row.cameraName || ''}）吗？`, '删除确认', {
    type: 'warning',
    confirmButtonText: '确定',
    cancelButtonText: '取消'
  })
    .then(async () => {
      try {
        await deleteRule(row.id)
        ElMessage.success('删除成功')
        await loadRules()
      } catch (e) {
        ElMessage.error(e?.message || '删除失败')
      }
    })
    .catch(() => {})
}

function confDisplay(row) {
  if (row.confThreshold === null || row.confThreshold === undefined) return '-'
  return Number(row.confThreshold).toFixed(2)
}

function activeDisplay(row) {
  if (!row.activeStart && !row.activeEnd) return '全天'
  return `${row.activeStart || '-'} ~ ${row.activeEnd || '-'}`
}

onMounted(() => {
  loadRules()
  loadCameras()
  loadModels()
})
</script>

<template>
  <div class="rules-page">
    <div class="page-head">
      <div>
        <h2 class="page-title">检测规则配置</h2>
        <p class="page-sub">按摄像头与事件类型配置命中类别、置信度、确认帧/时长、静止阈值、冷却与生效时段；保存后下一次判定生效。</p>
      </div>
      <el-button v-if="canManage" type="primary" @click="openCreate">新增规则</el-button>
    </div>

    <section class="panel">
      <el-form :inline="true" class="filter-form" @submit.prevent="handleSearch">
        <el-form-item label="摄像头">
          <el-select v-model="filters.cameraId" style="width: 220px">
            <el-option label="全部" value="" />
            <el-option v-for="c in cameras" :key="c.id" :label="c.name" :value="c.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="事件类型">
          <el-select v-model="filters.eventType" style="width: 140px">
            <el-option label="全部" value="" />
            <el-option v-for="o in EVENT_TYPE_OPTIONS" :key="o.value" :label="o.label" :value="o.value" />
          </el-select>
        </el-form-item>
        <el-form-item>
          <el-button type="primary" native-type="submit">查询</el-button>
          <el-button @click="handleReset">重置</el-button>
        </el-form-item>
      </el-form>
    </section>

    <el-alert v-if="errorMessage" :title="errorMessage" type="error" show-icon :closable="false" class="list-error">
      <template #default>
        <el-button link type="primary" @click="loadRules">重试</el-button>
      </template>
    </el-alert>

    <section class="panel table-panel">
      <el-table v-loading="loading" :data="items" row-key="id" class="rules-table" empty-text="暂无规则">
        <el-table-column prop="cameraName" label="摄像头" min-width="190" show-overflow-tooltip />
        <el-table-column label="检测区域" width="140" show-overflow-tooltip>
          <template #default="{ row }">{{ row.regionName || '全画面' }}</template>
        </el-table-column>
        <el-table-column prop="eventLabel" label="事件类型" width="96" />
        <el-table-column label="模型类型" width="86">
          <template #default="{ row }">{{ MODEL_TYPE_LABELS[row.modelType] || row.modelType }}</template>
        </el-table-column>
        <el-table-column label="命中类别" min-width="150">
          <template #default="{ row }">
            <el-tag v-for="name in row.classNames || []" :key="name" size="small" class="class-tag">{{ name }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="置信度" width="78">
          <template #default="{ row }">{{ confDisplay(row) }}</template>
        </el-table-column>
        <el-table-column prop="confirmFrames" label="确认帧" width="74" />
        <el-table-column label="最短持续" width="86">
          <template #default="{ row }">{{ row.minDurationSec }}s</template>
        </el-table-column>
        <el-table-column prop="maxGapFrames" label="容忍中断" width="84" />
        <el-table-column prop="stationaryThresholdPx" label="静止阈值" width="86" />
        <el-table-column label="冷却" width="76">
          <template #default="{ row }">{{ row.cooldownSec }}s</template>
        </el-table-column>
        <el-table-column label="生效时段" width="118">
          <template #default="{ row }">{{ activeDisplay(row) }}</template>
        </el-table-column>
        <el-table-column label="启用" width="74">
          <template #default="{ row }">
            <el-tag :type="row.enabled === 1 ? 'success' : 'info'" size="small">
              {{ row.enabled === 1 ? '启用' : '停用' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="更新时间" width="170">
          <template #default="{ row }">{{ formatDateTime(row.updatedAt) }}</template>
        </el-table-column>
        <el-table-column v-if="canManage" label="操作" width="120" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="openEdit(row)">编辑</el-button>
            <el-button link type="danger" size="small" @click="handleDelete(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </section>

    <el-dialog v-model="dialogVisible" :title="dialogTitle" width="740px" :close-on-click-modal="false">
      <el-alert v-if="formError" :title="formError" type="error" show-icon :closable="false" class="dialog-error" />
      <el-form label-width="118px" class="rule-form">
        <el-form-item label="摄像头">
          <el-select v-model="form.cameraId" placeholder="请选择摄像头" style="width: 100%" @change="handleCameraChange">
            <el-option v-for="c in cameras" :key="c.id" :label="`${c.code} ${c.name}`" :value="c.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="检测区域">
          <el-select v-model="form.regionId" style="width: 100%">
            <el-option label="全画面" :value="0" />
            <el-option v-for="r in regions" :key="r.id" :label="r.name" :value="r.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="事件类型">
          <el-select v-model="form.eventType" placeholder="请选择事件类型" style="width: 220px" @change="onEventTypeChange">
            <el-option v-for="o in EVENT_TYPE_OPTIONS" :key="o.value" :label="o.label" :value="o.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="模型类型">
          <span class="readonly-value">
            {{ MODEL_TYPE_LABELS[form.modelType] || '选择事件类型后自动带出' }}
          </span>
        </el-form-item>
        <el-form-item label="命中类别">
          <el-checkbox-group v-if="classOptions.length" v-model="form.classNames" class="class-group" @change="onParamsTouched">
            <el-checkbox v-for="name in classOptions" :key="name" :value="name">{{ name }}</el-checkbox>
          </el-checkbox-group>
          <span v-else class="readonly-value">选择事件类型后可选择命中类别</span>
        </el-form-item>
        <el-form-item label="置信度阈值">
          <el-input-number v-model="form.confThreshold" :min="0" :step="0.01" :precision="2" @change="onParamsTouched" />
        </el-form-item>
        <el-form-item label="连续确认帧">
          <el-input-number v-model="form.confirmFrames" :min="0" :max="100" :disabled="isState" @change="onParamsTouched" />
          <span class="field-hint">{{ isState ? '跟踪类事件固定为 0，按停留时长确认' : '存在即事件：连续命中帧数大于 0' }}</span>
        </el-form-item>
        <el-form-item label="最短持续秒数">
          <el-input-number v-model="form.minDurationSec" :min="0" :max="3600" @change="onParamsTouched" />
        </el-form-item>
        <el-form-item label="容忍中断帧数">
          <el-input-number v-model="form.maxGapFrames" :min="0" :max="100" @change="onParamsTouched" />
        </el-form-item>
        <el-form-item label="静止阈值(px)">
          <el-input-number v-model="form.stationaryThresholdPx" :min="0" :max="200" :disabled="isPresence" @change="onParamsTouched" />
          <span class="field-hint">{{ isPresence ? '火烟跌倒固定为 0' : '违停/通道占用需大于 0' }}</span>
        </el-form-item>
        <el-form-item label="冷却时间(秒)">
          <el-input-number v-model="form.cooldownSec" :min="0" :max="86400" @change="onParamsTouched" />
        </el-form-item>
        <el-form-item label="生效时段">
          <div class="time-range">
            <el-time-picker v-model="form.activeStart" format="HH:mm" value-format="HH:mm" placeholder="开始（空为全天）" style="width: 160px" />
            <span class="time-sep">至</span>
            <el-time-picker v-model="form.activeEnd" format="HH:mm" value-format="HH:mm" placeholder="结束" style="width: 160px" />
          </div>
        </el-form-item>
        <el-form-item label="默认分级">
          <el-select v-model="form.level" style="width: 120px" @change="onParamsTouched">
            <el-option v-for="o in EVENT_LEVEL_OPTIONS" :key="o.value" :label="o.label" :value="o.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="启用">
          <el-switch v-model="form.enabled" active-text="启用" inactive-text="停用" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitForm">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.rules-page {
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
.class-tag {
  margin-right: 4px;
  margin-bottom: 2px;
}
.readonly-value {
  font-size: 13px;
  color: #334258;
}
.field-hint {
  margin-left: 10px;
  font-size: 12px;
  color: #93a4bd;
}
.class-group {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 14px;
}
.time-range {
  display: flex;
  align-items: center;
  gap: 8px;
}
.time-sep {
  font-size: 12px;
  color: #7b8aa3;
}
</style>
