// ECharts 5 按需引入与三类统计图表工厂（统计报表页与安全态势概览页共用）
import * as echarts from 'echarts/core'
import { BarChart, LineChart, PieChart } from 'echarts/charts'
import { GridComponent, LegendComponent, TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'

echarts.use([LineChart, PieChart, BarChart, GridComponent, TooltipComponent, LegendComponent, CanvasRenderer])

const AXIS_LABEL = { color: '#7b8aa3' }
const SPLIT_LINE = { lineStyle: { color: '#eef2f7' } }
const PIE_COLORS = ['#1f5eff', '#22a06b', '#f5a623', '#7b61ff', '#e05d5d', '#3bb2d0']

/** 事件趋势折线图：事件总数（蓝）与已归档（绿）两条线，x 轴为 MM-DD */
export function initTrendChart(el, items) {
  const chart = echarts.init(el)
  chart.setOption({
    color: ['#1f5eff', '#22a06b'],
    tooltip: { trigger: 'axis' },
    legend: { bottom: 0, itemWidth: 12, itemHeight: 8, textStyle: AXIS_LABEL },
    grid: { left: 44, right: 20, top: 20, bottom: 42 },
    xAxis: {
      type: 'category',
      boundaryGap: false,
      data: items.map((item) => String(item.date).slice(5)),
      axisLine: { lineStyle: { color: '#cbd6e6' } },
      axisLabel: AXIS_LABEL
    },
    yAxis: { type: 'value', minInterval: 1, splitLine: SPLIT_LINE, axisLabel: AXIS_LABEL },
    series: [
      {
        name: '事件总数',
        type: 'line',
        smooth: true,
        symbolSize: 6,
        data: items.map((item) => item.total),
        areaStyle: { opacity: 0.08 }
      },
      {
        name: '已归档',
        type: 'line',
        smooth: true,
        symbolSize: 6,
        data: items.map((item) => item.archived)
      }
    ]
  })
  return chart
}

/** 事件类型分布饼图 */
export function initTypeChart(el, items) {
  const chart = echarts.init(el)
  chart.setOption({
    color: PIE_COLORS,
    tooltip: { trigger: 'item', formatter: '{b}: {c}（{d}%）' },
    legend: { bottom: 0, itemWidth: 10, itemHeight: 10, textStyle: AXIS_LABEL },
    series: [
      {
        name: '事件类型',
        type: 'pie',
        radius: ['38%', '64%'],
        center: ['50%', '44%'],
        avoidLabelOverlap: true,
        itemStyle: { borderColor: '#ffffff', borderWidth: 2 },
        label: { formatter: '{b} {c}' },
        data: items.map((item) => ({ name: item.eventLabel, value: item.count }))
      }
    ]
  })
  return chart
}

/** 区域分布柱状图 */
export function initAreaChart(el, items) {
  const chart = echarts.init(el)
  chart.setOption({
    color: ['#1f5eff'],
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
    grid: { left: 44, right: 20, top: 30, bottom: 14, containLabel: true },
    xAxis: {
      type: 'category',
      data: items.map((item) => item.areaName),
      axisLine: { lineStyle: { color: '#cbd6e6' } },
      axisLabel: { ...AXIS_LABEL, interval: 0 }
    },
    yAxis: { type: 'value', minInterval: 1, splitLine: SPLIT_LINE, axisLabel: AXIS_LABEL },
    series: [
      {
        name: '事件数',
        type: 'bar',
        barMaxWidth: 36,
        data: items.map((item) => item.count),
        label: { show: true, position: 'top', color: '#334258' },
        itemStyle: { borderRadius: [4, 4, 0, 0] }
      }
    ]
  })
  return chart
}
