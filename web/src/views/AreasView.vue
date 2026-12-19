<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { createArea, deleteArea, listAreas, listCameras, updateArea } from '@/api/config'
import { listStaff, listStaffManage } from '@/api/accounts'
import { useAuthStore } from '@/store/auth'

const auth = useAuthStore()
// 仅 camera:manage 可写；guard 只有 camera:view，只读
const canManage = computed(() => auth.hasPermission('camera:manage'))
// 详情里的人员明细：有 account:view 才显示电话与在职状态，否则只显示在岗姓名
const canViewStaffArchive = computed(() => auth.hasPermission('account:view'))

const loading = ref(false)
const errorMessage = ref('')
const items = ref([])

const dialogVisible = ref(false)
const dialogTitle = ref('新增区域')
const editingId = ref(null)
const submitting = ref(false)
const formError = ref('')
const formRef = ref(null)
const form = reactive({ code: '', name: '', description: '', enabled: 1 })

// 详情弹窗：只读展示区域构成，所有 camera:view 账号可用
const detailVisible = ref(false)
const detailLoading = ref(false)
const detailError = ref('')
const detailArea = ref(null)
const detailStaff = ref([])
const detailCameras = ref([])

async function loadDetail() {
  const area = detailArea.value
  if (!area) return
  detailLoading.value = true
  detailError.value = ''
  try {
    const [staffRows, cameraRows] = await Promise.all([
      canViewStaffArchive.value
        ? listStaffManage({ areaId: area.id })
        : listStaff({ areaId: area.id }),
      listCameras()
    ])
    detailStaff.value = staffRows || []
    detailCameras.value = (cameraRows || []).filter((c) => c.areaId === area.id)
  } catch (e) {
    detailStaff.value = []
    detailCameras.value = []
    detailError.value = `明细加载失败：${e?.message || '请稍后重试'}`
  } finally {
    detailLoading.value = false
  }
}

function openDetail(row) {
  detailArea.value = row
  detailVisible.value = true
  loadDetail()
}

const formRules = {
  code: [
    { required: true, message: '请输入区域编码', trigger: 'blur' },
    { max: 32, message: '区域编码最多 32 个字符', trigger: 'blur' }
  ],
  name: [
    { required: true, message: '请输入区域名称', trigger: 'blur' },
    { max: 64, message: '区域名称最多 64 个字符', trigger: 'blur' }
  ],
  description: [{ max: 255, message: '区域描述最多 255 个字符', trigger: 'blur' }]
}

async function loadAreas() {
  loading.value = true
  errorMessage.value = ''
  try {
    items.value = (await listAreas()) || []
  } catch (e) {
    items.value = []
    errorMessage.value = `区域列表加载失败：${e?.message || '请稍后重试'}`
  } finally {
    loading.value = false
  }
}

function openCreate() {
  editingId.value = null
  dialogTitle.value = '新增区域'
  form.code = ''
  form.name = ''
  form.description = ''
  form.enabled = 1
  formError.value = ''
  dialogVisible.value = true
  formRef.value?.clearValidate?.()
}

function openEdit(row) {
  editingId.value = row.id
  dialogTitle.value = '编辑区域'
  form.code = row.code
  form.name = row.name
  form.description = row.description || ''
  form.enabled = row.enabled === 1 ? 1 : 0
  formError.value = ''
  dialogVisible.value = true
  formRef.value?.clearValidate?.()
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
    description: form.description.trim() || null,
    enabled: form.enabled ? 1 : 0
  }
  try {
    if (editingId.value) {
      await updateArea(editingId.value, payload)
    } else {
      await createArea(payload)
    }
    ElMessage.success('保存成功')
    dialogVisible.value = false
    await loadAreas()
  } catch (e) {
    formError.value = e?.message || '保存失败'
  } finally {
    submitting.value = false
  }
}

