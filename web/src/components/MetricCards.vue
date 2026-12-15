<script setup>
import { computed } from 'vue'

const props = defineProps({
  /** /statistics/overview 返回的 data，可为 null（加载中/失败时） */
  overview: { type: Object, default: null }
})

function formatRate(value) {
  if (value === null || value === undefined) return '-'
  return `${(Number(value) * 100).toFixed(1)}%`
}

function formatAvg(value) {
  if (value === null || value === undefined) return '-'
  return `${Number(value).toFixed(1)} 分钟`
}

const cards = computed(() => {
  const o = props.overview
  if (!o) {
    return [
      { key: 'total', label: '事件总数', value: '-', sub: '全部事件' },
      { key: 'reviewRate', label: '复核有效率', value: '-', sub: '复核有效 / 已复核' },
      { key: 'closedRate', label: '闭环率', value: '-', sub: '已归档 / 复核有效' },
      { key: 'avg', label: '平均处置时长', value: '-', sub: '已完成任务' }
    ]
  }
  return [
    { key: 'total', label: '事件总数', value: o.totalEvents ?? 0, sub: '事件总数' },
    {
      key: 'reviewRate',
      label: '复核有效率',
      value: formatRate(o.reviewValidRate),
      sub: `复核有效 ${o.validEvents ?? 0} / 已复核 ${o.reviewedEvents ?? 0}`
    },
    {
      key: 'closedRate',
      label: '闭环率',
      value: formatRate(o.closedRate),
      sub: `已归档 ${o.archivedEvents ?? 0} / 复核有效 ${o.validEvents ?? 0}`
    },
    {
      key: 'avg',
      label: '平均处置时长',
      value: formatAvg(o.avgDisposalMinutes),
      sub: `已完成任务 ${o.doneTaskCount ?? 0} 条`
    }
  ]
})
</script>

<template>
  <div class="metric-cards">
    <div v-for="card in cards" :key="card.key" class="metric-card">
      <div class="metric-label">{{ card.label }}</div>
      <div class="metric-value">{{ card.value }}</div>
      <div class="metric-sub">{{ card.sub }}</div>
    </div>
  </div>
</template>

<style scoped>
.metric-cards {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
}

.metric-card {
  background: #ffffff;
  border: 1px solid #e6ebf2;
  border-radius: 10px;
  padding: 16px 18px;
}

.metric-label {
  font-size: 13px;
  color: #7b8aa3;
}

.metric-value {
  margin-top: 8px;
  font-size: 26px;
  font-weight: 700;
  color: #16305c;
  line-height: 1.2;
  word-break: break-all;
}

.metric-sub {
  margin-top: 6px;
  font-size: 12px;
  color: #8a97ab;
}

@media (max-width: 960px) {
  .metric-cards {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
