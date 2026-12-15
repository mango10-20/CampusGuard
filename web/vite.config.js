import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { fileURLToPath, URL } from 'node:url'

export default defineConfig({
  plugins: [vue()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url))
    }
  },
  server: {
    port: 5173,
    proxy: {
      // 开发期前端经 Vite 代理访问业务服务，避免 CORS（docs/01 §3）
      '/api': { target: 'http://localhost:8000', changeOrigin: true },
      '/ws': { target: 'ws://localhost:8000', ws: true },
      // 事件截图/片段等静态证据资源由业务服务 /static 提供（docs/04 §10）
      '/static': { target: 'http://localhost:8000', changeOrigin: true }
    }
  }
})
