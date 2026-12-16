<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { listAreas } from '@/api/config'
import { createStaff, listStaffManage, updateStaff, updateStaffStatus } from '@/api/accounts'
import { useAuthStore } from '@/store/auth'

const auth = useAuthStore()
// 人员档案的新增/修改/在职切换需要 account:manage；页面不提供删除人员
const canManage = computed(() => auth.hasPermission('account:manage'))

const filters = reactive({ areaId: '' })
const loading = ref(false)
const errorMessage = ref('')
const items = ref([])
const areas = ref([])
const togglingId = ref(null)

const dialogVisible = ref(false)
const dialogTitle = ref('新增人员')
const editingId = ref(null)
const submitting = ref(false)
const formError = ref('')
const formRef = ref(null)
const form = reactive({ name: '', phone: '', areaId: 0 })

const formRules = {
  name: [
    { required: true, message: '请输入姓名', trigger: 'blur' },
    { max: 32, message: '姓名最长为 32 个字符', trigger: 'blur' }
  ],
  phone: [{ max: 20, message: '联系电话最长为 20 个字符', trigger: 'blur' }]
}

const areaOptions = computed(() => [
  { value: 0, label: '未分配' },
  ...areas.value.map((a) => ({ value: a.id, label: a.name }))
])

function buildParams() {
  const params = {}
  if (filters.areaId !== '') params.areaId = filters.areaId
  return params
}

async function loadAreas() {
  try {
    areas.value = (await listAreas()) || []
  } catch (e) {
    areas.value = []
  }
}

async function loadStaff() {
  loading.value = true
  errorMessage.value = ''
  try {
    // listStaffManage 内部始终带 includeDisabled=true，返回含离职人员的完整档案
    items.value = (await listStaffManage(buildParams())) || []
  } catch (e) {
    items.value = []
    errorMessage.value = `人员列表加载失败：${e?.message || '请稍后重试'}`
  } finally {
    loading.value = false
  }
}

function handleSearch() {
  loadStaff()
}

function handleReset() {
  filters.areaId = ''
  loadStaff()
}

function openCreate() {
  editingId.value = null
  dialogTitle.value = '新增人员'
  form.name = ''
  form.phone = ''
  form.areaId = 0
  formError.value = ''
  dialogVisible.value = true
  formRef.value?.clearValidate?.()
  if (!areas.value.length) loadAreas()
}

function openEdit(row) {
  editingId.value = row.id
  dialogTitle.value = '编辑人员'
  form.name = row.name || ''
  form.phone = row.phone || ''
  form.areaId = row.areaId === null || row.areaId === undefined ? 0 : row.areaId
  formError.value = ''
  dialogVisible.value = true
  formRef.value?.clearValidate?.()
  if (!areas.value.length) loadAreas()
}

async function submitForm() {
  if (!formRef.value || submitting.value) return
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) return
  submitting.value = true
  formError.value = ''
  const payload = {
    name: form.name.trim(),
    phone: form.phone.trim() || null,
    areaId: form.areaId === 0 ? null : form.areaId
  }
  try {
    if (editingId.value) {
      await updateStaff(editingId.value, payload)
    } else {
      await createStaff(payload)
    }
    ElMessage.success('保存成功')
    dialogVisible.value = false
    await loadStaff()
  } catch (e) {
    formError.value = e?.message || '保存失败'
  } finally {
    submitting.value = false
  }
}

async function handleStatus(row, nextValue) {
  const target = nextValue ? 1 : 0
  togglingId.value = row.id
  try {
    const updated = await updateStaffStatus(row.id, target)
    row.enabled = updated.enabled
    ElMessage.success(target === 1 ? '已设为在职' : '已设为离职')
  } catch (e) {
    // 开关由 row.enabled 受控，失败时不改 row.enabled 自动回滚
    ElMessage.error(e?.message || '操作失败')
  } finally {
    togglingId.value = null
  }
}

onMounted(() => {
  loadAreas()
  loadStaff()
})
</script>

<template>
  <div class="staff-page">
    <div class="page-head">
      <div>
        <h2 class="page-title">人员档案</h2>
        <p class="page-sub">离职人员不会出现在选人下拉，历史记录仍保留姓名；人员不提供删除。</p>
      </div>
      <el-button v-if="canManage" type="primary" @click="openCreate">新增人员</el-button>
    </div>

    <section class="panel">
      <el-form :inline="true" class="filter-form" @submit.prevent="handleSearch">
        <el-form-item label="常驻区域">
          <el-select v-model="filters.areaId" style="width: 180px">
            <el-option label="全部" value="" />
            <el-option v-for="a in areas" :key="a.id" :label="a.name" :value="a.id" />
          </el-select>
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
    >
      <template #default>
        <el-button link type="primary" @click="loadStaff">重试</el-button>
      </template>
    </el-alert>

    <section class="panel table-panel">
      <el-table v-loading="loading" :data="items" row-key="id" class="staff-table">
        <el-table-column prop="name" label="姓名" min-width="140" />
        <el-table-column label="联系电话" width="150">
          <template #default="{ row }">{{ row.phone || '-' }}</template>
        </el-table-column>
        <el-table-column label="常驻区域" min-width="160">
          <template #default="{ row }">{{ row.areaName || '未分配' }}</template>
        </el-table-column>
        <el-table-column label="在职状态" width="110">
          <template #default="{ row }">
            <el-tag :type="row.enabled === 1 ? 'success' : 'info'" size="small">
              {{ row.enabled === 1 ? '在职' : '离职' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column v-if="canManage" label="操作" width="210" fixed="right">
          <template #default="{ row }">
            <div class="op-cell">
              <el-switch
                :model-value="row.enabled === 1"
                :disabled="togglingId === row.id"
                @change="(val) => handleStatus(row, val)"
              />
              <span class="op-text">{{ row.enabled === 1 ? '在职' : '离职' }}</span>
              <el-button link type="primary" size="small" @click="openEdit(row)">编辑</el-button>
            </div>
          </template>
        </el-table-column>
        <template #empty>
          <span class="empty-text">暂无人员</span>
        </template>
      </el-table>
    </section>

    <el-dialog v-model="dialogVisible" :title="dialogTitle" width="460px" :close-on-click-modal="false">
      <el-alert v-if="formError" :title="formError" type="error" show-icon :closable="false" class="dialog-error" />
      <el-form ref="formRef" :model="form" :rules="formRules" label-width="90px">
        <el-form-item label="姓名" prop="name">
          <el-input v-model="form.name" maxlength="32" placeholder="请输入姓名" />
        </el-form-item>
        <el-form-item label="联系电话" prop="phone">
          <el-input v-model="form.phone" maxlength="20" placeholder="可选" />
        </el-form-item>
        <el-form-item label="常驻区域" prop="areaId">
          <el-select v-model="form.areaId" style="width: 100%">
            <el-option v-for="o in areaOptions" :key="o.value" :label="o.label" :value="o.value" />
          </el-select>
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
.staff-page {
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

.staff-table {
  width: 100%;
}

.op-cell {
  display: flex;
  align-items: center;
  gap: 8px;
}

.op-text {
  font-size: 13px;
  color: #4a5a75;
}

.empty-text {
  color: #9aa7bd;
}

.dialog-error {
  margin-bottom: 12px;
}
</style>
