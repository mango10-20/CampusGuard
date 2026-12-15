<script setup>
import { ref, watch } from 'vue'
import { getStaff } from '@/api/staff'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  areaId: { type: Number, default: null },
  title: { type: String, default: '选择值守人' }
})

const emit = defineEmits(['update:modelValue', 'confirm'])

const loading = ref(false)
const errorMessage = ref('')
const staffList = ref([])
const selectedId = ref(null)

function close() {
  emit('update:modelValue', false)
}

async function loadStaff() {
  loading.value = true
  errorMessage.value = ''
  staffList.value = []
  selectedId.value = null
  try {
    const data = await getStaff(props.areaId)
    staffList.value = Array.isArray(data) ? data : []
  } catch (e) {
    errorMessage.value = e?.message || '人员列表加载失败，请稍后重试'
  } finally {
    loading.value = false
  }
}

watch(
  () => props.modelValue,
  (visible) => {
    if (visible) loadStaff()
  }
)

function handleConfirm() {
  if (selectedId.value === null || loading.value) return
  const staff = staffList.value.find((item) => item.id === selectedId.value)
  if (!staff) return
  emit('confirm', staff)
  close()
}
</script>

<template>
  <el-dialog
    :model-value="modelValue"
    :title="title"
    width="420px"
    :close-on-click-modal="false"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <div v-loading="loading" class="staff-dialog-body">
      <el-alert
        v-if="errorMessage"
        :title="errorMessage"
        type="error"
        show-icon
        :closable="false"
        class="staff-alert"
      />
      <el-empty
        v-else-if="!loading && staffList.length === 0"
        description="本区域暂无在岗人员，请联系管理员"
        :image-size="64"
      />
      <el-radio-group v-else v-model="selectedId" class="staff-list">
        <el-radio v-for="item in staffList" :key="item.id" :value="item.id" border class="staff-item">
          {{ item.name }}
        </el-radio>
      </el-radio-group>
    </div>
    <template #footer>
      <el-button @click="close">取消</el-button>
      <el-button
        type="primary"
        :disabled="selectedId === null || loading || staffList.length === 0"
        @click="handleConfirm"
      >
        确认
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.staff-dialog-body {
  min-height: 96px;
}

.staff-alert {
  margin-bottom: 8px;
}

.staff-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  align-items: flex-start;
}

.staff-item {
  margin-right: 0;
}
</style>