function handleDelete(row) {
  ElMessageBox.confirm(`确定删除责任区域「${row.name}」吗？`, '删除确认', {
    type: 'warning',
    confirmButtonText: '确定',
    cancelButtonText: '取消'
  })
    .then(async () => {
      try {
        await deleteArea(row.id)
        ElMessage.success('删除成功')
        await loadAreas()
      } catch (e) {
        ElMessage.error(e?.message || '删除失败')
      }
    })
    .catch(() => {})
}

function rowClassName({ row }) {
  return row.assignable ? '' : 'row-unassignable'
}

onMounted(loadAreas)
</script>

<template>
  <div class="areas-page">
    <div class="page-head">
      <div>
        <h2 class="page-title">责任区域管理</h2>
        <p class="page-sub">责任区域决定事件派给哪个岗位账号；未启用、无摄像头或无启用岗位账号的区域不可自动派发。</p>
      </div>
      <el-button v-if="canManage" type="primary" @click="openCreate">新增区域</el-button>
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
        <el-button link type="primary" @click="loadAreas">重试</el-button>
      </template>
    </el-alert>

    <section class="panel table-panel">
      <el-table v-loading="loading" :data="items" row-key="id" :row-class-name="rowClassName" empty-text="暂无区域">
        <el-table-column prop="code" label="区域编码" width="140" />
        <el-table-column prop="name" label="区域名称" width="150" />
        <el-table-column prop="description" label="描述" min-width="220" show-overflow-tooltip>
          <template #default="{ row }">{{ row.description || '-' }}</template>
        </el-table-column>
        <el-table-column label="启用" width="90">
          <template #default="{ row }">
            <el-tag :type="row.enabled === 1 ? 'success' : 'info'" size="small">
              {{ row.enabled === 1 ? '启用' : '停用' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="岗位账号" width="150">
          <template #default="{ row }">
            <span v-if="row.postAccountName">{{ row.postAccountName }}</span>
            <span v-else class="danger-text">未配置</span>
          </template>
        </el-table-column>
        <el-table-column prop="staffCount" label="人员数" width="84" />
        <el-table-column prop="cameraCount" label="摄像头数" width="96" />
        <el-table-column label="派发状态" width="110">
          <template #default="{ row }">
            <el-tag :type="row.assignable ? 'success' : 'danger'" size="small" effect="light">
              {{ row.assignable ? '可派发' : '不可派发' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" :width="canManage ? 190 : 80" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="openDetail(row)">详情</el-button>
            <el-button v-if="canManage" link type="primary" size="small" @click="openEdit(row)">编辑</el-button>
            <el-button v-if="canManage" link type="danger" size="small" @click="handleDelete(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </section>

    <el-dialog v-model="dialogVisible" :title="dialogTitle" width="480px" :close-on-click-modal="false">
      <el-alert v-if="formError" :title="formError" type="error" show-icon :closable="false" class="dialog-error" />
      <el-form ref="formRef" :model="form" :rules="formRules" label-width="90px">
        <el-form-item label="区域编码" prop="code">
          <el-input v-model="form.code" maxlength="32" placeholder="如 AREA-LAB" />
        </el-form-item>
        <el-form-item label="区域名称" prop="name">
          <el-input v-model="form.name" maxlength="64" placeholder="如 实验楼" />
        </el-form-item>
        <el-form-item label="描述" prop="description">
          <el-input v-model="form.description" type="textarea" :rows="2" maxlength="255" placeholder="可选" />
        </el-form-item>
        <el-form-item label="启用状态">
          <el-switch v-model="form.enabled" :active-value="1" :inactive-value="0" active-text="启用" inactive-text="停用" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitForm">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="detailVisible"
      :title="detailArea ? `区域详情 · ${detailArea.name}` : '区域详情'"
      width="720px"
      class="area-detail-dialog"
    >
      <div v-if="detailArea" class="detail-meta">
        <div class="meta-item"><span class="meta-label">区域编码</span><span class="meta-value">{{ detailArea.code }}</span></div>
        <div class="meta-item"><span class="meta-label">区域名称</span><span class="meta-value">{{ detailArea.name }}</span></div>
        <div class="meta-item meta-wide"><span class="meta-label">描述</span><span class="meta-value">{{ detailArea.description || '-' }}</span></div>
        <div class="meta-item"><span class="meta-label">启用状态</span>
          <el-tag :type="detailArea.enabled === 1 ? 'success' : 'info'" size="small">{{ detailArea.enabled === 1 ? '启用' : '停用' }}</el-tag>
        </div>
        <div class="meta-item"><span class="meta-label">岗位账号</span><span class="meta-value">{{ detailArea.postAccountName || '未配置' }}</span></div>
        <div class="meta-item"><span class="meta-label">派发状态</span>
          <el-tag :type="detailArea.assignable ? 'success' : 'danger'" size="small">{{ detailArea.assignable ? '可派发' : '不可派发' }}</el-tag>
        </div>
      </div>

      <el-alert v-if="detailError" :title="detailError" type="error" show-icon :closable="false" class="detail-error">
        <template #default>
          <el-button link type="primary" @click="loadDetail">重试</el-button>
        </template>
      </el-alert>

      <div v-loading="detailLoading" class="detail-sections">
        <section class="detail-section">
          <h4 class="detail-title">区域人员（{{ detailStaff.filter((s) => s.enabled !== 0).length }}）</h4>
          <el-table :data="detailStaff" size="small" empty-text="暂无人员">
            <el-table-column label="姓名" min-width="120">
              <template #default="{ row }">{{ row.name }}</template>
            </el-table-column>
            <el-table-column v-if="canViewStaffArchive" label="电话" min-width="150">
              <template #default="{ row }">{{ row.phone || '-' }}</template>
            </el-table-column>
            <el-table-column v-if="canViewStaffArchive" label="在职状态" width="100">
              <template #default="{ row }">
                <el-tag :type="row.enabled === 1 ? 'success' : 'info'" size="small">{{ row.enabled === 1 ? '在职' : '离职' }}</el-tag>
              </template>
            </el-table-column>
          </el-table>
        </section>

        <section class="detail-section">
          <h4 class="detail-title">区域摄像头（{{ detailCameras.length }}）</h4>
          <el-table :data="detailCameras" size="small" empty-text="暂无摄像头">
            <el-table-column prop="code" label="编号" width="110" />
            <el-table-column prop="name" label="名称" min-width="180" show-overflow-tooltip />
            <el-table-column label="场景" width="110">
              <template #default="{ row }">{{ row.scene || '-' }}</template>
            </el-table-column>
            <el-table-column label="分析" width="80">
              <template #default="{ row }">
                <el-tag :type="row.enabled === 1 ? 'success' : 'info'" size="small">{{ row.enabled === 1 ? '启用' : '停用' }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="在线" width="80">
              <template #default="{ row }">
                <el-tag :type="row.status === 1 ? 'success' : 'info'" size="small">{{ row.status === 1 ? '在线' : '离线' }}</el-tag>
              </template>
            </el-table-column>
          </el-table>
        </section>
      </div>
      <template #footer>
        <el-button @click="detailVisible = false">关闭</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.areas-page {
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
.list-error {
  margin-bottom: 2px;
}
.dialog-error {
  margin-bottom: 12px;
}
.danger-text {
  color: #d03050;
}
:deep(.row-unassignable) {
  background: #fff6f6;
}
.detail-meta {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px 18px;
  padding: 4px 2px 14px;
}
.meta-item {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
  font-size: 13px;
}
.meta-wide {
  grid-column: 1 / -1;
}
.meta-label {
  flex: 0 0 68px;
  color: #7b8aa3;
}
.meta-value {
  color: #16233a;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.detail-sections {
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-height: 80px;
}
.detail-section {
  border: 1px solid #e8eef6;
  border-radius: 8px;
  padding: 10px 12px 12px;
}
.detail-title {
  margin: 0 0 8px;
  font-size: 13px;
  font-weight: 600;
  color: #16233a;
}
.detail-error {
  margin-bottom: 12px;
}
</style>
