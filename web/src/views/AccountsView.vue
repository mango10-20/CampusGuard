<script setup>
import { computed, nextTick, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { listAreas } from '@/api/config'
import {
  createAccount,
  deleteAccount,
  listAccounts,
  listRoles,
  listStaffManage,
  resetAccountPassword,
  updateAccount,
  updateAccountStatus
} from '@/api/accounts'
import { useAuthStore } from '@/store/auth'
import { ACCOUNT_TYPE_LABELS, ROLE_LABELS, roleNames } from '@/utils/dict'
import { formatDateTime } from '@/utils/format'

const auth = useAuthStore()
// 写操作（新增/编辑/启停/重置/删除）需要 account:manage
const canManage = computed(() => auth.hasPermission('account:manage'))

const filters = reactive({ keyword: '', role: '', status: '', accountType: '' })
const page = ref(1)
const size = ref(20)
const total = ref(0)
const loading = ref(false)
const errorMessage = ref('')
const items = ref([])
const togglingId = ref(null)

// 下拉字典：角色来自 /roles、人员档案来自 /staff?includeDisabled=true、区域来自 /areas
const roles = ref([])
const staffOptions = ref([])
const areas = ref([])

const dialogVisible = ref(false)
const dialogTitle = ref('新增账号')
const editingId = ref(null)
const submitting = ref(false)
const formError = ref('')
const formRef = ref(null)
const form = reactive({
  accountType: 'personal',
  username: '',
  realName: '',
  dept: '',
  phone: '',
  password: '',
  staffId: null,
  areaId: null,
  roleIds: []
})

function isSelf(row) {
  return row.id === auth.user?.id
}

function validatePassword(rule, value, callback) {
  if (!value) {
    callback(new Error('请输入初始密码'))
    return
  }
  if (!value.trim() || value.length < 8 || value.length > 32) {
    callback(new Error('初始密码长度需为 8–32 个字符'))
    return
  }
  callback()
}

// 校验规则随“新增/编辑”切换：编辑不改 username、不显示 password
const formRules = computed(() => ({
  username: [
    { required: true, message: '请输入用户名', trigger: 'blur' },
    { max: 32, message: '用户名最长为 32 个字符', trigger: 'blur' }
  ],
  realName: [
    { required: true, message: '请输入姓名或岗位名', trigger: 'blur' },
    { max: 32, message: '姓名或岗位名最长为 32 个字符', trigger: 'blur' }
  ],
  dept: [{ max: 64, message: '部门最长为 64 个字符', trigger: 'blur' }],
  phone: [{ max: 20, message: '联系电话最长为 20 个字符', trigger: 'blur' }],
  password: editingId.value ? [] : [{ validator: validatePassword, trigger: 'blur' }],
  staffId: [{ required: true, message: '请选择绑定人员', trigger: 'change' }],
  areaId: [{ required: true, message: '请选择所属区域', trigger: 'change' }],
  roleIds: [{ type: 'array', required: true, min: 1, message: '请至少选择一个角色', trigger: 'change' }]
}))

function buildParams() {
  const params = { page: page.value, size: size.value }
  if (filters.keyword && filters.keyword.trim()) params.keyword = filters.keyword.trim()
  if (filters.role) params.role = filters.role
  if (filters.status !== '') params.status = Number(filters.status)
  if (filters.accountType) params.accountType = filters.accountType
  return params
}

async function loadAccounts() {
  loading.value = true
  errorMessage.value = ''
  try {
    const data = await listAccounts(buildParams())
    items.value = data.items || []
    total.value = data.total || 0
  } catch (e) {
    items.value = []
    total.value = 0
    errorMessage.value = `账号列表加载失败：${e?.message || '请稍后重试'}`
  } finally {
    loading.value = false
  }
}

// 字典加载失败不阻塞列表，对应下拉置空；下次打开弹窗可重试
async function loadRoles() {
  try {
    roles.value = (await listRoles()) || []
  } catch (e) {
    roles.value = []
  }
}

async function loadStaffOptions() {
  try {
    staffOptions.value = (await listStaffManage()) || []
  } catch (e) {
    staffOptions.value = []
  }
}

async function loadAreas() {
  try {
    areas.value = (await listAreas()) || []
  } catch (e) {
    areas.value = []
  }
}

function handleSearch() {
  page.value = 1
  loadAccounts()
}

function handleReset() {
  filters.keyword = ''
  filters.role = ''
  filters.status = ''
  filters.accountType = ''
  page.value = 1
  loadAccounts()
}

function handlePageChange(nextPage) {
  page.value = nextPage
  loadAccounts()
}

function handleTypeChange() {
  // 账号类型切换后清空另一类绑定字段，避免残留值随请求提交
  form.staffId = null
  form.areaId = null
  nextTick(() => formRef.value?.clearValidate?.(['staffId', 'areaId']))
}

function ensureDicts() {
  if (!roles.value.length) loadRoles()
  if (!staffOptions.value.length) loadStaffOptions()
  if (!areas.value.length) loadAreas()
}

function resetForm() {
  form.accountType = 'personal'
  form.username = ''
  form.realName = ''
  form.dept = ''
  form.phone = ''
  form.password = ''
  form.staffId = null
  form.areaId = null
  form.roleIds = []
}

function openCreate() {
  editingId.value = null
  dialogTitle.value = '新增账号'
  resetForm()
  formError.value = ''
  dialogVisible.value = true
  formRef.value?.clearValidate?.()
  ensureDicts()
}

function openEdit(row) {
  editingId.value = row.id
  dialogTitle.value = '编辑账号'
  form.accountType = row.accountType
  form.username = row.username
  form.realName = row.realName || ''
  form.dept = row.dept || ''
  form.phone = row.phone || ''
  form.password = ''
  form.staffId = row.accountType === 'personal' ? row.staffId : null
  form.areaId = row.accountType === 'post' ? row.areaId : null
  form.roleIds = [...(row.roleIds || [])]
  formError.value = ''
  dialogVisible.value = true
  formRef.value?.clearValidate?.()
  ensureDicts()
}

async function submitForm() {
  if (!formRef.value || submitting.value) return
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) return
  submitting.value = true
  formError.value = ''
  const payload = {
    realName: form.realName.trim(),
    dept: form.dept.trim() || null,
    phone: form.phone.trim() || null,
    roleIds: [...form.roleIds]
  }
  if (form.accountType === 'personal') {
    payload.staffId = form.staffId
  } else {
    payload.areaId = form.areaId
  }
  try {
    if (editingId.value) {
      await updateAccount(editingId.value, payload)
    } else {
      await createAccount({
        ...payload,
        username: form.username.trim(),
        accountType: form.accountType,
        password: form.password
      })
    }
    ElMessage.success('保存成功')
    dialogVisible.value = false
    await loadAccounts()
  } catch (e) {
    // 40902 用户名已存在 / 40904 该区域已有岗位账号等后端 message 原样展示在弹窗内
    formError.value = e?.message || '保存失败'
  } finally {
    submitting.value = false
  }
}

