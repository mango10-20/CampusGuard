<script setup>
import { computed, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { createRegion, deleteRegion, listCameraRegions, updateRegion } from '@/api/config'
import { REGION_TYPE_LABELS, REGION_TYPE_OPTIONS } from '@/utils/dict'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  camera: { type: Object, default: null },
  canManage: { type: Boolean, default: false }
})
const emit = defineEmits(['update:modelValue'])

const loading = ref(false)
const errorMessage = ref('')
const regions = ref([])

const formVisible = ref(false)
const editingId = ref(null)
const submitting = ref(false)
const formError = ref('')
const canvasRef = ref(null)
const form = reactive({
  name: '',
  regionType: 'forbidden',
  bufferPx: 8,
  enabled: true,
  points: []
})

const dialogTitle = computed(() => `检测范围${props.camera ? ' · ' + (props.camera.name || props.camera.code) : ''}`)
// 仅 CAM-05（消防通道）在画布上叠加真实帧背景，方便对着现场画面画 ROI；其余摄像头保持空白网格
const showFrameBg = computed(() => props.camera?.code === 'CAM-05')
const frameBgUrl = '/static/roi/cam05_fire_lane.png'
const polygonPoints = computed(() => form.points.map((p) => `${p[0] * 160},${p[1] * 90}`).join(' '))
const polylinePoints = computed(() => polygonPoints.value)

function handleVisible(val) {
  emit('update:modelValue', val)
}

function resetForm() {
  form.name = ''
  form.regionType = 'forbidden'
  form.bufferPx = 8
  form.enabled = true
  form.points = []
  editingId.value = null
  formVisible.value = false
  formError.value = ''
}

async function loadRegions() {
  if (!props.camera) return
  loading.value = true
  errorMessage.value = ''
  try {
    regions.value = (await listCameraRegions(props.camera.id)) || []
  } catch (e) {
    regions.value = []
    errorMessage.value = `检测范围加载失败：${e?.message || '请稍后重试'}`
  } finally {
    loading.value = false
  }
}

function startCreate() {
  if (!props.canManage) return
  editingId.value = null
  form.name = ''
  form.regionType = 'forbidden'
  form.bufferPx = 8
  form.enabled = true
  form.points = []
  formError.value = ''
  formVisible.value = true
}

function startEdit(row) {
  if (!props.canManage) return
  editingId.value = row.id
  form.name = row.name || ''
  form.regionType = row.regionType || 'forbidden'
  form.bufferPx = row.bufferPx ?? 8
  form.enabled = row.enabled === 1
  form.points = (row.points || []).map((p) => [Number(p[0]), Number(p[1])])
  formError.value = ''
  formVisible.value = true
}

function cancelForm() {
  resetForm()
}

function handleCanvasClick(event) {
  if (!props.canManage || !formVisible.value) return
  const rect = canvasRef.value?.getBoundingClientRect()
  if (!rect || !rect.width || !rect.height) return
  const x = Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width))
  const y = Math.min(1, Math.max(0, (event.clientY - rect.top) / rect.height))
  form.points.push([Number(x.toFixed(4)), Number(y.toFixed(4))])
}

function undoPoint() {
  form.points.pop()
}

function clearPoints() {
  form.points.splice(0)
}

async function submitForm() {
  if (!props.camera) return
  if (!form.name.trim()) {
    formError.value = '请输入检测范围名称'
    return
  }
  if (form.points.length < 3) {
    formError.value = '至少需要 3 个顶点'
    return
  }
  submitting.value = true
  formError.value = ''
  const payload = {
    name: form.name.trim(),
    regionType: form.regionType,
    points: form.points.map((p) => [Number(p[0]), Number(p[1])]),
    bufferPx: Number(form.bufferPx),
    enabled: form.enabled ? 1 : 0
  }
  try {
    if (editingId.value) {
      await updateRegion(editingId.value, payload)
    } else {
      await createRegion({ cameraId: props.camera.id, ...payload })
    }
    ElMessage.success('保存成功')
    resetForm()
    await loadRegions()
  } catch (e) {
    formError.value = e?.message || '保存失败'
  } finally {
    submitting.value = false
  }
}

