<script setup>
import { computed, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { changePassword } from '@/api/auth'
import { useAuthStore } from '@/store/auth'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()

// 被重置密码（mustChangePwd=true）或守卫强制跳转时，顶部显示提示条
const forcedHint = computed(() => route.query.forced === '1' || auth.user?.mustChangePwd === true)

const formRef = ref(null)
const form = reactive({ oldPassword: '', newPassword: '', confirmPassword: '' })
const loading = ref(false)
const errorMessage = ref('')

function clearError() {
  errorMessage.value = ''
}

// 新密码不能与原密码相同（与后端 40001 规则一致，前端先拦不发请求）
function validateNewNotSame(rule, value, callback) {
  if (value && form.oldPassword && value === form.oldPassword) {
    callback(new Error('新密码不能与原密码相同'))
    return
  }
  callback()
}

// 两次输入的新密码必须一致
function validateConfirm(rule, value, callback) {
  if (!value) {
    callback(new Error('请再次输入新密码'))
    return
  }
  if (value !== form.newPassword) {
    callback(new Error('两次输入的新密码不一致'))
    return
  }
  callback()
}

const rules = {
  oldPassword: [{ required: true, message: '请输入原密码', trigger: 'blur' }],
  newPassword: [
    { required: true, message: '请输入新密码', trigger: 'blur' },
    { min: 8, max: 32, message: '新密码长度需为 8–32 个字符', trigger: 'blur' },
    { validator: validateNewNotSame, trigger: 'blur' }
  ],
  confirmPassword: [{ validator: validateConfirm, trigger: 'blur' }]
}

async function handleSubmit() {
  if (loading.value || !formRef.value) return
  try {
    await formRef.value.validate()
  } catch (e) {
    // 前端校验未通过：不发请求
    return
  }
  loading.value = true
  clearError()
  try {
    // 调用 POST /api/v1/auth/password（请求层自动带 Bearer token 与拆包）
    await changePassword(form.oldPassword, form.newPassword)
    ElMessage.success('密码修改成功，请重新登录')
    // 先清本地登录态再回登录页，避免残留 token 被守卫弹回首页
    auth.clear()
    router.replace('/login')
  } catch (e) {
    // 40001（旧密码不正确等）/ 50001 / 网络异常：停留页面、保留登录态
    errorMessage.value = e?.message || '密码修改失败，请稍后重试'
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="password-page">
    <div class="password-panel">
      <div class="panel-title">修改密码</div>
      <div class="panel-sub">修改成功后需使用新密码重新登录</div>

      <el-alert
        v-if="forcedHint"
        title="密码已重置，请先修改密码后再继续使用系统"
        type="warning"
        show-icon
        :closable="false"
        class="password-alert"
      />

      <el-alert
        v-if="errorMessage"
        :title="errorMessage"
        type="error"
        show-icon
        :closable="false"
        class="password-alert"
      />

      <el-form
        ref="formRef"
        :model="form"
        :rules="rules"
        label-position="top"
        size="large"
        @submit.prevent="handleSubmit"
      >
        <el-form-item label="原密码" prop="oldPassword">
          <el-input
            v-model="form.oldPassword"
            type="password"
            show-password
            placeholder="请输入原密码"
            autocomplete="current-password"
            @input="clearError"
          />
        </el-form-item>
        <el-form-item label="新密码" prop="newPassword">
          <el-input
            v-model="form.newPassword"
            type="password"
            show-password
            placeholder="请输入 8–32 位新密码"
            autocomplete="new-password"
            @input="clearError"
          />
        </el-form-item>
        <el-form-item label="确认新密码" prop="confirmPassword">
          <el-input
            v-model="form.confirmPassword"
            type="password"
            show-password
            placeholder="请再次输入新密码"
            autocomplete="new-password"
            @input="clearError"
          />
        </el-form-item>
        <el-button
          type="primary"
          native-type="submit"
          class="password-button"
          :loading="loading"
          :disabled="loading"
        >
          确认修改
        </el-button>
      </el-form>
    </div>
  </div>
</template>

<style scoped>
.password-page {
  max-width: 560px;
}

.password-panel {
  background: #ffffff;
  border: 1px solid #e6ebf2;
  border-radius: 10px;
  padding: 24px 28px;
}

.panel-title {
  font-size: 16px;
  font-weight: 600;
  color: #16305c;
}

.panel-sub {
  margin-top: 4px;
  margin-bottom: 18px;
  font-size: 13px;
  color: #7b8aa3;
}

.password-alert {
  margin-bottom: 16px;
}

.password-button {
  width: 100%;
  margin-top: 4px;
}
</style>
