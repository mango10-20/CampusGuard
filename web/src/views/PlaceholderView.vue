<script setup>
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { PLACEHOLDER_DESC } from '@/router/menu'

const route = useRoute()
const title = computed(() => route.meta.title || '页面')
</script>

<template>
  <div class="placeholder-page">
    <el-empty>
      <template #description>
        <div class="placeholder-title">{{ title }}</div>
        <div class="placeholder-desc">{{ PLACEHOLDER_DESC }}，当前仅提供路由与菜单位置。</div>
      </template>
    </el-empty>
  </div>
</template>

<style scoped>
.placeholder-page {
  background: #ffffff;
  border: 1px solid #e6ebf2;
  border-radius: 10px;
  padding: 48px 24px;
}

.placeholder-title {
  font-size: 16px;
  font-weight: 600;
  color: #16305c;
  margin-bottom: 6px;
}

.placeholder-desc {
  font-size: 13px;
  color: #7b8aa3;
}
</style>