async function handleStatus(row, nextValue) {
  const target = nextValue ? 1 : 0
  togglingId.value = row.id
  try {
    const updated = await updateAccountStatus(row.id, target)
    row.status = updated.status
    ElMessage.success(target === 1 ? '已启用' : '已停用')
  } catch (e) {
    // 开关由 row.status 受控，请求失败不修改 row.status 自动回滚
    ElMessage.error(e?.message || '操作失败')
  } finally {
    togglingId.value = null
  }
}

function handleResetPassword(row) {
  ElMessageBox.confirm('将重置为默认初始密码并需要首次登录修改密码，确定继续？', '重置密码', {
    type: 'warning',
    confirmButtonText: '确定',
    cancelButtonText: '取消'
  })
    .then(async () => {
      try {
        const res = await resetAccountPassword(row.id)
        ElMessage.success(`密码已重置为 ${res.password}，首次登录需修改密码`)
      } catch (e) {
        ElMessage.error(e?.message || '重置失败')
      }
    })
    .catch(() => {})
}

function handleDelete(row) {
  ElMessageBox.confirm(`确定删除账号「${row.username}」吗？`, '删除账号', {
    type: 'warning',
    confirmButtonText: '确定',
    cancelButtonText: '取消'
  })
    .then(async () => {
      try {
        await deleteAccount(row.id)
        ElMessage.success('删除成功')
        await loadAccounts()
      } catch (e) {
        // 40901 有关联记录等：保留当前行并展示后端 message
        ElMessage.error(e?.message || '删除失败')
      }
    })
    .catch(() => {})
}

