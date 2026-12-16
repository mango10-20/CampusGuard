import { defineStore } from 'pinia'
import { h, ref } from 'vue'
import { ElNotification } from 'element-plus'
import { listEvents } from '@/api/events'
import { useAuthStore } from '@/store/auth'
import { EVENT_TYPE_LABELS } from '@/utils/dict'

const PING_INTERVAL_MS = 30000
const PONG_TIMEOUT_MS = 60000
const RECONNECT_DELAY_MS = 3000

/** 把消息文本渲染为可点击通知节点：点击后跳转到对应详情页 */
function notify(title, message, routePath, type = 'info') {
  try {
    ElNotification({
      title,
      type,
      duration: 6000,
      position: 'top-right',
      message: h(
        'div',
        {
          class: 'realtime-notify',
          style: routePath ? 'cursor: pointer;' : '',
          onClick: () => {
            if (!routePath) return
            import('@/router')
              .then(({ default: router }) => router.push(routePath))
              .catch(() => {})
          }
        },
        message
      )
    })
  } catch (e) {
    // 通知失败不影响消息处理与页面功能
  }
}

/** 新事件提示音：Web Audio 短音，浏览器禁止自动播放时静默忽略 */
function playBeep() {
  try {
    const AudioCtx = window.AudioContext || window.webkitAudioContext
    if (!AudioCtx) return
    const ctx = new AudioCtx()
    const osc = ctx.createOscillator()
    const gain = ctx.createGain()
    osc.type = 'sine'
    osc.frequency.value = 880
    gain.gain.value = 0.04
    osc.connect(gain)
    gain.connect(ctx.destination)
    osc.start()
    osc.stop(ctx.currentTime + 0.15)
    setTimeout(() => {
      try {
        ctx.close()
      } catch (e) {
        // ignore
      }
    }, 400)
  } catch (e) {
    // 静默失败
  }
}

export const useRealtimeStore = defineStore('realtime', () => {
  const connected = ref(false)
  const pendingEventCount = ref(0)
  const taskUnreadCount = ref(0)
  const eventsRevision = ref(0)
  const tasksRevision = ref(0)

  let socket = null
  let stopped = true
  let retryTimer = null
  let pingTimer = null
  let pongTimer = null

  function clearTimers() {
    if (retryTimer) {
      clearTimeout(retryTimer)
      retryTimer = null
    }
    if (pingTimer) {
      clearInterval(pingTimer)
      pingTimer = null
    }
    if (pongTimer) {
      clearTimeout(pongTimer)
      pongTimer = null
    }
  }

  async function refreshPendingCount() {
    const auth = useAuthStore()
    if (!auth.hasPermission('event:view')) return
    try {
      const data = await listEvents({ status: 'pending', page: 1, size: 1 })
      pendingEventCount.value = data?.total || 0
    } catch (e) {
      // 补取失败静默，不影响连接
    }
  }

  async function handleMessage(event) {
    if (event.data === 'pong') {
      if (pongTimer) {
        clearTimeout(pongTimer)
        pongTimer = null
      }
      return
    }
    let msg = null
    try {
      msg = JSON.parse(event.data)
    } catch (e) {
      return
    }
    if (!msg || typeof msg !== 'object' || typeof msg.type !== 'string') return
    const data = msg.data && typeof msg.data === 'object' ? msg.data : null
    if (!data && msg.type !== 'camera.status') return
    switch (msg.type) {
      case 'event.new': {
        pendingEventCount.value += 1
        eventsRevision.value += 1
        playBeep()
        const label = EVENT_TYPE_LABELS[data.eventType] || data.eventType || '未知类型'
        notify(
          '新事件',
          `${data.eventNo || ''} · ${data.cameraName || ''} · ${label}`,
          data.eventId ? `/events/${data.eventId}` : null,
          'warning'
        )
        break
      }
      case 'event.updated': {
        eventsRevision.value += 1
        tasksRevision.value += 1
        refreshPendingCount()
        break
      }
      case 'task.assigned': {
        taskUnreadCount.value += 1
        tasksRevision.value += 1
        notify(
          '新任务',
          `${data.taskNo || ''} · ${data.title || ''}`,
          data.taskId ? `/tasks/${data.taskId}` : null,
          'success'
        )
        break
      }
      case 'task.unassigned': {
        eventsRevision.value += 1
        notify(
          '有事件待指派',
          `事件 ${data.eventNo || ''}${data.cameraName ? `（${data.cameraName}）` : ''}待指派`,
          data.eventId ? `/events/${data.eventId}` : null,
          'warning'
        )
        break
      }
      case 'task.timeout': {
        tasksRevision.value += 1
        notify(
          '任务超时',
          `${data.taskNo || ''} · ${data.title || ''} 已超时`,
          data.taskId ? `/tasks/${data.taskId}` : null,
          'error'
        )
        break
      }
      default:
        break
    }
  }

  function connect() {
    const auth = useAuthStore()
    if (!auth.token) return
    if (socket && (socket.readyState === WebSocket.CONNECTING || socket.readyState === WebSocket.OPEN)) return
    stopped = false
    if (retryTimer) {
      clearTimeout(retryTimer)
      retryTimer = null
    }
    const proto = window.location.protocol === 'https:' ? 'wss' : 'ws'
    const url = `${proto}://${window.location.host}/ws?token=${encodeURIComponent(auth.token)}`
    let ws = null
    try {
      ws = new WebSocket(url)
    } catch (e) {
      scheduleReconnect()
      return
    }
    socket = ws
    ws.onopen = () => {
      if (socket !== ws) return
      connected.value = true
      pingTimer = setInterval(() => {
        if (!socket || socket.readyState !== WebSocket.OPEN) return
        try {
          socket.send('ping')
        } catch (e) {
          return
        }
        if (pongTimer) clearTimeout(pongTimer)
        pongTimer = setTimeout(() => {
          if (socket && socket.readyState !== WebSocket.CLOSED) {
            try {
              socket.close()
            } catch (e) {
              // ignore
            }
          }
        }, PONG_TIMEOUT_MS)
      }, PING_INTERVAL_MS)
      refreshPendingCount()
    }
    ws.onmessage = handleMessage
    ws.onerror = () => {
      // 交给 onclose 统一重连
    }
    ws.onclose = (event) => {
      if (socket === ws) socket = null
      connected.value = false
      clearTimers()
      if (stopped) return
      if (event.code === 4401) {
        stopped = true
        return
      }
      scheduleReconnect()
    }
  }

  function scheduleReconnect() {
    if (stopped || retryTimer) return
    retryTimer = setTimeout(() => {
      retryTimer = null
      connect()
    }, RECONNECT_DELAY_MS)
  }

  function disconnect() {
    stopped = true
    clearTimers()
    const ws = socket
    socket = null
    connected.value = false
    if (ws) {
      try {
        ws.onclose = null
        ws.close()
      } catch (e) {
        // ignore
      }
    }
  }

  function clearTaskUnread() {
    taskUnreadCount.value = 0
  }

  return {
    connected,
    pendingEventCount,
    taskUnreadCount,
    eventsRevision,
    tasksRevision,
    connect,
    disconnect,
    clearTaskUnread,
    refreshPendingCount
  }
})