function handleDelete(row) {
  if (!props.canManage) return
  ElMessageBox.confirm(`确定删除检测范围「${row.name}」吗？`, '删除确认', {
    type: 'warning',
    confirmButtonText: '确定',
    cancelButtonText: '取消'
  })
    .then(async () => {
      try {
        await deleteRegion(row.id)
        ElMessage.success('删除成功')
        if (editingId.value === row.id) resetForm()
        await loadRegions()
      } catch (e) {
        ElMessage.error(e?.message || '删除失败')
      }
    })
    .catch(() => {})
}

watch(
  () => [props.modelValue, props.camera?.id],
  ([visible]) => {
    if (visible) {
      resetForm()
      loadRegions()
    } else {
      resetForm()
      errorMessage.value = ''
      regions.value = []
    }
  }
)
</script>

<template>
  <el-dialog
    :model-value="modelValue"
    :title="dialogTitle"
    width="780px"
    :close-on-click-modal="false"
    @update:model-value="handleVisible"
  >
    <el-alert v-if="errorMessage" :title="errorMessage" type="error" show-icon :closable="false" class="block-gap" />

    <div class="region-toolbar">
      <span class="region-count">共 {{ regions.length }} 个检测范围</span>
      <el-button v-if="canManage" type="primary" size="small" @click="startCreate">新增检测范围</el-button>
      <span v-else class="readonly-hint">仅可查看，无编辑权限</span>
    </div>

    <el-table v-loading="loading" :data="regions" row-key="id" empty-text="暂无检测范围" class="regions-table">
      <el-table-column prop="name" label="名称" min-width="140" show-overflow-tooltip />
      <el-table-column label="类型" width="100">
        <template #default="{ row }">{{ REGION_TYPE_LABELS[row.regionType] || row.regionType }}</template>
      </el-table-column>
      <el-table-column label="顶点数" width="80">
        <template #default="{ row }">{{ (row.points || []).length }}</template>
      </el-table-column>
      <el-table-column prop="bufferPx" label="缓冲像素" width="90" />
      <el-table-column label="启用" width="80">
        <template #default="{ row }">
          <el-tag :type="row.enabled === 1 ? 'success' : 'info'" size="small">
            {{ row.enabled === 1 ? '启用' : '停用' }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column v-if="canManage" label="操作" width="120" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" size="small" @click="startEdit(row)">编辑</el-button>
          <el-button link type="danger" size="small" @click="handleDelete(row)">删除</el-button>
        </template>
      </el-table-column>
    </el-table>

    <div v-if="formVisible" class="region-form">
      <div class="form-title">{{ editingId ? '编辑检测范围' : '新增检测范围' }}</div>
      <el-alert v-if="formError" :title="formError" type="error" show-icon :closable="false" class="block-gap" />
      <el-form label-width="96px" class="region-form-body">
        <el-form-item label="名称">
          <el-input v-model="form.name" maxlength="64" placeholder="如 实验室核心操作区" />
        </el-form-item>
        <el-form-item label="类型">
          <el-select v-model="form.regionType" style="width: 180px">
            <el-option v-for="o in REGION_TYPE_OPTIONS" :key="o.value" :label="o.label" :value="o.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="缓冲像素">
          <el-input-number v-model="form.bufferPx" :min="0" :max="200" :step="1" />
        </el-form-item>
        <el-form-item label="启用">
          <el-switch v-model="form.enabled" active-text="启用" inactive-text="停用" />
        </el-form-item>
        <el-form-item label="多边形">
          <div class="canvas-wrap">
            <div
              ref="canvasRef"
              class="polygon-canvas"
              :class="{ 'with-frame': showFrameBg }"
              :style="showFrameBg ? { backgroundImage: `url(${frameBgUrl})` } : null"
              @click="handleCanvasClick"
            >
              <svg viewBox="0 0 160 90" preserveAspectRatio="none" class="polygon-svg">
                <polygon v-if="form.points.length >= 3" :points="polygonPoints" class="poly-shape" />
                <polyline v-else-if="form.points.length === 2" :points="polylinePoints" class="poly-line" />
                <circle
                  v-for="(p, idx) in form.points"
                  :key="idx"
                  :cx="p[0] * 160"
                  :cy="p[1] * 90"
                  r="2"
                  class="poly-point"
                />
              </svg>
              <div v-if="!form.points.length" class="canvas-hint" :class="{ 'on-frame': showFrameBg }">
                {{ showFrameBg ? '在消防通道画面上点选 ROI 顶点' : '点击画布依次添加多边形顶点' }}
              </div>
            </div>
            <div class="canvas-toolbar">
              <span class="vertex-hint">
                已选 {{ form.points.length }} 个顶点（至少 3 个，点选顺序即多边形顶点顺序）
              </span>
              <el-button size="small" :disabled="!form.points.length" @click="undoPoint">撤销上一点</el-button>
              <el-button size="small" :disabled="!form.points.length" @click="clearPoints">清空</el-button>
            </div>
          </div>
        </el-form-item>
      </el-form>
      <div class="form-actions">
        <el-button @click="cancelForm">取消</el-button>
        <el-button type="primary" :loading="submitting" :disabled="form.points.length < 3" @click="submitForm">
          保存
        </el-button>
      </div>
    </div>
  </el-dialog>
</template>

<style scoped>
.block-gap {
  margin-bottom: 12px;
}
.region-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
}
.region-count {
  font-size: 13px;
  color: #7b8aa3;
}
.readonly-hint {
  font-size: 12px;
  color: #7b8aa3;
}
.regions-table {
  margin-bottom: 8px;
}
.region-form {
  margin-top: 14px;
  padding-top: 12px;
  border-top: 1px dashed #dbe5f2;
}
.form-title {
  font-size: 14px;
  font-weight: 600;
  color: #16233a;
  margin-bottom: 10px;
}
.region-form-body {
  margin-top: 4px;
}
.canvas-wrap {
  width: 100%;
}
.polygon-canvas {
  position: relative;
  width: 100%;
  aspect-ratio: 16 / 9;
  max-height: 320px;
  background:
    linear-gradient(#e8eef6 1px, transparent 1px) 0 0 / 10% 10%,
    linear-gradient(90deg, #e8eef6 1px, transparent 1px) 0 0 / 10% 10%,
    #f6f9fd;
  border: 1px solid #d6e1ef;
  border-radius: 6px;
  overflow: hidden;
  cursor: crosshair;
  user-select: none;
}
/* CAM-05 消防通道：用真实帧作底图，16:9 与素材一致，点位映射与 viewBox(160×90) 精确吻合 */
.polygon-canvas.with-frame {
  aspect-ratio: 16 / 9;
  max-height: 360px;
  background-color: #0f1620;
  background-size: 100% 100%;
  background-position: center;
  background-repeat: no-repeat;
}
.polygon-svg {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  pointer-events: none;
}
.poly-shape {
  fill: rgba(31, 94, 255, 0.15);
  stroke: #1f5eff;
  stroke-width: 0.8;
  vector-effect: non-scaling-stroke;
}
.poly-line {
  fill: none;
  stroke: #1f5eff;
  stroke-width: 0.8;
  vector-effect: non-scaling-stroke;
}
.poly-point {
  fill: #1f5eff;
  stroke: #ffffff;
  stroke-width: 0.5;
}
.canvas-hint {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 13px;
  color: #93a4bd;
  pointer-events: none;
}
.canvas-hint.on-frame {
  color: #ffffff;
  font-size: 14px;
  font-weight: 500;
  text-shadow: 0 1px 4px rgba(0, 0, 0, 0.85);
  align-items: flex-start;
  padding-top: 14px;
}
.canvas-toolbar {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 8px;
}
.vertex-hint {
  flex: 1;
  font-size: 12px;
  color: #7b8aa3;
}
.form-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 6px;
}
</style>