function staffLabel(staff) {
  const areaText = staff.areaName || '未分配'
  const disabledText = staff.enabled === 1 ? '' : ' · 已离职'
  return `${staff.name}（${areaText}）${disabledText}`
}

function roleDisplay(roleCodes) {
  if (!roleCodes || !roleCodes.length) return '-'
  if (roles.value.length) {
    return roleCodes.map((code) => roles.value.find((r) => r.code === code)?.name || ROLE_LABELS[code] || code).join(' / ')
  }
  return roleNames(roleCodes) || '-'
}

onMounted(() => {
  loadAccounts()
  loadRoles()
  loadStaffOptions()
  loadAreas()
})
</script>

<template>
  <div class="accounts-page">
    <div class="page-head">
      <div>
        <h2 class="page-title">账号管理</h2>
        <p class="page-sub">个人账号一人一号绑定人员；岗位账号一个保安亭一个，电脑常驻登录。</p>
      </div>
      <el-button v-if="canManage" type="primary" @click="openCreate">新增账号</el-button>
    </div>

    <section class="panel">
      <el-form :inline="true" class="filter-form" @submit.prevent="handleSearch">
        <el-form-item label="关键字">
          <el-input
            v-model="filters.keyword"
            placeholder="用户名 / 姓名"
            clearable
            style="width: 170px"
            @keyup.enter="handleSearch"
          />
        </el-form-item>
        <el-form-item label="角色">
          <el-select v-model="filters.role" placeholder="全部" clearable style="width: 140px">
            <el-option
              v-for="r in roles"
              :key="r.id"
              :label="r.name"
              :value="r.code"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="状态">
          <el-select v-model="filters.status" placeholder="全部" clearable style="width: 110px">
            <el-option label="启用" :value="1" />
            <el-option label="停用" :value="0" />
          </el-select>
        </el-form-item>
        <el-form-item label="类型">
          <el-select v-model="filters.accountType" placeholder="全部" clearable style="width: 130px">
            <el-option label="个人账号" value="personal" />
            <el-option label="岗位账号" value="post" />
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
        <el-button link type="primary" @click="loadAccounts">重试</el-button>
      </template>
    </el-alert>

    <section class="panel table-panel">
      <el-table v-loading="loading" :data="items" row-key="id" class="accounts-table">
        <el-table-column label="用户名" min-width="150">
          <template #default="{ row }">
            <span class="username-text">{{ row.username }}</span>
            <el-tag v-if="isSelf(row)" size="small" effect="plain" class="self-tag">当前账号</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="realName" label="姓名/岗位名" min-width="130" show-overflow-tooltip />
        <el-table-column label="类型" width="100">
          <template #default="{ row }">
            <el-tag
              :type="row.accountType === 'post' ? 'warning' : 'primary'"
              size="small"
              effect="light"
            >
              {{ ACCOUNT_TYPE_LABELS[row.accountType] || row.accountType }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="部门" min-width="140" show-overflow-tooltip>
          <template #default="{ row }">{{ row.dept || '-' }}</template>
        </el-table-column>
        <el-table-column label="联系电话" width="126">
          <template #default="{ row }">{{ row.phone || '-' }}</template>
        </el-table-column>
        <el-table-column label="绑定人员 / 区域" min-width="150" show-overflow-tooltip>
          <template #default="{ row }">
            <span v-if="row.accountType === 'personal'">{{ row.staffName || '-' }}</span>
            <span v-else>{{ row.areaName || '未配置' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="角色" min-width="140" show-overflow-tooltip>
          <template #default="{ row }">{{ roleDisplay(row.roles) }}</template>
        </el-table-column>
        <el-table-column label="最近登录" width="166">
          <template #default="{ row }">{{ formatDateTime(row.lastLoginAt) || '-' }}</template>
        </el-table-column>
        <el-table-column label="状态" width="130">
          <template #default="{ row }">
            <div class="status-cell">
              <el-switch
                :model-value="row.status === 1"
                :disabled="!canManage || isSelf(row) || togglingId === row.id"
                @change="(val) => handleStatus(row, val)"
              />
              <span class="status-text">{{ row.status === 1 ? '启用' : '停用' }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column v-if="canManage" label="操作" width="190" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="openEdit(row)">编辑</el-button>
            <el-button link type="primary" size="small" @click="handleResetPassword(row)">重置密码</el-button>
            <el-button
              link
              type="danger"
              size="small"
              :disabled="isSelf(row)"
              @click="handleDelete(row)"
            >
              删除
            </el-button>
          </template>
        </el-table-column>
        <template #empty>
          <span class="empty-text">暂无账号</span>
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

    <el-dialog v-model="dialogVisible" :title="dialogTitle" width="540px" :close-on-click-modal="false">
      <el-alert v-if="formError" :title="formError" type="error" show-icon :closable="false" class="dialog-error" />
      <el-form ref="formRef" :model="form" :rules="formRules" label-width="100px">
        <el-form-item label="账号类型" prop="accountType">
          <el-radio-group v-model="form.accountType" :disabled="Boolean(editingId)" @change="handleTypeChange">
            <el-radio value="personal">个人账号</el-radio>
            <el-radio value="post">岗位账号</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="用户名" prop="username">
          <el-input
            v-model="form.username"
            maxlength="32"
            :disabled="Boolean(editingId)"
            placeholder="登录用户名，如 post-lab"
          />
        </el-form-item>
        <el-form-item :label="form.accountType === 'post' ? '岗位名' : '姓名'" prop="realName">
          <el-input v-model="form.realName" maxlength="32" placeholder="显示名称" />
        </el-form-item>
        <el-form-item label="部门" prop="dept">
          <el-input v-model="form.dept" maxlength="64" placeholder="可选，如 保卫处 · 信息科" />
        </el-form-item>
        <el-form-item label="联系电话" prop="phone">
          <el-input v-model="form.phone" maxlength="20" placeholder="可选" />
        </el-form-item>
        <el-form-item v-if="!editingId" label="初始密码" prop="password">
          <el-input
            v-model="form.password"
            type="password"
            show-password
            maxlength="32"
            placeholder="8–32 位初始密码"
          />
        </el-form-item>
        <el-form-item v-if="form.accountType === 'personal'" label="绑定人员" prop="staffId">
          <el-select v-model="form.staffId" placeholder="请选择绑定人员" filterable style="width: 100%">
            <el-option
              v-for="s in staffOptions"
              :key="s.id"
              :label="staffLabel(s)"
              :value="s.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item v-else label="所属区域" prop="areaId">
          <el-select v-model="form.areaId" placeholder="请选择所属区域" style="width: 100%">
            <el-option
              v-for="a in areas"
              :key="a.id"
              :label="a.name"
              :value="a.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="角色" prop="roleIds">
          <el-checkbox-group v-model="form.roleIds">
            <el-checkbox v-for="r in roles" :key="r.id" :label="r.id" :value="r.id">
              {{ r.name }}
            </el-checkbox>
          </el-checkbox-group>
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
.accounts-page {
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

.accounts-table {
  width: 100%;
}

.username-text {
  font-weight: 500;
  color: #16233a;
}

.self-tag {
  margin-left: 6px;
}

.status-cell {
  display: flex;
  align-items: center;
  gap: 8px;
}

.status-text {
  font-size: 13px;
  color: #4a5a75;
}

.empty-text {
  color: #9aa7bd;
}

.pager {
  display: flex;
  justify-content: flex-end;
  margin-top: 12px;
}

.dialog-error {
  margin-bottom: 12px;
}
</style>
