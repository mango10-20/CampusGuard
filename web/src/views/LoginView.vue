<script setup>
import { reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/store/auth'
import { markBootstrapped } from '@/router'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()

const formRef = ref(null)
const form = reactive({ username: '', password: '' })
const rules = {
  username: [{ required: true, message: '请输入用户名', trigger: 'blur' }],
  password: [{ required: true, message: '请输入密码', trigger: 'blur' }]
}

const loading = ref(false)
const errorMessage = ref('')
const errorDetail = ref('')

function clearError() {
  errorMessage.value = ''
  errorDetail.value = ''
}

/** ISO 时间转本地 HH:mm:ss，用于展示锁定截止时间 */
function formatLockTime(iso) {
  if (!iso) return ''
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  const pad = (n) => String(n).padStart(2, '0')
  return `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
}

async function handleSubmit() {
  if (loading.value || !formRef.value) return
  try {
    await formRef.value.validate()
  } catch (e) {
    // 前端必填校验未通过：不发请求
    return
  }
  loading.value = true
  clearError()
  try {
    await auth.login(form.username.trim(), form.password)
    // 登录响应已带最新 user，标记本次页面加载无需再调 /auth/me
    markBootstrapped()
    const redirect = typeof route.query.redirect === 'string' ? route.query.redirect : ''
    // 只接受站内路径，避免跳到 /login 自身或外部地址
    const target = redirect.startsWith('/') && redirect !== '/login' ? redirect : '/dashboard'
    router.replace(target)
  } catch (e) {
    errorMessage.value = e?.message || '登录失败，请稍后重试'
    if (e?.code === 42301 && e?.data?.lockedUntil) {
      errorDetail.value = `锁定截止时间：${formatLockTime(e.data.lockedUntil)}`
    }
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="login-page">
    <div class="login-panel">
      <div class="login-brand">
        <div class="login-mark">CG</div>
        <div>
          <div class="login-name">CampusGuard</div>
          <div class="login-sub">校园安全巡检系统</div>
        </div>
      </div>

      <el-alert
        v-if="errorMessage"
        :title="errorMessage"
        :description="errorDetail"
        type="error"
        show-icon
        :closable="false"
        class="login-alert"
      />

      <el-form
        ref="formRef"
        :model="form"
        :rules="rules"
        label-position="top"
        size="large"
        @submit.prevent="handleSubmit"
      >
        <el-form-item label="用户名" prop="username">
          <el-input
            v-model="form.username"
            placeholder="请输入用户名"
            autocomplete="username"
            @input="clearError"
          />
        </el-form-item>
        <el-form-item label="密码" prop="password">
          <el-input
            v-model="form.password"
            type="password"
            show-password
            placeholder="请输入密码"
            autocomplete="current-password"
            @input="clearError"
          />
        </el-form-item>
        <el-button
          type="primary"
          native-type="submit"
          class="login-button"
          :loading="loading"
          :disabled="loading"
        >
          登录
        </el-button>
      </el-form>

      <div class="login-foot">仅限授权人员使用 · 操作将写入系统日志</div>
    </div>
  </div>
</template>

<style scoped>
.login-page {
  min-height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
  background: linear-gradient(160deg, #eef4ff 0%, #f7f9fc 55%, #ffffff 100%);
}

.login-panel {
  width: 100%;
  max-width: 400px;
  padding: 36px 36px 28px;
  background: #ffffff;
  border: 1px solid #e6ebf2;
  border-radius: 12px;
  box-shadow: 0 12px 32px rgba(31, 94, 255, 0.08);
}

.login-brand {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 24px;
}

.login-mark {
  width: 40px;
  height: 40px;
  border-radius: 10px;
  background: #1f5eff;
  color: #ffffff;
  font-weight: 700;
  display: flex;
  align-items: center;
  justify-content: center;
}

.login-name {
  font-size: 18px;
  font-weight: 700;
  color: #16305c;
  line-height: 1.2;
}

.login-sub {
  margin-top: 2px;
  font-size: 13px;
  color: #7b8aa3;
}

.login-alert {
  margin-bottom: 16px;
}

.login-button {
  width: 100%;
  margin-top: 4px;
}

.login-foot {
  margin-top: 18px;
  text-align: center;
  font-size: 12px;
  color: #9aa7b8;
}
</style>
